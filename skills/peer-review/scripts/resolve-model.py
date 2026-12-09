#!/usr/bin/env python3
"""Resolve the peer-review model alias against the signed-in Codex catalog."""

import argparse
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time


def latest_sol(models):
    candidates = []
    for model in models:
        slug = model["model"]
        match = re.fullmatch(r"gpt-(\d+(?:\.\d+)*)-sol", slug)
        if match:
            version = tuple(map(int, match[1].split(".")))
            # GPT-5.6 Sol is retired from the default reviewer pool.
            if version >= (6,):
                candidates.append((version, slug))
    if not candidates:
        raise RuntimeError("no current Sol model is available in the Codex model picker")
    return max(candidates)[1]


def stop(server):
    """Kill the app server and every process started with it.

    `codex` on PATH can be a wrapper script that runs the real binary as a
    child (Superset installs one in its terminals). Killing only the wrapper
    orphans the server, which keeps stdout open, and closing a pipe that the
    reader thread is blocked on waits for an EOF that never comes. Closing
    stdin first also lets a server that outlives the signal exit on its own.
    """
    try:
        server.stdin.close()
    except OSError:
        pass
    try:
        os.killpg(server.pid, signal.SIGKILL)
    except (AttributeError, OSError):
        # No process groups on this platform, or the group is already gone.
        server.kill()


def list_models(timeout=15):
    with subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        # Own process group, so stop() can signal a wrapper and its children.
        start_new_session=True,
    ) as server:
        messages = queue.Queue()

        def read_messages():
            try:
                for line in server.stdout:
                    messages.put(json.loads(line))
            except (OSError, ValueError) as error:
                messages.put(error)
            finally:
                messages.put(None)

        def send(message):
            server.stdin.write(json.dumps(message) + "\n")
            server.stdin.flush()

        def receive(request_id):
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Codex model lookup timed out")
                try:
                    message = messages.get(timeout=remaining)
                except queue.Empty:
                    raise TimeoutError("Codex model lookup timed out") from None
                if isinstance(message, Exception):
                    raise message
                if message is None:
                    raise RuntimeError("Codex app server exited during model lookup")
                if message.get("id") == request_id:
                    if "error" in message:
                        raise RuntimeError(message["error"]["message"])
                    return message["result"]

        deadline = time.monotonic() + timeout
        reader = threading.Thread(target=read_messages, daemon=True)
        reader.start()
        try:
            send({"id": 0, "method": "initialize", "params": {
                "clientInfo": {"name": "peer-review", "version": "1"},
            }})
            receive(0)
            send({"method": "initialized"})
            params = {"includeHidden": False}
            models = []
            request_id = 1
            while True:
                send({"id": request_id, "method": "model/list", "params": params})
                page = receive(request_id)
                models.extend(page["data"])
                if not page.get("nextCursor"):
                    return models
                params["cursor"] = page["nextCursor"]
                request_id += 1
        finally:
            stop(server)
            reader.join(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("alias", choices=["gpt-latest-sol"])
    args = parser.parse_args()
    try:
        print(latest_sol(list_models()))
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"Could not resolve {args.alias}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
