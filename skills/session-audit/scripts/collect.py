#!/usr/bin/env python3
"""Read local assistant history and summarize or page through likely human turns."""

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
ATTACHMENTS = ("system-reminder", "local-command-caveat", "local-command-stdout",
               "command-name", "command-message", "command-args", "environment_context",
               "user-prompt-submit-hook")
ATTACHMENT_TAGS = "|".join(ATTACHMENTS)
ATTACHMENT = re.compile(rf"<({ATTACHMENT_TAGS})\b[^>]*>.*?</\1>", re.S)
GENERATED = re.compile(
    r"^(?:<(?:codex_internal_context|skill|permissions instructions|task-notification|"
    r"bash-(?:input|stdout)|subagent_notification|teammate-message)\b|# AGENTS\.md instructions|"
    r"(?:<pasted_content[^>]*>\s*)?(?:handoff:|# brief:|task in .*\(services/|"
    r"build v1 of the \*\*sswt board|(?:follow-up for|bug from|next iteration from) Jake\b|"
    r"Jake.s next iteration:))", re.I
)


@dataclass(frozen=True)
class Turn:
    source: str
    session: str
    timestamp: datetime
    cwd: str
    message: str
    preceding: str
    event: str
    path: Path
    line: int
    replied_at: datetime = None


def parse_timestamp(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (AttributeError, ValueError):
        return None


def content_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", "") for part in content or []
                     if isinstance(part, dict) and part.get("type") in
                     {"text", "input_text", "output_text"})


def run_command(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=30)


def memex_coverage(start):
    """Check the newest indexed sessions without refreshing or updating the index."""
    result = {}
    for source in ("claude", "codex"):
        try:
            run = run_command("memex", "--no-update-check", "--non-interactive", "sessions",
                              "--machine", "local", "--origin", "interactive", "--source",
                              source, "--since", start.isoformat(), "--limit", "1")
            if run.returncode:
                result[source] = {"error": "index query failed"}
                continue
            latest = next(iter(run.stdout.splitlines()), None)
            result[source] = {"latest_activity": json.loads(latest).get("last_at") if latest else None}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            result[source] = {"error": "index unavailable"}
    return result


def transcript_paths(home):
    claude = {home / ".claude"}
    claude.update((home / ".claude-profiles").glob("*"))
    codex = {home / ".codex", home / ".codex-work", home / ".codex-personal"}
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        claude.add(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser())
    for roots, source, glob in ((claude, "claude", "projects/*/*.jsonl"),
                                 (codex, "codex", "sessions/*/*/*/*.jsonl")):
        paths = {p.resolve() for root in roots for p in root.glob(glob)}
        for path in sorted(paths):
            yield source, path


def human_claude(row):
    return (not any(row.get(key) for key in ("isMeta", "isSidechain", "sourceToolUseID",
                                          "isCompactSummary", "isVisibleInTranscriptOnly"))
            and (row.get("turnOrigin") == "human" or
                 (row.get("origin") or {}).get("kind") == "human")
            and row.get("promptSource") not in {"sdk", "system"})


def read_turns(source, path, start, until, errors):
    session, cwd = path.stem, ""
    preceding = ""
    replied_at = None
    interactive = False
    with path.open(encoding="utf-8", errors="replace") as transcript:
        for line, raw in enumerate(transcript, 1):
            try:
                row = json.loads(raw)
            except ValueError:
                errors["unreadable_records"] += 1
                continue
            if not isinstance(row, dict):
                continue
            kind = row.get("type")
            event = row.get("uuid", str(line))
            if source == "claude":
                if kind not in {"user", "assistant"} or row.get("isSidechain"):
                    continue
                message = content_text(row.get("message", {}).get("content"))
                if kind == "user" and not human_claude(row):
                    continue
                session = row.get("sessionId", session)
                cwd = row.get("cwd", cwd)
            else:
                payload = row.get("payload", {})
                if kind == "session_meta":
                    session = payload.get("id", session)
                    cwd = payload.get("cwd", "")
                    interactive = payload.get("source") in ("cli", "vscode", "app-server", "chat")
                if not interactive or kind != "response_item" or payload.get("type") != "message":
                    continue
                kind = payload.get("role")
                if kind not in {"user", "assistant"}:
                    continue
                message = content_text(payload.get("content"))
                event = payload.get("id") or str(line)
            if not message:
                continue
            if kind == "assistant":
                replied_at = parse_timestamp(row.get("timestamp"))
                preceding = (preceding + "\n" + message)[-12000:]
                continue
            message = ATTACHMENT.sub("", message).strip()
            if not message or GENERATED.match(message):
                continue
            stamp = parse_timestamp(row.get("timestamp"))
            if stamp and start <= stamp < until:
                yield Turn(source, session, stamp, cwd or "", message, preceding.strip(),
                           event, path, line, replied_at)
            preceding = ""
            replied_at = None


