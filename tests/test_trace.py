import contextlib
import io
import os
import unittest
from unittest import mock

from helpers import AGENTS, TRANSCRIPTS
import lint_agents
import trace_agents as trace


class TraceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs, cls.sessions = trace.collect(TRANSCRIPTS)
        cls.summary = trace.summarize(cls.runs)

    def test_runs_found_including_nested(self):
        types = sorted(r["type"] for r in self.runs)
        self.assertEqual(types, ["code-reviewer", "code-reviewer", "general-purpose", "test-runner"])

    def test_async_run_tokens_deduped_by_message_id(self):
        r = next(r for r in self.runs if r["description"] == "Review auth diff")
        self.assertEqual(r["tokens"], {"input": 15, "output": 150, "cache_write_5m": 0, "cache_write_1h": 1000,
                                       "cache_read": 11000})
        self.assertEqual(r["total_tokens"], 12165)
        self.assertEqual(r["tools"], {"Read": 2, "Grep": 1})
        self.assertEqual(r["duration_s"], 120.0)
        self.assertEqual(r["status"], "ok")
        self.assertAlmostEqual(r["cost_usd"], 0.0066, places=4)

    def test_sync_run_from_tool_result_summary(self):
        r = next(r for r in self.runs if r["type"] == "general-purpose")
        self.assertEqual(r["total_tokens"], 1000)
        self.assertEqual(r["duration_s"], 5.0)
        self.assertEqual(r["model"], "claude-haiku-5-5")
        self.assertEqual(r["status"], "ok")

    def test_error_status_and_summary(self):
        a = self.summary["code-reviewer"]
        self.assertEqual((a["runs"], a["ok"], a["error"]), (2, 1, 1))
        self.assertEqual(a["top"][0]["description"], "Review auth diff")

    def test_loaded_agents_list(self):
        self.assertEqual(self.sessions[0]["loaded"], {"code-reviewer", "general-purpose"})

    def test_prompts_skip_meta_notifications_and_wrappers(self):
        texts = [p["text"] for p in self.sessions[0]["prompts"]]
        self.assertEqual(len(texts), 3)
        self.assertNotIn("ignore me", " ".join(texts))

    def test_miss_detected_and_redacted(self):
        good = os.path.join(AGENTS, "good")
        with mock.patch.object(lint_agents, "default_dirs", return_value=[("project", good)]):
            missed = trace.misses(self.sessions)
        self.assertEqual(list(missed), ["test-runner"])
        self.assertIn("[REDACTED]", missed["test-runner"][0]["prompt"])
        self.assertNotIn("hunter2", missed["test-runner"][0]["prompt"])

    def test_since_filters_everything_old(self):
        runs, _ = trace.collect(TRANSCRIPTS, since=trace.parse_ts("2099-01-01T00:00:00Z"))
        self.assertEqual(runs, [])

    def test_cli_runs_and_renders(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = trace.main(["--root", TRANSCRIPTS, "--since", "all"])
        self.assertEqual(code, 0)
        self.assertIn("| code-reviewer | 2 | 1 | 1 |", out.getvalue())
        self.assertIn("estimate", out.getvalue())


if __name__ == "__main__":
    unittest.main()
