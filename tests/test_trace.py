import argparse
import json
import tempfile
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


class RobustTest(unittest.TestCase):
    def test_loaded_agents_follow_the_changes(self):
        def delta(add, gone=(), first=False):
            return {"type": "attachment", "attachment": {"type": "agent_listing_delta", "addedTypes": list(add), "removedTypes": list(gone), "isInitial": first}}
        quote = {"type": "user", "message": {"content": trace.AGENT_LIST + "\n\nfrom a file"}}
        lines = [delta(["a", "shop:x:b"], first=True), delta(["c"]), quote, delta([], ["a"])]
        self.assertEqual(trace.loaded_agents(lines), {"shop:x:b", "c"})
        self.assertIsNone(trace.loaded_agents([quote]))
        self.assertTrue(trace.is_listed("shop:b", {"shop:x:b"}))
        self.assertFalse(trace.is_listed("b", {"shop:x:b"}))

    def test_a_changed_format_does_not_crash_the_report(self):
        rows = [{"type": "user", "cwd": "/p", "timestamp": "2026-12-01T10:00:00Z", "origin": {"kind": "human"}, "message": {"content": "do it"}},
                {"type": "assistant", "timestamp": "2026-12-01T10:00:01Z", "message": {
                    "id": "m", "model": "claude-opus-5-6", "usage": {"input_tokens": 3, "cache_creation": {"ephemeral_1h_input_tokens": 1}},
                    "content": [{"type": "tool_use", "id": "t1", "name": "Agent", "input": {"subagent_type": "a", "prompt": "p", "description": "d"}}]}},
                {"type": "user", "timestamp": "2026-12-01T10:00:02Z",
                 "toolUseResult": {"status": "completed", "agentId": "x", "usage": {"input_tokens": 1}, "toolsUsed": ["Read"], "totalDurationMs": 5},
                 "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": [{"type": "text", "text": "z"}]}]}}]

        def spots(o):
            for k in (list(o) if isinstance(o, dict) else range(len(o)) if isinstance(o, list) else []):
                yield o, k
                yield from spots(o[k])
        files = {"s.jsonl": rows, "s/subagents/agent-x.jsonl": rows, "s/subagents/agent-x.meta.json": [{"toolUseId": "t1", "agentType": "a"}]}
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "p", "s", "subagents"))

            def write(name, data):
                with open(os.path.join(tmp, "p", name), "w") as fh:
                    fh.write("\n".join(map(json.dumps, data)))
            for name, good in files.items():
                write(name, good)
            for name, good in files.items():
                for junk in (None, 1, "x", [1], {"a": 1}):
                    for n in range(len(list(spots(good)))):
                        bad = json.loads(json.dumps(good))
                        spot, k = list(spots(bad))[n]
                        spot[k] = junk
                        write(name, bad)
                        runs, _ = trace.collect(tmp)
                        trace.render(trace.summarize(runs), {}, 1)
                write(name, good)

    def test_a_mistyped_range_is_refused(self):
        self.assertIsNone(trace.since_arg("all"))
        self.assertTrue(trace.since_arg("30d") and trace.since_arg("2026-11-01"))
        with self.assertRaises(argparse.ArgumentTypeError):
            trace.since_arg("2w")


if __name__ == "__main__":
    unittest.main()
