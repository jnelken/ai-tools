"""Manual refresh waits for a collection started after the request."""
import sys
import threading
import json
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import board
import sessions
import serve
import collect as C


class Refresh(unittest.TestCase):
    def test_request_during_collection_runs_another_pass(self):
        started = threading.Event()
        proceed = threading.Event()
        calls = []
        def compute():
            calls.append(len(calls) + 1)
            if len(calls) == 1:
                started.set()
                self.assertTrue(proceed.wait(2))
            return {"run": len(calls)}
        with mock.patch.object(board, 'compute', side_effect=compute):
            worker = threading.Thread(target=board.loop, daemon=True)
            worker.start()
            self.assertTrue(started.wait(2))
            result = []
            request = threading.Thread(target=lambda: result.append(board.refresh_now(wait_s=2)))
            request.start()
            with board._cond:
                self.assertTrue(board._cond.wait_for(lambda: board._state['requested'] > 0, timeout=2))
            proceed.set()
            request.join(2)
            self.assertEqual(result, [({'run': 2}, None)])

    def test_closing_session_removes_it_and_keeps_an_existing_worktree(self):
        host = C.Host('h', 'jake1', True, True)
        meta = {'id': 'ws', 'name': 'feature', 'type': 'worktree', 'branch': 'feature'}
        term = {'id': 't', 'title': '○ agent', 'agent': {'id': 'claude', 'state': 'idle'}}
        data = {'projects': [], 'workspaces': [meta], 'snapshot': {'workspaces': [{'id': 'ws', 'terminals': [term]}]}}
        worktree = {'id': 'ws', 'workspace_id': 'ws', 'kind': 'sswt', 'branch': 'feature'}
        before = sessions.cards_for(host, data, [worktree], {}, {})
        self.assertEqual([(c['kind'], c['id']) for c in before], [('session', 't')])
        data['snapshot']['workspaces'][0]['terminals'] = []
        after = sessions.cards_for(host, data, [worktree], {}, {})
        self.assertEqual([(c['kind'], c['id']) for c in after], [('worktree', 'ws')])
        data['workspaces'] = []
        data['snapshot']['workspaces'] = []
        after_reap = sessions.cards_for(host, data, [], {}, {})
        self.assertEqual(after_reap, [])

    def test_refresh_endpoint_checks_token_and_returns_new_board(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), serve.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = 'http://127.0.0.1:' + str(server.server_port)
        def post(token):
            request = urllib.request.Request(origin + '/api/refresh', data=json.dumps({'token': token}).encode(),
                headers={'Content-Type': 'application/json', 'Origin': origin}, method='POST')
            return urllib.request.urlopen(request, timeout=2)
        with mock.patch.object(board, 'refresh_now', return_value=({'columns': [], 'generatedAt': 42}, None)) as refresh:
            with self.assertRaises(urllib.error.HTTPError) as denied:
                post('wrong')
            self.assertEqual(denied.exception.code, 403)
            refresh.assert_not_called()
            with post(serve.TOKEN) as response:
                self.assertEqual(json.load(response)['generatedAt'], 42)
            refresh.assert_called_once()
        with mock.patch.object(board, 'refresh_now', return_value=(None, 'Session expired')):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                post(serve.TOKEN)
            self.assertEqual(json.load(failed.exception)['error'], 'Session expired')


if __name__ == '__main__':
    unittest.main()
