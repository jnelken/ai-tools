"""Read the private handoff receipts needed to identify live sswt-board terminals."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import sys
import time
import zlib

ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
UUID = re.compile(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}")
REMOTE_HOSTS = {"jake2"}
BATCH_SIZE = 64
RETRY_SECONDS = 60
MAX_PAYLOAD = 96 * 1024
_remote_cache = {}


def ident(value, pattern=ID):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def safe_receipt(row, host_id=None):
    """Return identity fields only. The board must never receive the brief or its path."""
    if not isinstance(row, dict) or row.get("status") != "verified":
        return None
    if not all(ident(row.get(key)) for key in ("workspace", "terminal", "sourceClaudeSessionId")):
        return None
    if not ident(row.get("codexSessionId"), UUID):
        return None
    recorded_host = row.get("hostId")
    if recorded_host is not None and (not ident(recorded_host) or (host_id and recorded_host != host_id)):
        return None
    pane = row.get("paneId")
    if pane is not None and not ident(pane):
        return None
    return {key: row.get(key) for key in ("sourceClaudeSessionId", "codexSessionId",
                                         "workspace", "terminal", "hostId", "paneId")}


def unique(rows, wanted):
    found, conflicts = {}, set()
    for row in rows:
        key = (row["workspace"], row["terminal"])
        if key not in wanted:
            continue
        if key in found and found[key] != row:
            conflicts.add(key)
        found[key] = row
    return {key: row for key, row in found.items() if key not in conflicts}


def local_records(home, wanted, host_id=None):
    if not wanted:
        return {}
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path(home) / ".claude")
    rows = []
    for path in (config / "handoffs" / "codex").glob("*.launch.json"):
        try:
            with path.open(encoding="utf-8") as handle:
                row = safe_receipt(json.loads(handle.read(8192)), host_id)
        except (OSError, ValueError):
            continue
        if row and path.name == row["sourceClaudeSessionId"] + ".launch.json":
            rows.append(row)
    return unique(rows, wanted)


def codex_terminals(data):
    return {(ws["id"], term["id"])
            for ws in data.get("snapshot", {}).get("workspaces", [])
            if ident(ws.get("id"))
            for term in ws.get("terminals") or []
            if ident(term.get("id")) and (term.get("agent") or {}).get("id") == "codex"}


def export(nonce, pairs):
    wanted = {(ws, term) for ws, term in (pair.split(":", 1) for pair in pairs)
              if ident(ws) and ident(term)}
    values = [dict(row, status="verified") for row in local_records(Path.home(), wanted).values()]
    packet = base64.b64encode(zlib.compress(json.dumps(values).encode())).decode()
    digest = hashlib.sha256(packet.encode()).hexdigest()
    print(f"SSWT-RECEIPTS:{nonce}:{digest}:{packet}:END")


def fetch_peer(host, pjson, wanted):
    # Use the same CLI relay as session-scorecard. Close the helper PTY even on a stale/failed read.
    nonce = secrets.token_hex(8)
    pairs = shlex.join(f"{ws}:{term}" for ws, term in sorted(wanted))
    command = ('python3 -B "${AI_TOOLS_HOME:-$HOME/.ai-tools}/lib/sswt_handoff_receipts.py" '
               f"{nonce} {pairs}")
    workspace = sorted(wanted)[0][0]
    placement = ("--host", host.id, "--workspace", workspace)
    reply = pjson("terminals", "create", *placement, "--command", command, timeout=8)
    terminal = reply.get("terminalId")
    if not ident(terminal):
        raise ValueError("missing receipt reader terminal")
    try:
        for delay in (0.25, 0.5, 1.0):
            time.sleep(delay)
            reply = pjson("terminals", "read", *placement, "--terminal", terminal, "--max-lines", "400", timeout=5)
            screen = "".join(reply.get("text", "").split())
            match = re.search(rf"SSWT-RECEIPTS:{nonce}:([a-f0-9]{{64}}):([A-Za-z0-9+/=]+):END", screen)
            if not match:
                continue
            packet = match[2]
            if hashlib.sha256(packet.encode()).hexdigest() != match[1]:
                raise ValueError("truncated receipt response")
            decoder = zlib.decompressobj()
            payload = decoder.decompress(base64.b64decode(packet, validate=True), MAX_PAYLOAD)
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise ValueError("invalid receipt response")
            values = json.loads(payload)
            if not isinstance(values, list):
                raise ValueError("invalid receipt list")
            rows = (safe_receipt(value, host.id) for value in values)
            return unique((row for row in rows if row), wanted)
        raise ValueError("receipt response missing")
    finally:
        try:
            pjson("terminals", "close", *placement, "--terminal", terminal, timeout=5)
        except (OSError, RuntimeError, ValueError):
            pass


def collect(host, data, pjson, home):
    wanted = codex_terminals(data)
    if host.local:
        return local_records(home, wanted, host.id)
    if host.name not in REMOTE_HOSTS or not host.online:
        return {}
    state = _remote_cache.setdefault(host.id, {"next": 0, "seen": {}, "receipts": {}})
    seen = state["seen"] = {key: count for key, count in state["seen"].items() if key in wanted}
    receipts = state["receipts"] = {key: row for key, row in state["receipts"].items() if key in wanted}
    remaining = sorted(wanted - receipts.keys(), key=lambda key: (seen.get(key, 0), key))
    batch = {key for key in remaining[:BATCH_SIZE] if seen.get(key, 0) < 2}
    now = time.monotonic()
    if batch and now >= state["next"]:
        state["next"] = now + RETRY_SECONDS
        for key in batch:
            seen[key] = seen.get(key, 0) + 1
        try:
            receipts.update(fetch_peer(host, pjson, batch))
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError, zlib.error):
            pass
    return dict(receipts)


if __name__ == "__main__":
    export(sys.argv[1], sys.argv[2:])
