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

Fail closed. A CLI error, a timeout, a branch that moved off the reported SHA, or an outcome other
than ``ready-for-qa`` give ``fail`` with ``source: none``. A review that returned no usable verdict
(fence missing or malformed) or never ran (expired login, usage limit) gives ``inconclusive`` with
``source: none``: it never reached a judgement, so it is not a code failure and does not count toward the round
cap, but it never passes and never merges. A reader treats any verdict other than exactly ``pass``
as not mergeable. An inconclusive verdict from a returned result carries ``review_diag`` (session
id, turn count, tail of the result) so the cause can be read from the verdict itself.

Recovering the fence. A review whose final message lacks a readable fence is not given up at
once. The gate first looks for the fence in the session's transcript (an earlier assistant message,
or the text of a plan-mode tool call), since a closing turn can push it out of the final message.
If none is there, it resumes that same session once and asks for the fence alone. The fence
itself may be labelled on its opening line, or on the line just above a plain or ``json`` fence,
and may be indented or use ``~~~``. A verdict found either way has ``recovered_from`` set; the
findings still decide pass or fail exactly as for a fence in the final message.

    ADVANCE_ROADMAP_CLAUDE_REVIEW_MODEL   reviewer model (default claude-opus-5, as review.sh)
    ADVANCE_ROADMAP_REVIEW_EFFORT         reviewer effort (default low, as review.sh)
    ADVANCE_ROADMAP_QA_REVIEW_TIMEOUT_S   fallback review timeout in seconds (default 1200)
    ADVANCE_ROADMAP_CLAUDE_BIN            the claude CLI (default ~/.local/bin/claude)
    ADVANCE_ROADMAP_QA_FENCE_FOLLOWUP     0 skips the resumed ask for a missing fence (default 1)
    ADVANCE_ROADMAP_QA_FOLLOWUP_TIMEOUT_S timeout of that ask in seconds (default 300)
    ADVANCE_ROADMAP_CLAUDE_PROJECTS       Claude projects dir holding transcripts (tests set it)
    ADVANCE_ROADMAP_QA_ROUND_CAP          failed reviews of one branch before it ships anyway (default 3)

Round cap. Jake's rule is that review never waits on a human: when the same branch fails its
review for the ``ADVANCE_ROADMAP_QA_ROUND_CAP``-th time, the verdict becomes ``pass`` with
``round_cap: true`` and the blocking findings listed in ``followups``. Finalize merges it and files
those findings as follow-up tickets. Only real review failures count toward the cap; a gate error
(``source: none``) never ships a branch.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LIB_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(LIB_DIR))
import usage  # noqa: E402  (its live_limit_banner is the one limit detector the advance-roadmap uses)

FENCE_LABEL = "CODE_REVIEW_VERDICT_JSON"
# The label on the fence's own opening line: ```CODE_REVIEW_VERDICT_JSON, indented or not, with
# backticks or tildes. The closing fence must use the same characters.
FENCE_RE = re.compile(r"^[ \t]*(?P<tick>`{3,}|~{3,})[ \t]*" + FENCE_LABEL
                      + r"\b[^\n]*\n(?P<body>.*?)^[ \t]*(?P=tick)[ \t]*$", re.M | re.S)
# The label alone on the line above a plain or json fence, as models often write it:
#   **CODE_REVIEW_VERDICT_JSON**
#   ```json
LABEL_ABOVE_RE = re.compile(r"^(?:[ \t>#*_]|`(?!``))*" + FENCE_LABEL + r"[ \t*_`:]*\r?\n(?:[ \t]*\r?\n)?"
                            r"[ \t]*(?P<tick>`{3,}|~{3,})[ \t]*(?:json)?[ \t]*\r?\n(?P<body>.*?)"
                            r"^[ \t]*(?P=tick)[ \t]*$", re.M | re.S | re.I)
DEFAULT_FOLLOWUP_TIMEOUT_S = 300
DISALLOWED_TOOLS = "Edit,Write,NotebookEdit"
DEFAULT_TIMEOUT_S = 1200
DEFAULT_ROUND_CAP = 3
# How the CLI says a slash command never ran. `claude -p` returns these as an ordinary result (the
# command fails locally), so is_error and the exit code can't be relied on. Anchored to the start
# so a review that merely mentions a limit or a login is not matched. Don't use num_turns instead:
# /code-review output is local-command stdout, so a real review need not count a turn.
NOT_RUN_RE = re.compile(r"\A\s*(Failed to authenticate\b|Authentication error\b|Not logged in\b|Invalid API key\b"
                        r"|You['\u2019]ve hit your [^\n]{0,40}\blimit\b)", re.I)

