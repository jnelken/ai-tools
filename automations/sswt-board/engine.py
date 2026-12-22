"""The Chat tab's model call: ask(name, system, user, schema) -> the validated object, or EngineError.

    haiku  `claude -p` on this Mac's signed-in session: no tools, no settings, no transcript
    fake   deterministic, no process; the default under SSWT_BOARD_DRY_RUN=1
    luna   registered but not offered yet (docs/plans/sswt-board-chat.md, step 6)

SSWT_BOARD_CHAT_ENGINE forces one. The child gets an allowlisted environment (so no
ANTHROPIC_* or CLAUDE_CODE_* value reaches it), an empty sandbox directory as cwd, the prompt
on stdin, and a time limit.
"""
import json
import os
import pwd
import re
import signal
import subprocess
import tempfile

TIMEOUT_S = 90
ENV_KEYS = ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "SHELL", "LANG")
SANDBOX_PREFIX = "sswt-chat-"


class EngineError(Exception):
    pass


def child_env():
    env = {k: os.environ[k] for k in ENV_KEYS if os.environ.get(k)}
    me = pwd.getpwuid(os.getuid())
    # claude reports "Login expired" without USER, and launchd doesn't promise it.
    for key, value in (("HOME", me.pw_dir), ("USER", me.pw_name), ("LOGNAME", me.pw_name),
                       ("SHELL", me.pw_shell), ("TMPDIR", tempfile.gettempdir()), ("PATH", "/usr/bin:/bin")):
        env.setdefault(key, value)
    return env


def claude_bin():
    """The real CLI, not the Paradev wrapper that comes first on PATH."""
    override = os.environ.get("SSWT_BOARD_CHAT_CLAUDE_BIN")
    if override:
        return override
    real = os.path.expanduser("~/.local/bin/claude")
    return real if os.access(real, os.X_OK) else "claude"


def haiku_argv(system, schema):
    return [claude_bin(), "-p", "--model", "haiku", "--effort", "low", "--tools", "", "--strict-mcp-config",
            "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
            "--system-prompt", system, "--json-schema", json.dumps(schema), "--output-format", "json"]


def haiku(system, user, schema):
    try:
        limit = float(os.environ.get("SSWT_BOARD_CHAT_TIMEOUT_S") or TIMEOUT_S)
    except ValueError:
        limit = TIMEOUT_S
    with tempfile.TemporaryDirectory(prefix=SANDBOX_PREFIX) as cwd:
        try:
            proc = subprocess.Popen(haiku_argv(system, schema), cwd=cwd, env=child_env(), stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                                    errors="replace", start_new_session=True)
        except OSError as e:
            raise EngineError("couldn't start claude: %s" % e)
        try:
            out, err = proc.communicate(user, timeout=limit)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.communicate()
            raise EngineError("timed out after %ds" % limit)
    try:
        res = json.loads(out)
    except ValueError:
        res = None
    if not isinstance(res, dict):
        raise EngineError("claude gave no JSON (exit %s) %s" % (proc.returncode, (err or "").strip()[:200]))
    # A failed call still says subtype "success": only is_error and the exit code count.
    if proc.returncode != 0 or res.get("is_error"):
        raise EngineError("claude failed (exit %s): %s" % (proc.returncode, str(res.get("result") or "")[:200]))
    data = res.get("structured_output")
    if not isinstance(data, dict):
        raise EngineError("claude returned no structured output")
    return data


def fake(system, user, schema):
    """Ranks in the order given. A message containing "engine-fail" fails; "remember X" stores X."""
    found = re.search(r"^Jake's message: (.*)$", user, re.M)
    said = json.loads(found.group(1)) if found else ""
    if "engine-fail" in said:
        raise EngineError("fake failure")
    note = re.search(r"\bremember (.+)", said)
    focus = re.search(r"^(.{1,60}?\bfirst)\b", said)
    out = {"reply": "Ranked in board order.", "focus": focus.group(1) if focus else "",
           "remember": [note.group(1)] if note else [], "forget": []}
    queue = schema["properties"].get("queue")
    if queue:
        handles = queue["items"]["properties"]["s"]["enum"]
        out.update(queue=[{"s": s, "why": "board order"} for s in handles], surface=handles[0], later=[],
                   ask={"a": handles[0], "b": handles[1], "prompt": "Which first?"} if len(handles) > 1 else None)
    return out


def luna(system, user, schema):
    raise EngineError("the Luna engine isn't built yet")


ENGINES = {"haiku": (haiku, "Haiku"), "fake": (fake, "Fake"), "luna": (luna, "Luna")}
VISIBLE = ("haiku",)


def selected(saved=None):
    forced = os.environ.get("SSWT_BOARD_CHAT_ENGINE")
    if forced in ENGINES:
        return forced
    if os.environ.get("SSWT_BOARD_DRY_RUN") == "1":
        return "fake"
    return saved if saved in VISIBLE else "haiku"


def label(name):
    return ENGINES[name][1]


def ask(name, system, user, schema):
    return ENGINES[name][0](system, user, schema)
