#!/usr/bin/env python3
"""Check and optionally delete the unchanged, dependency-free head of a merged PR."""

import argparse
import json
import re
import subprocess
from urllib.parse import quote, urlencode


class Kept(Exception):
    """A safety gate could not establish that this ref is safe to delete."""


def command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=60)


def api(path, *, paginate=False):
    flags = ("--paginate", "--slurp") if paginate else ()
    result = command("gh", "api", "--hostname", "github.com", *flags, path)
    if result.returncode:
        raise Kept("GitHub lookup failed")
    return json.loads(result.stdout)


def advertised_head(remote, ref):
    result = command("git", "ls-remote", "--exit-code", "--refs", remote, ref)
    if result.returncode == 2 and not result.stdout:
        return None
    rows = result.stdout.splitlines()
    if result.returncode or len(rows) != 1:
        raise Kept("remote ref lookup failed")
    sha, name = rows[0].split("\t", 1)
    if name != ref or not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise Kept("remote ref lookup returned unexpected data")
    return sha


def verify(repo, number, remote):
    endpoint = f"repos/{repo}"
    pr = api(f"{endpoint}/pulls/{number}")
    if pr["number"] != number or pr["merged"] is not True:
        raise Kept("PR is not merged")
    head, base = pr["head"], pr["base"]
    if any((side["repo"] or {}).get("full_name", "").casefold() != repo.casefold()
           for side in (head, base)):
        raise Kept("PR head and base must belong to the same repository")
    branch, sha = head["ref"], head["sha"]
    ref = f"refs/heads/{branch}"
    if not re.fullmatch(r"[a-f0-9]{40}", sha) or command("git", "check-ref-format", ref).returncode:
        raise Kept("merged head is invalid")

    metadata = api(endpoint)
    if metadata["full_name"].casefold() != repo.casefold():
        raise Kept("repository identity changed")
    if branch == metadata["default_branch"]:
        raise Kept("head is the default branch")
    live = advertised_head(remote, ref)
    if live is None:
        return None
    if live != sha:
        raise Kept("head moved since merge")
    path = quote(branch, safe="")
    branch_info = api(f"{endpoint}/branches/{path}")
    if (branch_info["name"] != branch or branch_info["commit"]["sha"] != sha or
            branch_info["protected"] is not False):
        raise Kept("branch protection or head changed")
    rules = api(f"{endpoint}/rules/branches/{path}")
    if not isinstance(rules, list) or any(rule["type"] == "deletion" for rule in rules):
        raise Kept("branch has a deletion rule or unknown rules")

    owner = repo.split("/", 1)[0]
    for key, value in (("head", f"{owner}:{branch}"), ("base", branch)):
        query = urlencode({"state": "open", "per_page": 100, key: value})
        pages = api(f"{endpoint}/pulls?{query}", paginate=True)
        if not isinstance(pages, list) or not pages or not all(isinstance(page, list) for page in pages):
            raise Kept(f"incomplete open PR lookup for {key}")
        if any(pages):
            raise Kept(f"an open PR uses the branch as {key}")
    return ref, sha


def delete_ref(remote, ref, sha):
    result = command("git", "push", "--porcelain", f"--force-with-lease={ref}:{sha}", remote, f":{ref}")
    if result.returncode:
        if advertised_head(remote, ref) is None:
            return "already absent"
        raise Kept("leased deletion rejected; check for a moved head or permissions")
    return "deleted"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", help="GitHub owner/repo")
    parser.add_argument("pr", type=int)
    parser.add_argument("--apply", action="store_true", help="Delete if all gates pass")
    parser.add_argument("--follow-ups-clear", action="store_true",
                        help="Caller verified no queued follow-up or live session depends on this ref")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo) or args.pr < 1:
        parser.error("Supply a GitHub owner/repo and positive PR number")
    remote = f"git@github.com:{args.repo}.git"
    try:
        result = verify(args.repo, args.pr, remote)
        if result is None:
            state = "already absent"
        elif args.apply and args.follow_ups_clear:
            state = delete_ref(remote, *result)
        elif args.apply:
            raise Kept("queued follow-ups and live owners have not been checked")
        else:
            state = "eligible after verifying queued follow-ups and live owners"
        print(f"Remote branch: {state}")
        return 0
    except Kept as error:
        print(f"Remote branch: kept ({error})")
        return 1
    except (OSError, subprocess.TimeoutExpired, AttributeError, KeyError, TypeError, ValueError):
        print("Remote branch: kept (lookup failed or returned incomplete data)")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