# Appended after the slash command on its own paragraph: /code-review does not define the fence,
# and text placed before the slash command stops it from expanding.
FENCE_INSTRUCTION = (
    "After the review, your final message must end with exactly one fenced code block labelled "
    f'{FENCE_LABEL} containing {{"findings": [...]}} with one entry per finding '
    '({"file","line","severity","summary"}), or {"findings": []} when there are none.'
)


# The one question asked when a finished review left no readable fence. It resumes that session,
# so the review's own findings are in context; it asks for nothing new.
FOLLOWUP_PROMPT = (
    "Your review is done, but your final message did not end with the required verdict block. "
    "Do not review again and do not run any tools. Reply with exactly one fenced code block whose "
    f"opening line is ```{FENCE_LABEL} and whose body is the JSON object "
    '{"findings": [...]} with one entry per finding from your review '
    '({"file","line","severity","summary"}; severity "nit" for nits), or {"findings": []} '
    "when the review found nothing. Nothing else."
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
    """What the review's result said, kept when it held no verdict. Never changes the verdict."""
    return {
        "session_id": parsed.get("session_id"),
        "subtype": parsed.get("subtype"),
        "stop_reason": parsed.get("stop_reason"),
        "num_turns": parsed.get("num_turns"),
        "result_chars": len(result_text),
        "result_tail": result_text[-600:],
    }


def find_fences(text: str) -> list:
    """Bodies of every verdict fence in ``text``, in the order they appear."""
    found = []
    for rx in (FENCE_RE, LABEL_ABOVE_RE):
        found += [(m.start(), m.group("body")) for m in rx.finditer(text or "")]
    return [body for _, body in sorted(found)]


def parse_review_verdict(text: str) -> dict:
    """Read the last CODE_REVIEW_VERDICT_JSON fence in ``text``.

    Returns {"status": "pass"|"fail"|"none", "findings": [...], "reason": str}. ``none`` means no
    usable fence: missing, not JSON, or without a ``findings`` list of objects. The last fence
    wins, and text after it (a sign-off, a Stop-hook note) is ignored.
    """
    fences = find_fences(text)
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
        # Also in the system prompt: a slash command may treat the prompt's trailing paragraph as
        # its own arguments, and the model never sees it there.
        "--append-system-prompt", FENCE_INSTRUCTION,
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

    if NOT_RUN_RE.match(result_text) and not find_fences(result_text):
        return verdict_of("inconclusive", [], f"review never ran: {' '.join(result_text.split())[:160]}",
                          "none", review_diag(parsed, result_text))

    banner = usage.live_limit_banner(transcript=stdout, exit_code=rc, final_answer=result_text,
                                     provider_result=parsed)
    if banner:
        return verdict_of("inconclusive", [], f"claude at its limit: {' '.join(banner.split())[:160]}", "none")
    if parsed.get("is_error") or rc != 0:
        return verdict_of("fail", [], f"fallback review errored (exit {rc}, is_error={bool(parsed.get('is_error'))})", "none")

    reading = parse_review_verdict(result_text)
    recovered_from = None
    sid = session_id_of(parsed)
    if reading["status"] == "none" and sid:
        # 1. The fence may be in an earlier message of the review's last turn, or in a plan-mode
        #    tool call, rather than in the final message.
        from_transcript = parse_review_verdict(transcript_text(sid))
        if from_transcript["status"] != "none":
            reading, recovered_from = from_transcript, "transcript"
    if reading["status"] == "none" and sid and followup_enabled():
        # 2. Ask the finished session, once, for the fence alone.
        asked = ask_for_fence(repo_dir, sid, runner=runner, model=model, effort=effort, label=label)
        if asked["status"] != "none":
            reading, recovered_from = asked, "follow-up"
        else:
            reading = {**reading, "reason": f"{reading['reason']}; asked again: {asked['reason']}"}
    if reading["status"] == "none":
        return verdict_of("inconclusive", [], reading["reason"], "none", review_diag(parsed, result_text))
    verdict = verdict_of(reading["status"], reading["findings"], reading["reason"], "code_review")
    if recovered_from:
        verdict["recovered_from"] = recovered_from
        verdict["reason"] += f" (fence recovered from the {recovered_from})"
    return verdict


def session_id_of(parsed: dict):
    """The review session's id, if it is a plain id that is safe to put in a path."""
    sid = parsed.get("session_id")
    if not isinstance(sid, str):
        return None
    sid = sid.strip()
    return sid if re.fullmatch(r"[A-Za-z0-9._-]{1,128}", sid) and sid not in (".", "..") else None


def projects_dir() -> str:
    return os.environ.get("ADVANCE_ROADMAP_CLAUDE_PROJECTS") or os.path.join(
        os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects")


def _strings(value):
    """Every string inside a tool call's input, such as plan mode's ExitPlanMode plan."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def transcript_text(sid: str) -> str:
    """The main thread's assistant output in the last turn of session ``sid``'s transcript.

    Text blocks and the strings inside tool calls both count, since in plan mode a model can put
    its final answer in the plan it hands to ExitPlanMode. The prompt echo and other user entries,
    and subagent (sidechain) chatter, never count. Empty when no transcript is found.
    """
    for path in sorted(glob.glob(os.path.join(projects_dir(), "*", sid + ".jsonl"))):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            continue
        parts = []
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or entry.get("isSidechain"):
                continue
            content = (entry.get("message") or {}).get("content")
            if entry.get("type") == "user":
                # A new prompt starts a new turn, and only the last turn's answer counts: a fence
                # from an earlier turn can't stand as this review's verdict. Tool results are
                # part of the same turn.
                if isinstance(content, str) or (isinstance(content, list) and any(
                        isinstance(b, dict) and b.get("type") == "text" for b in content)):
                    parts = []
                continue
            if entry.get("type") != "assistant":
                continue
            if isinstance(content, str):
                parts.append(content)
                continue
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    parts.append(block["text"])
                elif block.get("type") == "tool_use":
                    parts.extend(_strings(block.get("input")))
        if parts:
            return "\n\n".join(parts)
    return ""


def followup_enabled() -> bool:
    return os.environ.get("ADVANCE_ROADMAP_QA_FENCE_FOLLOWUP", "1").strip() != "0"


def ask_for_fence(repo_dir: str, sid: str, *, runner=None, model: str, effort: str, label: str) -> dict:
    """Resume review session ``sid`` once and ask only for the verdict fence.

    Returns a parse_review_verdict reading; ``none`` when the ask could not run or still gave no
    usable fence. Read-only like the review itself.
    """
    runner = runner or default_runner
    timeout_s = float(os.environ.get("ADVANCE_ROADMAP_QA_FOLLOWUP_TIMEOUT_S") or DEFAULT_FOLLOWUP_TIMEOUT_S)
    argv = [
        "python3", claude_session_bin(), "run", "--label", f"roadmap:qa:{label}:fence", "--",
        claude_bin(), "-p", FOLLOWUP_PROMPT, "--resume", sid, "--model", model, "--effort", effort,
        "--permission-mode", "plan", "--disallowedTools", DISALLOWED_TOOLS,
        "--output-format", "json",
    ]
    try:
        rc, stdout = runner(argv, repo_dir, timeout_s)
    except subprocess.TimeoutExpired:
        return {"status": "none", "findings": [], "reason": f"timed out after {int(timeout_s)}s"}
    except Exception as exc:
        return {"status": "none", "findings": [], "reason": f"could not run: {exc}"}
    try:
        parsed = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        parsed = None
    if not isinstance(parsed, dict):
        return {"status": "none", "findings": [], "reason": f"printed no JSON result (exit {rc})"}
    text = parsed.get("result") if isinstance(parsed.get("result"), str) else ""
    if parsed.get("is_error") or rc != 0 or (NOT_RUN_RE.match(text) and not find_fences(text)):
        return {"status": "none", "findings": [], "reason":
                f"errored (exit {rc}): {' '.join(text.split())[:120]}"}
    return parse_review_verdict(text)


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
