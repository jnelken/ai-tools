"""Session registry, transcript and host-service I/O for the terminal-title hook."""
import json
import os
import re
import sys
import urllib.parse
import urllib.request

TIMEOUT = 2.0

def debug(msg):
    path = os.environ.get("SUPERSET_TAB_TITLE_DEBUG")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(msg.rstrip("\n") + "\n")
    except OSError:
        pass

def read_stdin():
    try:
        raw = sys.stdin.read()
    except Exception:
        return {}, ""
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    return (data if isinstance(data, dict) else {}), raw

def extract_prompt(data):
    """Tolerant of both harnesses: Claude sends `prompt`; Codex's shape is
    unverified so several plausible keys are tried."""
    for key in ("prompt", "user_prompt", "text", "message", "input"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    items = data.get("items")
    if not isinstance(items, list):
        turn = data.get("payload", {})
        turn = turn.get("UserTurn", {}) if isinstance(turn, dict) else {}
        items = turn.get("items") if isinstance(turn, dict) else None
    if isinstance(items, list):
        texts = [i.get("text") for i in items if isinstance(i, dict) and isinstance(i.get("text"), str)]
        if texts:
            return " ".join(texts)
    return ""

def last_assistant_entry(transcript_path):
    """Last non-sidechain assistant entry of a JSONL transcript, or None."""
    if not transcript_path or not os.path.isfile(transcript_path):
        return None
    last = None
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict) or entry.get("type") != "assistant":
                    continue
                if entry.get("isSidechain"):
                    continue
                last = entry
    except OSError:
        return None
    return last

def final_text_and_tool(data):
    """(final assistant text, name of a trailing tool_use) for a Stop event."""
    text = data.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text, None
    entry = last_assistant_entry(data.get("transcript_path"))
    if entry is None:
        return "", None
    content = entry.get("message", {})
    content = content.get("content") if isinstance(content, dict) else None
    if isinstance(content, str):
        return content, None
    if not isinstance(content, list):
        return "", None
    texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    tools = [b.get("name", "") for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
    return "\n".join(t for t in texts if isinstance(t, str)), (tools[-1] if tools else None)

def claude_session_name(session_id):
    """(name, source) from ~/.claude/sessions/<pid>.json for this session.

    Claude Code keeps every live session's display name there: source "user"
    is /rename, "auto" is its own first-prompt title, "derived" is the branch
    or cwd (noise — ignored). Hook-set repo#N names identify the PR. Mirroring it means /rename renames the tab too.
    """
    if not session_id:
        return "", ""
    d = os.environ.get("SUPERSET_TAB_TITLE_SESSIONS_DIR") or os.path.expanduser("~/.claude/sessions")
    try:
        names = os.listdir(d)
    except OSError:
        return "", ""
    for n in names:
        if not n.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, n), encoding="utf-8") as fh:
                s = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(s, dict) and s.get("sessionId") == session_id:
            name = s.get("name")
            source = s.get("nameSource")
            if isinstance(name, str) and name.strip() and (source in ("user", "auto") or (source == "hook" and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)?#\d+", name.strip()))):
                return name.strip(), source
            return "", ""
    return "", ""

def manifests():
    """[(endpoint, token)] — the env's org first, then every other org."""
    home = os.environ.get("SUPERSET_HOME_DIR") or os.path.expanduser("~/.superset")
    host_dir = os.path.join(home, "host")
    org = os.environ.get("SUPERSET_ORGANIZATION_ID", "")
    out = []
    try:
        names = sorted(os.listdir(host_dir), key=lambda n: (n != org, n))
    except OSError:
        return out
    for name in names:
        path = os.path.join(host_dir, name, "manifest.json")
        try:
            with open(path, encoding="utf-8") as fh:
                m = json.load(fh)
            if isinstance(m, dict) and m.get("endpoint") and m.get("authToken"):
                out.append((m["endpoint"].rstrip("/"), m["authToken"]))
        except (OSError, ValueError):
            continue
    return out

def trpc(endpoint, token, proc, payload, mutation):
    url = endpoint + "/trpc/" + proc
    body = json.dumps({"json": payload}).encode()
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if mutation:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    else:
        req = urllib.request.Request(url + "?input=" + urllib.parse.quote(body.decode()), headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode())

def current_custom_title(terminal_id, workspace_id):
    for endpoint, token in manifests():
        try:
            data = trpc(endpoint, token, "terminal.list", {"workspaceId": workspace_id}, False)
        except Exception as exc:  # noqa: BLE001 — any failure means "unknown"
            debug("list failed %s: %s" % (endpoint, exc))
            continue
        sessions = data.get("result", {}).get("data", {}).get("json", {}).get("sessions", [])
        for s in sessions:
            if isinstance(s, dict) and s.get("terminalId") == terminal_id:
                return s.get("customTitle") or "", (endpoint, token)
    return None, None

def rename(terminal_id, workspace_id, title, preferred=None):
    candidates = ([preferred] if preferred else []) + [m for m in manifests() if m != preferred]
    for endpoint, token in candidates:
        try:
            trpc(endpoint, token, "terminal.rename",
                 {"terminalId": terminal_id, "workspaceId": workspace_id, "title": title}, True)
            debug("renamed via %s -> %r" % (endpoint, title))
            return True
        except Exception as exc:  # noqa: BLE001
            debug("rename failed %s: %s" % (endpoint, exc))
    return False

def state_path(terminal_id):
    d = os.environ.get("SUPERSET_TAB_TITLE_STATE_DIR") or os.path.expanduser("~/.cache/superset-tab-title")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        return None
    return os.path.join(d, re.sub(r"[^A-Za-z0-9_-]", "_", terminal_id) + ".json")

def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            s = json.load(fh)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}

def save_state(path, state):
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
    except OSError:
        pass
