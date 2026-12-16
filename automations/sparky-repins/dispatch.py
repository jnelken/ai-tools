"""Dispatch /post-pr for open Sparky repin PRs so they join the 4 PM batch.

folio-platform's pin-drift job (the Sparky Read/Write GitHub App) opens one repin PR per
consumer repo on branch `folio-platform-repin`. Nothing else runs `/post-pr` on them, so
they used to sit unposted until someone noticed (folio-platform #103, Dec 2026). This job
finds each open Sparky PR that is not yet queued or posted and starts a Claude session on
jake2, in a Paradev workspace on that branch, with `/post-pr <n>` and the Sparky rules.

No model runs here. Each PR head is dispatched once: a later force-reset by the drift job
moves the head and makes it eligible again. Install the plist on one Mac only (jake1).

    dispatch.py            # dispatch what is due (weekdays only)
    dispatch.py --dry-run  # print what would be dispatched; writes nothing
    dispatch.py --force    # also run on a weekend
"""

import argparse
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

OWNER = "Concentro-Inc"
REPOS = ("api", "woodrow", "folio-platform", "internal-tools")
AUTHOR = "app/sparky-read-write"
BRANCH = "folio-platform-repin"
AGENT_HOST = "jake2"
QUEUED = "<!-- pr-review-queued -->"
BADGE = "📣 **Posted to Slack**"
STATE = Path(os.path.expanduser("~/.claude/automations/sparky-repins/state"))

PROMPT = """/post-pr {number}

Context (self-contained; dispatched by the sparky-repins automation): you are on {host}, repo {repo}, branch {branch}, PR {url}.
- This PR was opened by the Sparky Read/Write GitHub App (folio-platform's pin-drift job). It only moves `uses:` pins to a newer folio-platform commit. The branch is bot-owned, so first sync this worktree to it: git fetch origin && git checkout -B {branch} origin/{branch}. Then install dependencies so the repo's git hooks exist.
- Follow post-pr's "Sparky repin PRs" rule in step 3.4: it is deferrable unless the folio-platform commits it picks up fix a bug this repo is hitting. It may stack into an existing bundle, but it must never become the bundle (no <!-- pr-review-deferred --> marker on it). Without a bundle, queue it as its own deferred entry.
- The pin-drift job force-resets this branch on every folio-platform main push. Do not push to it and do not edit the pinned SHAs. If review asks for a code change, stop and report it.
- Hard constraints for you and every reviewer (write them to the peer-review constraints file verbatim):
  Never run the superset CLI, ssh, or memex remote.
  Never read .env files or any secret.
  Never edit the pinned folio-platform SHAs in .github/workflows/.
- Before you stop, register merge-driven cleanup from this terminal (post-pr completion.md, "When a merge is queued"):
  python3 "${{AI_TOOLS_HOME:-$HOME/.ai-tools}}/automations/reap-sswts/jobs.py" submit --current --repo {repo} --pr {number} --watch
  Then print the step 7 report block, sign off 🟢 while the merge is pending, and stop. Do not reap this workspace yourself.
"""


def log(msg):
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def run_json(*cmd):
    res = run(*cmd)
    if res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])}: {(res.stderr or res.stdout).strip()[:300]}")
    return json.loads(res.stdout or "null")


def state_path():
    return STATE / "dispatched.json"


def read_state():
    try:
        return json.loads(state_path().read_text())
    except (FileNotFoundError, ValueError):
        return {}


def write_state(state):
    state_path().parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(state_path())


def open_sparky_prs(repo):
    return run_json(
        "gh", "pr", "list", "--repo", f"{OWNER}/{repo}", "--state", "open",
        "--author", AUTHOR, "--json", "number,url,headRefName,headRefOid,body,labels",
    ) or []


