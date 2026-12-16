import unittest
from unittest import mock

import collect
import models
import tempfile, json, os, board


class Normalize(unittest.TestCase):
    def test_names(self):
        for raw, name in {
            "claude-opus-5-5": "opus", "claude-sonnet-5-5": "sonnet", "claude-haiku-5-5": "haiku", "claude-fable-5-2": "fable",
            "claude-opus-4-8": "opus", "claude-sonnet-5": "sonnet", "claude-fable-5-1": "fable",
            "claude-3-5-sonnet-20241022": "sonnet", "claude-opus-4-1-20250805": "opus", "claude-3-5-haiku-latest": "haiku",
            "claude-opus-4-5[1m]": "opus", "anthropic/claude-sonnet-4.5": "sonnet", "opus": "opus", "Sonnet-Latest": "sonnet",
            "us.anthropic.claude-opus-4-1-20250805-v1:0": "opus", "claude-sonnet-4@20250514": "sonnet",
            "gpt-6.2-sol": "sol", "gpt-6.1-terra": "terra", "gpt-6.3-astra": "astra", "gpt-6.1-sol": "sol", "gpt-6.2-astra": "astra",
            "gpt-5.1-codex-max": "codex", "gpt-5-codex": "codex", "openai/gpt-5.2": "gpt", "gpt-5": "gpt", "o3": "o3", "gpt-4o": "4o",
            "claude-3-5": "claude", "weird_model-9": "weird",
        }.items():
            self.assertEqual(models.normalize(raw), name, raw)

    def test_unknown_is_none(self):
        for raw in (None, "", "  ", "<synthetic>", "synthetic", 5, "5", "---", "latest", "x" * 40):
            self.assertIsNone(models.normalize(raw), raw)

    def test_family(self):
        self.assertEqual(models.family_of("claude", "gpt-6.2-sol"), "claude")  # the terminal's agent wins
        self.assertEqual(models.family_of("codex"), "codex")
        self.assertEqual(models.family_of("gemini", "gemini-2.5-pro"), "other")
        self.assertEqual(models.family_of(None, "claude-opus-5-5"), "claude")
        self.assertEqual(models.family_of(None, "gpt-6.3-astra"), "codex")
        self.assertEqual(models.family_of(None, "o3"), "codex")
        self.assertIsNone(models.family_of(None, "mystery"))
        self.assertIsNone(models.family_of(None, None))

    def test_tag_never_guesses(self):
        self.assertEqual(models.tag("claude", None), {"agent_family": "claude", "agent_model": None, "agent_model_raw": None})
        self.assertEqual(models.tag("codex", "gpt-6.3-astra"), {"agent_family": "codex", "agent_model": "astra", "agent_model_raw": "gpt-6.3-astra"})
        self.assertEqual(models.tag("claude", "<synthetic>")["agent_model"], None)


def line(**kw):
    return json.dumps(kw) + "\n"


class Sources(unittest.TestCase):
    def write(self, lines):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        f.write("".join(lines))
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_claude_takes_the_newest_main_thread_model(self):
        path = self.write([
            line(type="assistant", message={"model": "claude-opus-5-5", "content": []}),
            line(type="assistant", message={"model": "claude-sonnet-5-5", "content": []}),
            line(type="assistant", isSidechain=True, message={"model": "claude-haiku-5-5", "content": []}),
            line(type="assistant", message={"model": "<synthetic>", "content": []}),
        ])
        self.assertEqual(collect.transcript_facts(path)["model"], "claude-sonnet-5-5")

    def test_claude_without_a_model_is_none(self):
        path = self.write([line(type="user", message={"role": "user", "content": "hi"})])
        self.assertIsNone(collect.transcript_facts(path)["model"])

    def test_codex_reads_the_newest_turn_context_even_far_back(self):
        old = line(type="turn_context", payload={"turn_id": "1", "model": "gpt-6.2-sol", "collaboration_mode": {"settings": {"model": "other"}}})
        new = line(type="turn_context", payload={"turn_id": "2", "model": "gpt-6.3-astra"})
        filler = line(type="response_item", payload={"text": "x" * 1000})
        with mock.patch.object(collect, "CODEX_CHUNK", 4096):
            path = self.write([line(type="session_meta", payload={"model_provider": "openai"}), old, new] + [filler] * 50)
            self.assertEqual(collect.codex_model(path), "gpt-6.3-astra")
            path = self.write([line(type="session_meta", payload={}), old] + [filler] * 50)
            self.assertEqual(collect.codex_model(path), "gpt-6.2-sol")
            self.assertIsNone(collect.codex_model(self.write([filler] * 20)))
        self.assertIsNone(collect.codex_model("/no/such/rollout.jsonl"))


class Enrich(unittest.TestCase):
    HOST = mock.Mock(local=True)

    def card(self, agent, facts=None, rollout=None, local=True, bind=True):
        card = {"terminals": [{"id": "T1", "agent": agent, "state": "working"}], "path": None, "workspace_id": "W1", "git": None}
        binds = {"T1": {"path": "/x/t.jsonl", "session": "s"}} if bind else {}
        host = mock.Mock(local=local)
        with mock.patch.object(board.C, "transcript_facts", return_value=facts), mock.patch.object(board.C, "codex_model", return_value=rollout), \
                mock.patch.object(board.C, "screen_facts", return_value={"decisions": None, "tail": None, "sections": []}), \
                mock.patch.object(board.C, "preview_entries", return_value=[]):
            return board.enrich(card, host, binds)

    FACTS = {"decisions": None, "tail": None, "sections": [], "ask_user": None, "error": None, "plan": None, "at": 1}

    def test_claude_card_gets_family_and_model(self):
        c = self.card("claude", dict(self.FACTS, model="claude-opus-5-5"))
        self.assertEqual((c["agent_family"], c["agent_model"], c["agent_model_raw"]), ("claude", "opus", "claude-opus-5-5"))

    def test_codex_card_reads_the_rollout(self):
        c = self.card("codex", rollout="gpt-6.3-astra")
        self.assertEqual((c["agent_family"], c["agent_model"]), ("codex", "astra"))

    def test_unknown_model_keeps_the_family_and_no_tag(self):
        for c in (self.card("claude", dict(self.FACTS, model=None)), self.card("claude", bind=False), self.card("codex", local=False)):
            self.assertIsNone(c["agent_model"])
        self.assertEqual(self.card("codex", local=False)["agent_family"], "codex")

    def test_no_agent_no_fields(self):
        card = {"terminals": [], "path": None, "workspace_id": "W1", "git": None}
        self.assertNotIn("agent_family", board.enrich(card, self.HOST, {}))


if __name__ == "__main__":
    unittest.main()
