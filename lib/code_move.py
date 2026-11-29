"""Move personal repos from ~/Dropbox/code to ~/code, one repo at a time.

    code-move plan  [NAME ...]    dry run (default): safety checks + what would change
    code-move apply [NAME ...]    move each repo and retarget its per-path tool state
    code-move undo  [NAME ...]    move back using the manifest

Per repo, `apply` does, in order: safety checks (any failure skips that repo and
nothing is touched) -> atomic rename on the same volume -> `git worktree repair`
-> rename ~/.claude/projects/<path-key> (merging into an existing key without
overwriting) -> rewrite the path in ~/.claude.json "projects" and in
~/.codex/config.toml. Every step is recorded in the manifest so `undo` can reverse
it. Global references (symlinks, launchd plists, agent-profiles roots, hooks) are
a separate one-time phase and are NOT touched here.

Only repos that are git checkouts with an `origin` remote, a clean tree, nothing
unpushed and no process whose cwd is inside them are eligible. Everything else
stays put and is listed with the reason.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
SRC = os.path.join(HOME, "Dropbox/code")
DST = os.path.join(HOME, "code")
CLAUDE_JSON = os.path.join(HOME, ".claude.json")
CODEX_TOML = os.path.join(HOME, ".codex/config.toml")
PROJECTS = os.path.join(HOME, ".claude/projects")
STATE = os.path.join(HOME, ".local/state/code-move")
MANIFEST = os.path.join(STATE, "manifest.jsonl")


def project_key(path):
    """Claude Code's per-project directory name for a cwd."""
    return re.sub(r"[^A-Za-z0-9-]", "-", path)


def retarget_json_projects(data, old, new):
    """Rename keys equal to `old` or beneath it in data['projects']. Returns count."""
    projects = data.get("projects")
    if not isinstance(projects, dict):
        return 0
    changed = 0
    for key in list(projects):
        if key == old or key.startswith(old + os.sep):
            target = new + key[len(old):]
            if target in projects:
                continue  # never overwrite an existing entry
            projects[target] = projects.pop(key)
            changed += 1
    return changed


def retarget_toml_text(text, old, new):
    """Rewrite quoted path strings equal to `old` or beneath it. Returns (text, count)."""
    pattern = re.compile(r'"' + re.escape(old) + r'(?=["/])')
    return pattern.subn('"' + new, text)


def _git(path, *args):
    r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def live_cwds():
    r = subprocess.run(["lsof", "-a", "-d", "cwd", "-Fpcn"], capture_output=True, text=True)
    out, pid, cmd = [], None, None
    for line in r.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("c"):
            cmd = line[1:]
        elif line.startswith("n"):
            out.append((pid, cmd, line[1:]))
    return out


def check_repo(name, src, dst, cwds):
    """Return a list of reasons this repo cannot move (empty = eligible)."""
    problems = []
    if os.path.islink(src):
        return ["symlink, not a checkout"]
    if not os.path.isdir(os.path.join(src, ".git")) and not os.path.isfile(os.path.join(src, ".git")):
        return ["not a git checkout"]
    if os.path.lexists(dst):
        problems.append(f"destination exists: {dst}")
    if os.path.exists(os.path.dirname(dst)) and os.stat(src).st_dev != os.stat(os.path.dirname(dst)).st_dev:
        problems.append("source and destination are on different volumes (rename would copy)")
    rc, remote, _ = _git(src, "remote", "get-url", "origin")
    if rc != 0 or not remote:
        problems.append("no origin remote: Dropbox is the only copy")
    rc, status, _ = _git(src, "status", "--porcelain")
    if status:
        problems.append(f"{len(status.splitlines())} uncommitted change(s)")
    rc, ahead, _ = _git(src, "rev-list", "--count", "@{u}..HEAD")
    if rc != 0:
        problems.append("no upstream branch to compare against")
    elif ahead != "0":
        problems.append(f"{ahead} unpushed commit(s)")
    if os.path.exists(os.path.join(src, ".git", "index.lock")):
        problems.append("git index.lock present")
    inside = [(pid, cmd) for pid, cmd, cwd in cwds if cwd == src or cwd.startswith(src + os.sep)]
    if inside:
        names = sorted({cmd for _pid, cmd in inside})
        problems.append(f"{len(inside)} live process(es) with cwd inside ({', '.join(names[:4])}{'...' if len(names) > 4 else ''})")
    return problems


def record(entry):
    os.makedirs(STATE, exist_ok=True)
    with open(MANIFEST, "a") as f:
        f.write(json.dumps(entry) + "\n")


def backup(path):
    if os.path.exists(path):
        os.makedirs(STATE, exist_ok=True)
        dest = os.path.join(STATE, f"{os.path.basename(path)}.{time.strftime('%Y%m%dT%H%M%S')}.bak")
        shutil.copy2(path, dest)
        return dest
    return None


