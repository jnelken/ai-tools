import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

LIB = Path(__file__).parents[1] / 'lib'
sys.path.insert(0, str(LIB))
spec = importlib.util.spec_from_file_location('claims', LIB / 'claims.py')
claims = importlib.util.module_from_spec(spec)
spec.loader.exec_module(claims)


def git(*args, cwd=None):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


class ClaimTests(unittest.TestCase):
    """Two clones of one bare origin stand in for JMIV and OMEN."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.origin = root / 'origin.git'
        git('init', '--bare', '-q', str(self.origin))
        self.jmiv, self.omen = root / 'jmiv', root / 'omen'
        for clone in (self.jmiv, self.omen):
            git('clone', '-q', str(self.origin), str(clone))

    def as_host(self, name):
        return patch.dict(os.environ, {'ADVANCE_ROADMAP_HOST': name})

    def test_first_claim_wins_and_second_host_is_refused(self):
        with self.as_host('JMIV'):
            ok, record = claims.claim(self.jmiv, 'ROAD-1', branch='roadmap/a')
        self.assertTrue(ok)
        self.assertEqual(record['host'], 'JMIV')
        with self.as_host('OMEN'):
            ok, holder = claims.claim(self.omen, 'ROAD-2')
            self.assertFalse(ok)
            self.assertEqual(holder['host'], 'JMIV')
            self.assertEqual(claims.holder_elsewhere(self.omen)['item'], 'ROAD-1')

    def test_reclaim_by_owner_is_idempotent(self):
        with self.as_host('JMIV'):
            first = claims.claim(self.jmiv, 'ROAD-1')[1]['sha']
            ok, again = claims.claim(self.jmiv, 'ROAD-1')
        self.assertTrue(ok)
        self.assertEqual(again['sha'], first)

    def test_heartbeat_fast_forwards_and_only_owner_releases(self):
        with self.as_host('JMIV'):
            first = claims.claim(self.jmiv, 'ROAD-1')[1]['sha']
            self.assertTrue(claims.heartbeat(self.jmiv, 'ROAD-1'))
            self.assertNotEqual(claims.remote_sha(self.jmiv), first)
        with self.as_host('OMEN'):
            self.assertFalse(claims.heartbeat(self.omen))
            self.assertFalse(claims.release(self.omen))
        self.assertIsNotNone(claims.remote_sha(self.jmiv))
        with self.as_host('JMIV'):
            self.assertTrue(claims.release(self.jmiv, 'ROAD-1'))
        self.assertIsNone(claims.remote_sha(self.jmiv))
        with self.as_host('OMEN'):
            self.assertTrue(claims.claim(self.omen, 'ROAD-2')[0])

    def test_stale_claim_can_be_taken_over(self):
        old = claims.now_utc() - timedelta(hours=claims.STALE_HOURS + 1)
        with self.as_host('JMIV'):
            claims.claim(self.jmiv, 'ROAD-1', moment=old)
        with self.as_host('OMEN'):
            self.assertIsNone(claims.holder_elsewhere(self.omen))
            ok, record = claims.claim(self.omen, 'ROAD-1')
        self.assertTrue(ok)
        self.assertEqual(record['took_over_from']['host'], 'JMIV')
        with self.as_host('JMIV'):
            self.assertFalse(claims.release(self.jmiv, 'ROAD-1'))
            self.assertFalse(claims.heartbeat(self.jmiv, 'ROAD-1'))

    def test_fresh_claim_is_not_taken_over(self):
        recent = claims.now_utc() - timedelta(hours=claims.STALE_HOURS - 1)
        with self.as_host('JMIV'):
            claims.claim(self.jmiv, 'ROAD-1', moment=recent)
        with self.as_host('OMEN'):
            self.assertFalse(claims.claim(self.omen, 'ROAD-1')[0])

    def test_racing_claims_have_exactly_one_winner(self):
        results = {}

        def run(name, repo):
            proc = subprocess.run([sys.executable, str(LIB / 'claims.py'), 'claim', '--repo', str(repo),
                                   '--item', f'ROAD-{name}'], capture_output=True, text=True,
                                  env={**os.environ, 'ADVANCE_ROADMAP_HOST': name})
            results[name] = proc.returncode

        for _ in range(3):
            results.clear()
            threads = [threading.Thread(target=run, args=('JMIV', self.jmiv)),
                       threading.Thread(target=run, args=('OMEN', self.omen))]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(sorted(results.values()), [0, claims.HELD])
            winner = next(n for n, rc in results.items() if rc == 0)
            with self.as_host(winner):
                self.assertTrue(claims.release(self.jmiv if winner == 'JMIV' else self.omen))

    def test_newer_format_stops_instead_of_guessing(self):
        with self.as_host('JMIV'), patch.object(claims, 'FORMAT', 2):
            claims.claim(self.jmiv, 'ROAD-1')
        with self.as_host('OMEN'), self.assertRaises(claims.ClaimError):
            claims.claim(self.omen, 'ROAD-2')

    def test_switch_file_turns_claims_on_and_env_wins(self):
        root = Path(self.temp.name) / 'root'
        root.mkdir()
        with patch.dict(os.environ, {'ADVANCE_ROADMAP_ROOT': str(root)}):
            os.environ.pop('ADVANCE_ROADMAP_CLAIMS', None)
            self.assertFalse(claims.enabled())
            (root / 'claims.on').touch()
            self.assertTrue(claims.enabled())
            os.environ['ADVANCE_ROADMAP_CLAIMS'] = '0'
            self.assertFalse(claims.enabled())


if __name__ == '__main__':
    unittest.main()


class BatchClaimTests(unittest.TestCase):
    """The batch's pilot cap and its skip of repos another machine holds."""

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import daily_batch
        self.batch_mod = daily_batch
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_cap_counts_releases_per_day(self):
        import workqueue
        with workqueue.Store(self.root) as store, patch.object(self.batch_mod, 'CLAIMS_DAILY_CAP', 1):
            self.assertFalse(self.batch_mod.claims_cap_reached(store))
            store.set(self.batch_mod.claims_released_key(), 1)
            self.assertTrue(self.batch_mod.claims_cap_reached(store))
        with workqueue.Store(self.root) as store, patch.object(self.batch_mod, 'CLAIMS_DAILY_CAP', 0):
            self.assertFalse(self.batch_mod.claims_cap_reached(store))

    def test_repos_claimed_elsewhere_are_deferred(self):
        batch = self.batch_mod.Batch.__new__(self.batch_mod.Batch)
        batch.state = {'queue': [{'repo': 'held', 'status': 'queued'}, {'repo': 'free', 'status': 'queued'}]}
        holders = {'held': {'host': 'OMEN', 'item': 'ROAD-7'}, 'free': None}
        with patch.object(self.batch_mod.shared, 'code_dir', return_value=str(self.root)), \
                patch.object(self.batch_mod.claims, 'holder_elsewhere', side_effect=lambda p: holders[p.name]):
            batch.defer_claimed()
        held, free = batch.state['queue']
        self.assertEqual(held['status'], 'deferred')
        self.assertEqual(held['claimed_by'], 'OMEN')
        self.assertEqual(free['status'], 'queued')