@lru_cache(maxsize=None)
def checkout(cwd):
    if re.search(r"/(?:worktrees?|\.worktrees)/", cwd):
        return "worktree"
    if not cwd or not Path(cwd).is_dir():
        return "uncertain"
    try:
        result = run_command("git", "-C", cwd, "rev-parse", "--path-format=absolute",
                             "--git-dir", "--git-common-dir")
    except (OSError, subprocess.TimeoutExpired):
        return "uncertain"
    if result.returncode:
        return "non-repo" if "not a git repository" in result.stderr else "uncertain"
    paths = result.stdout.splitlines()
    if len(paths) != 2:
        return "uncertain"
    return "checkout" if Path(paths[0]).resolve() == Path(paths[1]).resolve() else "worktree"


def weight(cwd):
    return 2 if checkout(cwd) in {"checkout", "non-repo"} else 1


def collect(home, start, until):
    counts = Counter()
    turns = []
    for source, path in transcript_paths(home):
        try:
            if path.stat().st_mtime < start.timestamp():
                continue
            counts[f"{source}_files"] += 1
            turns.extend(read_turns(source, path, start, until, counts))
        except OSError:
            counts[f"{source}_read_errors"] += 1
    emitted, last_message = set(), {}
    accepted = []
    for turn in sorted(turns, key=lambda x: x.timestamp):
        event = (turn.source, turn.session, turn.event if turn.source == "claude" else
                 (turn.event, turn.timestamp))
        signature = (turn.source, turn.session, turn.message)
        if event in emitted or (signature in last_message and
                                turn.timestamp - last_message[signature] < timedelta(seconds=90)):
            counts["duplicates"] += 1
            continue
        emitted.add(event)
        last_message[signature] = turn.timestamp
        accepted.append(turn)
    return accepted, counts


def bounds(value):
    if value:
        stamp = datetime.fromisoformat(value)
        until = stamp.replace(tzinfo=NY) if stamp.tzinfo is None else stamp.astimezone(NY)
    else:
        until = datetime.now(NY)
    return until - timedelta(days=14), until - timedelta(days=7), until


def summarize(turns):
    return {"turns": len(turns), "sessions": len({(t.source, t.session) for t in turns}),
            "sources": dict(Counter(t.source for t in turns)),
            "locations": dict(Counter(checkout(t.cwd) for t in turns)),
            "weighted_turns": sum(weight(t.cwd) for t in turns),
            "active_dates": dict(sorted(Counter(t.timestamp.astimezone(NY).date().isoformat()
                                               for t in turns).items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--until", help="Exclusive end, ISO date/time interpreted in New York if offset-free")
    parser.add_argument("--window", choices=("recent", "prior"), default="recent")
    parser.add_argument("--search", help="Case-insensitive regex over user messages")
    parser.add_argument("--session", help="Match a session ID or prefix")
    parser.add_argument("--turns", action="store_true", help="Page all qualifying turns")
    parser.add_argument("--context", action="store_true", help="Include preceding assistant text")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--chars", type=int, default=450, help="Maximum characters per message")
    args = parser.parse_args()
    if not (0 <= args.offset and 1 <= args.limit <= 200 and 1 <= args.chars <= 12000):
        parser.error("Use offset >= 0, limit 1–200, and chars 1–12000")
    try:
        older, split, until = bounds(args.until)
        pattern = re.compile(args.search, re.I) if args.search else None
    except (ValueError, re.error) as error:
        parser.error(str(error))
    start, end = (split, until) if args.window == "recent" else (older, split)
    turns, counts = collect(Path.home(), start, end)
    report = {"window": args.window, "from": start.isoformat(), "until": end.isoformat(),
              "memex_local_index": memex_coverage(start), "scan": counts, **summarize(turns)}
    if args.turns or pattern or args.session:
        selected = [t for t in turns if (not pattern or pattern.search(t.message)) and
                    (not args.session or t.session.startswith(args.session))]
        report["matched"] = summarize(selected)
        page = selected[args.offset:args.offset + args.limit]
        report["records"] = [
            {"source": t.source, "session": t.session, "timestamp": t.timestamp.isoformat(),
             "path": str(t.path), "line": t.line, "weight": weight(t.cwd),
             "message": t.message[:args.chars],
             **({"preceding": t.preceding[-args.chars:]} if args.context else {})}
            for t in page
        ]
        next_offset = args.offset + len(page)
        report["next_offset"] = next_offset if next_offset < len(selected) else None
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
