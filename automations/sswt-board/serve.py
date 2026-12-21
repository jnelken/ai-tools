#!/usr/bin/env python3
"""sswt lifecycle board: every live agent terminal as a card, with worktrees retained when idle.

    serve.py [--port 8425]

GET  /                     the page (static/board.html, with this launch's action token)
GET  /chat                 the same page as the Chat tab (static/chat.js takes over the board area)
GET  /api/chat             the Chat tab's queue, messages and memory (chat.py); this Mac's page only
POST /api/chat             {token, kind, ...}: start | say | rerank | pick | event | forget | engine
GET  /api/board            the latest board JSON (recomputed in the background every 15 s)
GET  /api/action/preview   ?workspaceId=&action=  what an action would run; Reap's gate checklist
POST /api/action           {workspaceId, action, token, letters?, hash?}
POST /api/refresh          {token}  collect fresh host snapshots
POST /api/mark             {token, key, on, label?}  star or unstar a card key (marks.py)
POST /api/prefs            {token, name, value}  remember a page pref: filters, order, display (state.py)
POST /api/snooze           {token, id, on, until?}  hide a card until a time, or until its stage changes

Bound to 127.0.0.1. Host and Origin are checked so another web page can't drive it or
DNS-rebind to it. Reached through *.ts.net (Tailscale Serve) the page is read-only: actions
are refused. SSWT_BOARD_DRY_RUN=1 logs each action's commands instead of running them.
Skeleton from automations/machine-status/serve.py; Host/Origin check as in
dotfiles/automations/paradev/serve.py.
"""
import argparse
import hmac
import json
import os
import secrets
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import actions  # noqa: E402
import board  # noqa: E402
import chat  # noqa: E402
import marks  # noqa: E402
import snooze  # noqa: E402
import state  # noqa: E402