class StreamCapTests(unittest.TestCase):
    """The quota scheduler streams work through Batch.run_stream; the pilot cap must hold there too."""

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import daily_batch
        self.mod = daily_batch
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'runs' / 's1').mkdir(parents=True)
        (self.root / 'runs' / 's2').mkdir(parents=True)
        for target, value in ((daily_batch, 'ROOT'), ):
            patcher = patch.object(target, value, self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(daily_batch.claims, 'enabled', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.batch = daily_batch.Batch.__new__(daily_batch.Batch)
        self.batch.budget = None

    def test_second_work_item_of_the_day_is_canceled(self):
        first = {'stamp': 's1', 'action': 'dispatch_worker', 'status': 'ready'}
        second = {'stamp': 's2', 'action': 'resume_worker', 'status': 'ready'}
        with patch.object(self.mod, 'CLAIMS_DAILY_CAP', 1):
            self.assertFalse(self.batch.claims_cap_blocks(first))
            self.batch.count_claims_release(first)
            self.assertTrue(self.batch.claims_cap_blocks(second))
        self.assertEqual(second['status'], 'canceling')
        self.assertTrue((self.root / 'runs' / 's2' / 'batch-cancel').exists())

    def test_bookkeeping_is_never_capped(self):
        with patch.object(self.mod, 'CLAIMS_DAILY_CAP', 1):
            self.batch.count_claims_release({'stamp': 's1', 'action': 'dispatch_worker'})
            self.assertFalse(self.batch.claims_cap_blocks({'stamp': 's2', 'action': 'bookkeeping'}))