def retarget_state(old, new):
    """Move per-path tool state from `old` to `new`. Returns a list of what changed."""
    done = []
    old_key, new_key = project_key(old), project_key(new)
    old_dir, new_dir = os.path.join(PROJECTS, old_key), os.path.join(PROJECTS, new_key)
    if os.path.isdir(old_dir):
        if not os.path.exists(new_dir):
            os.rename(old_dir, new_dir)
            done.append(f"claude project dir {old_key} -> {new_key}")
        else:
            merged = 0
            for root, _dirs, files in os.walk(old_dir):
                rel = os.path.relpath(root, old_dir)
                os.makedirs(os.path.join(new_dir, rel), exist_ok=True)
                for fn in files:
                    target = os.path.join(new_dir, rel, fn)
                    if not os.path.exists(target):
                        shutil.copy2(os.path.join(root, fn), target)
                        merged += 1
            done.append(f"claude project dir merged into existing {new_key} ({merged} new file(s); old dir kept)")
    if os.path.exists(CLAUDE_JSON):
        with open(CLAUDE_JSON) as f:
            data = json.load(f)
        n = retarget_json_projects(data, old, new)
        if n:
            backup(CLAUDE_JSON)
            tmp = CLAUDE_JSON + ".code-move.tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, CLAUDE_JSON)
            done.append(f".claude.json: {n} project entr{'y' if n == 1 else 'ies'}")
    if os.path.exists(CODEX_TOML):
        with open(CODEX_TOML) as f:
            text = f.read()
        text, n = retarget_toml_text(text, old, new)
        if n:
            backup(CODEX_TOML)
            tmp = CODEX_TOML + ".code-move.tmp"
            with open(tmp, "w") as f:
                f.write(text)
            os.replace(tmp, CODEX_TOML)
            done.append(f"codex config.toml: {n} path(s)")
    return done


def linked_worktree_dirs(repo):
    """Locations of linked worktrees as the repo's .git/worktrees metadata remembers them."""
    out = []
    wt = os.path.join(repo, ".git", "worktrees")
    if os.path.isdir(wt):
        for name in sorted(os.listdir(wt)):
            try:
                with open(os.path.join(wt, name, "gitdir")) as f:
                    out.append(os.path.dirname(f.read().strip()))
            except OSError:
                pass
    return out


def eligible_names(only):
    names = sorted(
        n for n in os.listdir(SRC)
        if not n.startswith(".") and os.path.isdir(os.path.join(SRC, n))
    )
    return [n for n in names if not only or n in only]


def cmd_plan_or_apply(apply, only):
    cwds = live_cwds()
    moved = skipped = 0
    for name in eligible_names(only):
        src, dst = os.path.join(SRC, name), os.path.join(DST, name)
        problems = check_repo(name, src, dst, cwds)
        if problems:
            skipped += 1
            print(f"SKIP  {name}: " + "; ".join(problems))
            continue
        worktrees = linked_worktree_dirs(src)
        if not apply:
            print(f"MOVE  {name}  ({len(worktrees)} linked worktree(s) to repair)")
            moved += 1
            continue
        os.makedirs(DST, exist_ok=True)
        os.rename(src, dst)
        entry = {"name": name, "src": src, "dst": dst, "ts": time.time(), "steps": []}
        rc, _out, err = _git(dst, "worktree", "repair", *worktrees)
        entry["steps"].append(f"worktree repair rc={rc}" + (f" {err}" if err else ""))
        entry["steps"] += retarget_state(src, dst)
        record(entry)
        print(f"MOVED {name}")
        for s in entry["steps"]:
            print(f"        {s}")
        moved += 1
    verb = "moved" if apply else "would move"
    print(f"\n{verb} {moved}, skipped {skipped}")
    return 0


def cmd_undo(only):
    if not os.path.exists(MANIFEST):
        print("no manifest; nothing to undo")
        return 1
    with open(MANIFEST) as f:
        entries = [json.loads(line) for line in f if line.strip()]
    wanted = [e for e in reversed(entries) if not only or e["name"] in only]
    for e in wanted:
        if not os.path.isdir(e["dst"]) or os.path.lexists(e["src"]):
            print(f"SKIP  {e['name']}: dst missing or src already exists")
            continue
        worktrees = linked_worktree_dirs(e["dst"])
        os.rename(e["dst"], e["src"])
        _git(e["src"], "worktree", "repair", *worktrees)
        steps = retarget_state(e["dst"], e["src"])
        print(f"UNDID {e['name']}")
        for s in steps:
            print(f"        {s}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("mode", choices=["plan", "apply", "undo"])
    ap.add_argument("names", nargs="*", metavar="NAME")
    args = ap.parse_args(argv)
    if args.mode == "undo":
        return cmd_undo(set(args.names))
    return cmd_plan_or_apply(args.mode == "apply", set(args.names))


if __name__ == "__main__":
    sys.exit(main())
