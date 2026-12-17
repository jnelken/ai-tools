import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from slack_fixture import fake_slack

HERE = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class RunNotificationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {key: value for key, value in os.environ.items() if key in ('PATH', 'TMPDIR', 'SYSTEMROOT')}
        self.env.update(fake_slack(self.root), HOME=tmp.name, SLACK_BOT_TOKEN='xoxb-wrong-workspace',
                        SLACK_BOT_USER_ID='UWRONG', SLACK_CCUSAGE_WEBHOOK_URL='data:text/plain,unused',
                        ADVANCE_ROADMAP_SLACK_WEBHOOK='data:text/plain,unused')
        self.script = self.root / 'slackagent/scripts/post-roadmap-summary.mjs'
        self.posts = self.root / 'slack-posts.jsonl'
        self.runs = self.root / 'runs.jsonl'
        self.runs.write_text('{"stamp":"one","outcome":"yielded"}\n')
        self.batch = self.root / 'batch.json'
        self.batch.write_text('{"queue":[],"phase":"failed"}\n')

    def invoke(self, kind, stamp='one', dry_run=False, **env):
        args = {'run': ['--runs', self.runs, '--stamp', stamp],
                'batch': ['--runs', self.runs, '--batch', self.batch],
                'failure': []}[kind]
        file = 'post_failure_alert.mjs' if kind == 'failure' else f'post_{kind}_summary.mjs'
        return subprocess.run(['node', str(HERE / 'lib' / file), '--script', str(self.script),
                               *map(str, args), *(['--dry-run'] if dry_run else [])],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=10)

    def deliveries(self):
        return [json.loads(line) for line in self.posts.read_text().splitlines()]

    def test_each_outcome_uses_the_recorded_stamp_and_slackagent(self):
        with self.runs.open('a') as stream:
            for stamp, outcome in [('two', 'skipped-quota'), ('three', 'yielded'), ('four', 'yielded')]:
                print(json.dumps({'stamp': stamp, 'outcome': outcome}), file=stream)
            print(json.dumps({'stamp': 'five', 'outcome': 'yielded',
                              'incremental': {'lifecycle': {'reason': 'quota-ceiling'}}}), file=stream)
        for stamp, result in [('three', {'needs_input': True}), ('four', {'needs_input': False})]:
            directory = self.root / 'runs' / stamp
            directory.mkdir(parents=True)
            (directory / 'worker-result.json').write_text(json.dumps(result))

        for stamp in ('one', 'two', 'three', 'four', 'five'):
            result = self.invoke('run', stamp, TEST_SLACK_PAGINATE='1')
            self.assertEqual(result.returncode, 0, result.stderr)
        posts = self.deliveries()
        self.assertEqual([(p['record']['stamp'], p['text']) for p in posts],
                         [('one', 'yielded'), ('two', 'skipped-quota'), ('three', 'needs-input'),
                          ('four', 'yielded'), ('five', 'quota-paused')])
        self.assertTrue(all(p['channel'] == 'CFIXTURE' and p['record']['item'] == 'Run needs attention' for p in posts))

    def test_all_entrypoints_refuse_unverified_slack(self):
        cases = {
            'exact work identity': {'TEST_SLACK_AUTH': {'team_id': 'T05C2KYHTDL', 'url': 'https://concentro.slack.com/'}},
            'wrong workspace ID': {'TEST_SLACK_AUTH': {'team_id': 'T05C2KYHTDL'}},
            'wrong workspace URL': {'TEST_SLACK_AUTH': {'url': 'https://forest-fam.slack.com.example.org/'}},
            'wrong bot user': {'TEST_SLACK_AUTH': {'user_id': 'UOTHER'}},
            'not a bot': {'TEST_SLACK_AUTH': {'bot_id': None}},
            'Sparky': {'TEST_SLACK_AUTH': {'user': 'Sparky'}},
            'auth unavailable': {'TEST_SLACK_AUTH': {'ok': False}},
            'foreign channel': {'TEST_SLACK_CHANNEL': {'context_team_id': 'T05C2KYHTDL'}},
            'Slack Connect': {'TEST_SLACK_CHANNEL': {'is_ext_shared': True, 'is_shared': True}},
            'pending Slack Connect': {'TEST_SLACK_CHANNEL': {'is_pending_ext_shared': True}},
            'unknown shared status': {'TEST_SLACK_CHANNEL': {'is_shared': None}},
            'wrong channel ID': {'TEST_SLACK_CHANNEL': {'id': 'COTHER'}},
        }
        for kind in ('run', 'batch', 'failure'):
            for name, overrides in cases.items():
                with self.subTest(kind=kind, name=name):
                    result = self.invoke(kind, **{key: json.dumps(value) for key, value in overrides.items()})
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertFalse(self.posts.exists())

    def test_explicit_channel_batch_and_failure_alert(self):
        for kind in ('batch', 'failure'):
            result = self.invoke(kind, ADVANCE_ROADMAP_SLACK_CHANNEL='CFIXTURE')
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(p['method'], p['channel']) for p in self.deliveries()],
                         [('post', 'CFIXTURE'), ('post', 'CFIXTURE')])
        self.assertEqual(self.deliveries()[0]['phase'], 'failed')
        self.assertIn('dashboard', self.deliveries()[1]['text'])

    def test_join_retry_and_decision_update_keep_the_verified_channel(self):
        (self.script.parents[1] / 'src/roadmap-decisions.js').write_text("""
export const loadRoadmapDecision = async () => ({question: 'What next?'});
export class RoadmapDecisions {
  constructor({ownerUserId}) {
    if (ownerUserId !== 'UFIXTURE') throw new Error('Unexpected owner');
  }
  async register() { return true; }
}
""")
        result = self.invoke('run', TEST_SLACK_REQUIRE_JOIN='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([(p['method'], p['channel']) for p in self.deliveries()],
                         [('join', 'CFIXTURE'), ('post', 'CFIXTURE'), ('update', 'CFIXTURE')])

    def test_write_cannot_change_the_verified_recipient_or_sender(self):
        for args in ({'channel': 'COTHER'}, {'token': 'xoxb-other'}, {'username': 'Sparky'}):
            with self.subTest(args=args):
                result = self.invoke('run', TEST_SLACK_ARGS=json.dumps(args))
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('refused a channel or sender override', result.stderr)
                self.assertFalse(self.posts.exists())

    def test_missing_dedicated_credentials_fail_closed_but_allow_dry_run(self):
        (self.script.parents[1] / '.env').unlink()
        for kind in ('run', 'batch'):
            live = self.invoke(kind)
            self.assertNotEqual(live.returncode, 0, live.stdout)
            self.assertIn('credentials are unavailable', live.stderr)
            preview = self.invoke(kind, dry_run=True)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertTrue(preview.stdout.strip())
        self.assertFalse(self.posts.exists())


if __name__ == '__main__':
    unittest.main()