def skip_reason(pr, state):
    """Why this PR needs no dispatch now, or None when it is due."""
    if pr.get("headRefName") != BRANCH:
        return f"head {pr.get('headRefName')!r} is not {BRANCH}"
    body = pr.get("body") or ""
    if BADGE in body:
        return "already posted"
    if QUEUED in body:
        return "already queued"
    if any(label.get("name") == "merge-queued" for label in pr.get("labels") or []):
        return "on the internal-tools merge queue"
    seen = state.get(pr["url"]) or {}
    if seen.get("head") == pr.get("headRefOid"):
        return f"head {pr['headRefOid'][:7]} already dispatched {seen.get('at', '')}"
    return None


def agent_host():
    hosts = run_json("superset", "hosts", "list", "--json")
    for host in hosts or []:
        if host.get("name") == AGENT_HOST:
            return host["id"], host.get("online") in ("yes", "local")
    raise RuntimeError(f"no Paradev host named {AGENT_HOST}")


def project_ids(host):
    return {p["name"]: p["id"] for p in run_json("superset", "projects", "list", "--host", host, "--json") or []}


def find_id(data, key):
    """First value of `key` anywhere in a CLI JSON reply (shapes differ between commands)."""
    if isinstance(data, dict):
        if isinstance(data.get(key), str):
            return data[key]
        for value in data.values():
            found = find_id(value, key)
            if found:
                return found
    elif isinstance(data, list):
        for value in data:
            found = find_id(value, key)
            if found:
                return found
    return None


def dispatch(pr, repo, host, project):
    created = run_json(
        "superset", "workspaces", "create", "--host", host, "--project", project,
        "--branch", BRANCH, "--skip-branch-prefix",
        "--name", f"#{pr['number']} sparky-repin", "--json",
    )
    workspace = (created.get("workspace") or {}).get("id") or find_id(created, "id")
    if not workspace:
        raise RuntimeError(f"workspace create returned no id: {str(created)[:200]}")
    prompt = PROMPT.format(number=pr["number"], host=AGENT_HOST, repo=f"{OWNER}/{repo}",
                           branch=BRANCH, url=pr["url"])
    agent = run_json("superset", "agents", "create", "--host", host, "--workspace", workspace,
                     "--agent", "claude", "--prompt", prompt, "--json")
    return workspace, find_id(agent, "sessionId") or find_id(agent, "terminalId")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="run on a weekend too")
    args = ap.parse_args(argv)

    if datetime.date.today().weekday() >= 5 and not args.force:
        log("weekend: nothing dispatched (use --force)")
        return 0

    state = read_state()
    due = []
    for repo in REPOS:
        try:
            prs = open_sparky_prs(repo)
        except (RuntimeError, ValueError) as exc:
            log(f"{repo}: gh pr list failed: {exc}")
            continue
        for pr in prs:
            why = skip_reason(pr, state)
            if why:
                log(f"skip {repo}#{pr['number']}: {why}")
            else:
                due.append((repo, pr))

    if not due:
        log("nothing due")
        return 0
    if args.dry_run:
        for repo, pr in due:
            log(f"DRY would dispatch /post-pr {repo}#{pr['number']} head {pr['headRefOid'][:7]}")
        return 0

    host, online = agent_host()
    if not online:
        log(f"{AGENT_HOST} offline: {len(due)} PR(s) wait for the next run")
        return 0
    projects = project_ids(host)
    failed = 0
    for repo, pr in due:
        project = projects.get(repo)
        if not project:
            log(f"{repo}#{pr['number']}: no {repo} project on {AGENT_HOST}")
            failed += 1
            continue
        try:
            workspace, session = dispatch(pr, repo, host, project)
        except (RuntimeError, ValueError) as exc:
            log(f"{repo}#{pr['number']}: dispatch failed: {exc}")
            failed += 1
            continue
        state[pr["url"]] = {"head": pr["headRefOid"], "workspace": workspace, "session": session,
                            "at": datetime.datetime.now().isoformat(timespec="seconds")}
        write_state(state)
        log(f"dispatched /post-pr {repo}#{pr['number']} head {pr['headRefOid'][:7]} "
            f"workspace {workspace} session {session}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