STATIC = os.path.join(HERE, "static")
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
TOKEN = secrets.token_urlsafe(24)
MAX_BODY = 16 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "sswt-board"

    def _local_hosts(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host(self):
        return (self.headers.get("Host") or "").lower()

    def _tailnet(self):
        return self._host().split(":", 1)[0].endswith(".ts.net")

    def _read_allowed(self):
        """GET: this Mac, or a tailnet peer through Tailscale Serve (which sets the Host)."""
        host, origin = self._host(), self.headers.get("Origin")
        ok = lambda hp: hp in self._local_hosts() or hp.split(":", 1)[0].endswith(".ts.net")  # noqa: E731
        return bool(host) and ok(host) and (origin is None or ok(origin.split("//", 1)[-1].lower()))

    def _write_allowed(self):
        """Actions: only from the page on this Mac — exact Host, exact Origin, never *.ts.net."""
        host, origin = self._host(), (self.headers.get("Origin") or "").lower()
        local = self._local_hosts()
        return host in local and origin in {f"http://{h}" for h in local}

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def _static(self, name):
        path = os.path.realpath(os.path.join(STATIC, name))
        ext = os.path.splitext(path)[1]
        if not path.startswith(STATIC + os.sep) or ext not in TYPES or not os.path.isfile(path):
            return self._send(404, {"error": "not found"})
        with open(path, "rb") as f:
            data = f.read()
        if name in ("board.html", "productivity.html"):
            token = "" if self._tailnet() else TOKEN
            data = data.replace(b"__SSWT_TOKEN__", token.encode())
            data = data.replace(b"__SSWT_PREFS__", prefs_json().encode())
        self._send(200, data, TYPES[ext])

    def do_GET(self):
        if not self._read_allowed():
            return self._send(403, {"error": "forbidden host or origin"})
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        for prefix in ("/board",):  # also served under /board when mounted by Tailscale Serve
            if path.startswith(prefix + "/") or path == prefix:
                path = path[len(prefix):] or "/"
        if path in ("/", "/index.html", "/chat"):
            return self._static("board.html")
        if path == "/productivity":
            return self._static("productivity.html")
        if path == "/api/productivity":
            if not self._write_allowed_get():
                return self._send(403, {"error": "Open Productivity on jake1."})
            try:
                with open(os.path.expanduser("~/.claude/automations/session-scorecard/history.json"), "rb") as f:
                    return self._send(200, f.read())
            except OSError:
                return self._send(503, {"error": "Waiting for the first history collection."})
        if path == "/api/board":
            data, err = board.get()
            if data is None:
                return self._send(503, {"error": err or "still collecting"})
            readonly = self._tailnet() or not self._write_allowed_get()
            return self._send(200, dict(data, readOnly=readonly, dryRun=actions.dry_run(), now=time.time(), error=err))
        if path == "/api/chat":
            if not (self._write_allowed_get() and self._token_ok(self.headers.get("X-Board-Token"))):
                return self._send(403, {"error": "Chat is only available from this Mac's page"})
            board.get(wait_s=0)  # a page is looking: keep the board refreshing
            return self._send(200, chat.view())
        if path == "/api/action/preview":
            if not (self._write_allowed_get() and self._token_ok(self.headers.get("X-Board-Token"))):
                return self._send(403, {"error": "actions are only available from this Mac's page"})
            q = parse_qs(url.query)
            try:
                return self._send(200, actions.preview((q.get("workspaceId") or [""])[0], (q.get("action") or [""])[0]))
            except actions.Refused as e:
                return self._send(409, {"ok": False, "error": str(e)})
        return self._static(path.lstrip("/"))

    def _write_allowed_get(self):
        """A GET from this Mac's page (same-origin fetches may omit Origin, so Host decides)."""
        origin = (self.headers.get("Origin") or "").lower()
        local = self._local_hosts()
        return self._host() in local and (not origin or origin in {f"http://{h}" for h in local})

    def _token_ok(self, token):
        return isinstance(token, str) and hmac.compare_digest(token, TOKEN)

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/action", "/api/refresh", "/api/mark", "/api/prefs", "/api/snooze", "/api/chat"):
            return self._send(404, {"error": "not found"})
        if self._tailnet() or not self._write_allowed():
            return self._send(403, {"error": "actions are refused here (read-only over the tailnet)"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY or "json" not in (self.headers.get("Content-Type") or ""):
                raise ValueError("bad request body")
            payload = json.loads(self.rfile.read(n))
            if not isinstance(payload, dict):
                raise ValueError("bad request body")
        except ValueError as e:
            return self._send(400, {"ok": False, "error": str(e)})
        if not self._token_ok(payload.get("token")):
            return self._send(403, {"ok": False, "error": "bad token; reload the page"})
        if path in ("/api/mark", "/api/prefs", "/api/snooze"):
            return self._send(*save_state(path, payload))
        if path == "/api/chat":
            try:
                return self._send(200, chat.post(payload))
            except chat.Busy as e:
                return self._send(409, {"ok": False, "error": str(e)})
            except ValueError as e:
                return self._send(400, {"ok": False, "error": str(e)})
        if path == "/api/refresh":
            data, err = board.refresh_now()
            if err:
                return self._send(503, {"error": err})
            return self._send(200, dict(data, readOnly=False, dryRun=actions.dry_run(), now=time.time(), error=None))
        try:
            res = actions.run_action(str(payload.get("workspaceId") or ""), str(payload.get("action") or ""), payload)
            if res.get("ok") and not res.get("dryRun") and payload.get("action") in ("send", "reply"):
                try:
                    chat.note_answered(str(payload.get("workspaceId")))
                except Exception:  # the reply is already typed: an error here would get it sent twice
                    traceback.print_exc()
            return self._send(200 if res.get("ok") else 502, res)
        except actions.Refused as e:
            return self._send(409, {"ok": False, "error": str(e)})
        except Exception as e:  # report, don't crash the server
            actions.log(f"action error: {e!r}")
            return self._send(500, {"ok": False, "error": str(e)[:300]})

    def log_message(self, fmt, *args):
        if "/api/board" in (args[0] if args else "") or "GET /api/chat" in (args[0] if args else ""):
            return
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))


def prefs_json():
    """The saved page prefs (filters, pill order, display), inlined into the page; `<` escaped for the script tag."""
    prefs = state.load("prefs")
    return json.dumps({k: prefs[k] for k in state.NAMES if k in prefs}).replace("<", "\\u003c")


def save_state(path, payload):
    """(status, body) for /api/mark, /api/prefs and /api/snooze. They only change the board's own
    state files, then mark the cached board at once; the next poll does the same."""
    try:
        if path == "/api/prefs":
            return 200, {"ok": True, "value": state.set_pref(str(payload.get("name") or ""), payload.get("value"))}
        if path == "/api/snooze":
            with board._cond:
                card = board.find_card(str(payload.get("id") or ""))
            data = snooze.set_snooze(payload.get("id"), payload.get("on") is True, payload.get("until"), card)
        else:
            data = marks.set_mark(payload.get("key"), payload.get("on") is True, payload.get("label"))
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    with board._cond:
        cached = board._state["board"]
        if cached is not None and path == "/api/snooze":
            snooze.apply(cached, data, time.time())
        elif cached is not None:
            marks.apply(cached, data)
    return 200, {"ok": True, "keys": sorted(data)}


class BoardServer(ThreadingHTTPServer):
    # A page requests nine scripts at once; the default backlog of five can drop one.
    request_queue_size = 64


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("SSWT_BOARD_PORT", "8425")))
    a = ap.parse_args()
    srv = BoardServer(("127.0.0.1", a.port), Handler)
    board.start()
    print(f"sswt board on http://127.0.0.1:{a.port}/{' (dry run)' if actions.dry_run() else ''}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
