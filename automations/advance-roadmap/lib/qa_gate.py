#!/usr/bin/env python3
"""QA gate for advance-roadmap: decides whether a ready-for-qa branch may merge.

The worker implements, verifies and pushes only its own branch, then reports outcome
``ready-for-qa`` (WORKER.md Step 6b) instead of merging. ``qa-handoff.sh`` (called by run.sh)
runs this gate, then starts the worker again in ``finalize`` mode with the verdict.

Review mode, the only one built so far (GrokBot is deferred):

    qa_gate.py run --request-file REQ --result-file RES --repo-dir DIR [--root R] [--stamp S]

Runs ``/code-review low`` headless in the repo, with edit and write tools disallowed and plan
permission mode, and reads the ``CODE_REVIEW_VERDICT_JSON`` fence the review ends with. Nit-only
findings (``severity: "nit"``) pass and are recorded; any other finding, or none of a known
severity, is ``fail``. The verdict is written to ``<root>/qa/<stamp>.json``, printed as JSON, and
the exit status is 0 only for ``pass``.

Fail closed. A CLI error, a timeout, a limit banner, a branch that moved off the reported SHA, or
an outcome other than ``ready-for-qa`` give ``fail`` with ``source: none``. A review that returned
no usable verdict (fence missing or malformed) gives ``inconclusive`` with ``source: none``: the
review never reached a judgement, so it is not a code failure and does not count toward the round
cap, but it never passes and never merges. A reader treats any verdict other than exactly ``pass``
as not mergeable. An inconclusive verdict carries ``review_diag`` (session id, turn count, tail of
the final message, and whether the session transcript holds a fence the final message lacks) so
the cause of a missing fence can be read from the verdict itself.

    ADVANCE_ROADMAP_CLAUDE_REVIEW_MODEL   reviewer model (default claude-opus-5, as review.sh)
    ADVANCE_ROADMAP_REVIEW_EFFORT         reviewer effort (default low, as review.sh)
    ADVANCE_ROADMAP_QA_REVIEW_TIMEOUT_S   fallback review timeout in seconds (default 1200)
    ADVANCE_ROADMAP_CLAUDE_BIN            the claude CLI (default ~/.local/bin/claude)
    ADVANCE_ROADMAP_QA_ROUND_CAP          failed reviews of one branch before it ships anyway (default 3)

Round cap. Jake's rule is that review never waits on a human: when the same branch fails its
review for the ``ADVANCE_ROADMAP_QA_ROUND_CAP``-th time, the verdict becomes ``pass`` with
``round_cap: true`` and the blocking findings listed in ``followups``. Finalize merges it and files
those findings as follow-up tickets. Only real review failures count toward the cap; a gate error
(``source: none``) never ships a branch.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LIB_DIR))
import usage  # noqa: E402  (its live_limit_banner is the one limit detector the advance-roadmap uses)
import lastfence  # noqa: E402  (transcript reader, used only for diagnostics)

FENCE_LABEL = "CODE_REVIEW_VERDICT_JSON"
FENCE_RE = re.compile(r"^```" + FENCE_LABEL + r"[ \t]*\r?\n(.*?)^```[ \t]*$", re.M | re.S)
DISALLOWED_TOOLS = "Edit,Write,NotebookEdit"
DEFAULT_TIMEOUT_S = 1200
DEFAULT_ROUND_CAP = 3

# Appended after the slash command on its own paragraph: /code-review does not define the fence,
# and text placed before the slash command stops it from expanding.
FENCE_INSTRUCTION = (
    "After the review, your final message must end with exactly one fenced code block labelled "
    f'{FENCE_LABEL} containing {{"findings": [...]}} with one entry per finding '
    '({"file","line","severity","summary"}), or {"findings": []} when there are none.'
)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def review_prompt(target: str) -> str:
    return f"/code-review low {target}\n\n{FENCE_INSTRUCTION}"


def verdict_of(status: str, findings: list, reason: str, source: str, diag: dict = None) -> dict:
    """Normalise a verdict: pass, fail or inconclusive. Only a clean code_review pass is a pass.

    ``inconclusive`` is kept only with ``source: none``; any other unknown status is a fail.
    """
    passed = status == "pass" and source == "code_review"
    inconclusive = status == "inconclusive" and not passed
    out = {
        "verdict": "pass" if passed else ("inconclusive" if inconclusive else "fail"),
        "source": "code_review" if (source == "code_review" and not inconclusive) else "none",
        "findings": findings if isinstance(findings, list) else [],
        "reason": reason,
    }
    if diag:
        out["review_diag"] = diag
    return out


def review_diag(parsed: dict, result_text: str) -> dict:
    """Facts that tell why a review's final message held no verdict. Diagnostic only: never
    changes the verdict. ``fence_in_transcript`` is true when an earlier assistant message of the
    session holds a fence the final message lacks (a turn followed it)."""
    sid = parsed.get("session_id") if isinstance(parsed.get("session_id"), str) else None
    in_transcript = None
    if sid and os.sep not in sid and sid != "..":
        in_transcript = False
        for path in Path(lastfence.projects_dir()).glob(f"*/{sid}.jsonl"):
            in_transcript = any(FENCE_RE.search(m) for m in lastfence.assistant_messages(str(path)))
            break
        else:
            in_transcript = None  # transcript not found; unknown
    return {
        "session_id": sid,
        "subtype": parsed.get("subtype"),
        "stop_reason": parsed.get("stop_reason"),
        "num_turns": parsed.get("num_turns"),
        "result_chars": len(result_text),
        "result_tail": result_text[-600:],
        "fence_in_transcript": in_transcript,
    }


def parse_review_verdict(text: str) -> dict:
    """Read the last CODE_REVIEW_VERDICT_JSON fence in ``text``.

    Returns {"status": "pass"|"fail"|"none", "findings": [...], "reason": str}. ``none`` means no
    usable fence: missing, not JSON, or without a ``findings`` list of objects. The last fence
    wins, and text after it (a sign-off, a Stop-hook note) is ignored.
    """
    fences = FENCE_RE.findall(text or "")
    if not fences:
        return {"status": "none", "findings": [], "reason": "no CODE_REVIEW_VERDICT_JSON fence in the review"}
    try:
        body = json.loads(fences[-1])
    except json.JSONDecodeError as exc:
        return {"status": "none", "findings": [], "reason": f"malformed verdict fence: {exc.msg}"}
    if not isinstance(body, dict) or not isinstance(body.get("findings"), list):
        return {"status": "none", "findings": [], "reason": 'verdict fence lacks a "findings" list'}
    findings = body["findings"]
    if any(not isinstance(f, dict) for f in findings):
        return {"status": "none", "findings": [], "reason": "verdict fence has a finding that is not an object"}
    # Only findings that are explicitly "nit" pass. Any other severity, or none, blocks.
    blocking = [f for f in findings if f.get("severity") != "nit"]
    nits = len(findings) - len(blocking)
    if blocking:
        return {"status": "fail", "findings": findings,
                "reason": f"{len(blocking)} blocking finding(s) from /code-review low"
                          + (f"; {nits} nit(s) recorded" if nits else "")}
    if nits:
        return {"status": "pass", "findings": findings,
                "reason": f"/code-review low reported {nits} nit(s) only; nits do not block"}
    return {"status": "pass", "findings": [], "reason": "/code-review low reported no findings"}


def claude_bin() -> str:
    return os.environ.get("ADVANCE_ROADMAP_CLAUDE_BIN") or os.path.expanduser("~/.local/bin/claude")


def claude_session_bin() -> str:
    home = os.environ.get("AI_TOOLS_HOME") or os.path.expanduser("~/.ai-tools")
    return os.path.join(home, "bin", "claude-session")


def default_runner(argv: list, cwd: str, timeout: float):
    """Run argv in cwd. Returns (returncode, stdout). Raises TimeoutExpired or OSError."""
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    return proc.returncode, proc.stdout or ""


def run_fallback_review(repo_dir: str, target: str, *, runner=None, timeout_s: float = None,
                        model: str = None, effort: str = None, label: str = "qa-gate") -> dict:
    """Headless ``/code-review low <target>`` in repo_dir. Returns a normalised verdict.

    ``target`` is a ref the review can read, such as ``origin/roadmap/x``. The review runs
    read-only: plan permission mode, with Edit, Write and NotebookEdit disallowed.
    """
    runner = runner or default_runner
    timeout_s = timeout_s or float(os.environ.get("ADVANCE_ROADMAP_QA_REVIEW_TIMEOUT_S") or DEFAULT_TIMEOUT_S)
    model = model or os.environ.get("ADVANCE_ROADMAP_CLAUDE_REVIEW_MODEL") or "claude-opus-5"
    effort = effort or os.environ.get("ADVANCE_ROADMAP_REVIEW_EFFORT") or "low"
    argv = [
        "python3", claude_session_bin(), "run", "--label", f"roadmap:qa:{label}", "--",
        claude_bin(), "-p", review_prompt(target), "--model", model, "--effort", effort,
        "--permission-mode", "plan", "--disallowedTools", DISALLOWED_TOOLS,
        "--output-format", "json",
    ]
    try:
        rc, stdout = runner(argv, repo_dir, timeout_s)
    except subprocess.TimeoutExpired:
        return verdict_of("fail", [], f"fallback review timed out after {int(timeout_s)}s", "none")
    except Exception as exc:  # a missing binary or any launch failure fails closed
        return verdict_of("fail", [], f"fallback review could not run: {exc}", "none")

    try:
        parsed = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        parsed = None
    if not isinstance(parsed, dict):
        return verdict_of("fail", [], f"fallback review printed no JSON result (exit {rc})", "none")
    result_text = parsed.get("result") if isinstance(parsed.get("result"), str) else ""

    banner = usage.live_limit_banner(transcript=stdout, exit_code=rc, final_answer=result_text,
                                     provider_result=parsed)
    if banner:
        return verdict_of("fail", [], f"claude at its limit: {' '.join(banner.split())[:160]}", "none")
    if parsed.get("is_error") or rc != 0:
        return verdict_of("fail", [], f"fallback review errored (exit {rc}, is_error={bool(parsed.get('is_error'))})", "none")

    reading = parse_review_verdict(result_text)
    if reading["status"] == "none":
        return verdict_of("inconclusive", [], reading["reason"], "none", review_diag(parsed, result_text))
    return verdict_of(reading["status"], reading["findings"], reading["reason"], "code_review")


def git(repo_dir: str, *args: str) -> str:
    proc = subprocess.run(["git", "-C", repo_dir, *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or f"git {args[0]} failed").strip())
    return proc.stdout.strip()


def run_gate(request: dict, result: dict, repo_dir: str, *, runner=None, timeout_s: float = None) -> dict:
    """The verdict for one ready-for-qa result. Fail closed on anything unexpected."""
    base = {"repo": result.get("repo"), "branch": result.get("branch"), "head_sha": result.get("head_sha"),
            "linear_id": result.get("linear_id") or request.get("orchestrator", {}).get("linear_id")}

    def fail(reason, source="none", findings=None):
        return {**base, **verdict_of("fail", findings or [], reason, source), "checked_at": now_iso()}

    if result.get("outcome") != "ready-for-qa":
        return fail(f"outcome is {result.get('outcome')!r}, not ready-for-qa")
    branch, sha = result.get("branch"), result.get("head_sha")
    if not branch or not sha or not os.path.isdir(repo_dir):
        return fail("result lacks branch or head_sha, or the repo checkout is missing")
    try:
        git(repo_dir, "fetch", "-q", "origin", branch)
        tip = git(repo_dir, "rev-parse", "FETCH_HEAD")
    except (RuntimeError, OSError) as exc:
        return fail(f"could not fetch origin/{branch}: {exc}")
    if tip != sha:
        return fail(f"origin/{branch} is at {tip[:12]}, not the reported head_sha {sha[:12]}")

    verdict = run_fallback_review(repo_dir, f"origin/{branch}", runner=runner, timeout_s=timeout_s,
                                  label=str(result.get("linear_id") or branch))
    return {**base, **verdict, "checked_at": now_iso()}


def write_verdict(root: str, stamp: str, verdict: dict) -> str:
    path = Path(root) / "qa" / f"{stamp or 'unknown'}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return str(path)


def round_cap() -> int:
    try:
        return max(1, int(os.environ.get("ADVANCE_ROADMAP_QA_ROUND_CAP") or DEFAULT_ROUND_CAP))
    except ValueError:
        return DEFAULT_ROUND_CAP


def prior_review_failures(root: str, stamp: str, repo, branch) -> int:
    """Earlier verdicts where the review itself failed this repo's branch. Gate errors don't count."""
    if not root or not repo or not branch:
        return 0
    count = 0
    for path in (Path(root) / "qa").glob("*.json"):
        if path.stem == stamp:
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (isinstance(row, dict) and row.get("repo") == repo and row.get("branch") == branch
                and row.get("verdict") == "fail" and row.get("source") == "code_review"):
            count += 1
    return count


def apply_round_cap(verdict: dict, root: str, stamp: str) -> dict:
    """Ship a branch whose review has failed ``round_cap()`` times, carrying the findings as follow-ups."""
    if verdict.get("verdict") == "pass" or verdict.get("source") != "code_review":
        return verdict
    failures = prior_review_failures(root, stamp, verdict.get("repo"), verdict.get("branch")) + 1
    if failures < round_cap():
        return verdict
    blocking = [f for f in verdict.get("findings") or [] if isinstance(f, dict) and f.get("severity") != "nit"]
    return {**verdict, "verdict": "pass", "round_cap": True, "review_failures": failures,
            "followups": blocking,
            "reason": f"review failed {failures} times on this branch (cap {round_cap()}); shipping and "
                      f"filing {len(blocking)} finding(s) as follow-ups. Last review: {verdict.get('reason')}"}


def is_pass(qa) -> bool:
    """Only an exact pass from the code review passes. Anything else is a fail."""
    return isinstance(qa, dict) and qa.get("verdict") == "pass" and qa.get("source") == "code_review"


def cmd_run(args) -> int:
    try:
        request = json.loads(Path(args.request_file).read_text(encoding="utf-8")) if args.request_file else {}
        result = json.loads(Path(args.result_file).read_text(encoding="utf-8"))
        if not isinstance(result, dict):
            raise ValueError("result is not a JSON object")
        verdict = run_gate(request if isinstance(request, dict) else {}, result, args.repo_dir,
                           timeout_s=args.timeout_s)
        verdict = apply_round_cap(verdict, args.root, args.stamp)
    except Exception as exc:  # never let a gate bug pass a branch
        verdict = {"verdict": "fail", "source": "none", "repo": None, "branch": None, "head_sha": None,
                   "linear_id": None, "findings": [], "reason": f"gate error: {exc}", "checked_at": now_iso()}
    if is_pass(verdict):
        verdict["verdict"] = "pass"
    elif verdict.get("verdict") != "inconclusive" or verdict.get("source") != "none":
        verdict["verdict"] = "fail"
    if args.root:
        verdict["path"] = write_verdict(args.root, args.stamp, verdict)
    print(json.dumps(verdict, indent=2))
    return 0 if verdict["verdict"] == "pass" else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="gate one ready-for-qa result")
    run.add_argument("--request-file")
    run.add_argument("--result-file", required=True)
    run.add_argument("--repo-dir", required=True)
    run.add_argument("--root", help="advance-roadmap root; the verdict goes to <root>/qa/<stamp>.json")
    run.add_argument("--stamp", default="")
    run.add_argument("--timeout-s", type=float, default=None)
    run.set_defaults(func=cmd_run)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
