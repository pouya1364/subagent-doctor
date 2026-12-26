import json
import os
import re
import tempfile
import unittest
from unittest import mock

from helpers import AGENTS, ROOT, TRANSCRIPTS
import checkup
import lint_agents as lint
import problems
import trace_agents as trace
import why_not


def line(kind, content, ts="2026-12-01T10:00:00Z", mid=None, model="claude-opus-5-6", usage=None, **kw):
    m = {"role": kind, "content": content}
    if kind == "assistant":
        m.update(id=mid, model=model, usage=usage or {"input_tokens": 10, "output_tokens": 5})
    return dict({"type": kind, "timestamp": ts, "isSidechain": True, "message": m}, **kw)


def call(i, tool="Bash", **inp):
    return line("assistant", [{"type": "tool_use", "id": "t%s" % i, "name": tool, "input": inp}], mid="m%s" % i)


def fail(i, text, **kw):
    return line("user", [{"type": "tool_result", "tool_use_id": "t%s" % i, "is_error": True, "content": text}], **kw)


def report(text):
    return line("assistant", [{"type": "text", "text": text}], mid="end")


GOOD = report("Checked four files and found no problems in any of them.")
PROMPT = line("user", "Look at the four parser files, list every bug you find and return file and line for each.")


class Tmp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def write(self, rel, data):
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def sub(self, *lines):
        return trace.load_subagent(self.write("agent-x.jsonl", "\n".join(map(json.dumps, lines))))

    def rules(self, *lines, result="", status="ok"):
        return [x["rule"] for x in problems.find(result, status, self.sub(*lines) if lines else None)]


class ProblemsTest(Tmp):
    def test_clean_run_has_no_problems(self):
        self.assertEqual(self.rules(PROMPT, call(1), GOOD), [])

    def test_result_markers(self):
        for text, status, rule in [
                ("Agent 'x' would be spawned with zero tools", "error", "launch-refused"),
                ("Agent failed to start", "error", "launch-failed"),
                ("Agent terminated early due to an API error: usage limit", "error", "api-error")]:
            self.assertEqual(self.rules(result=text, status=status), [rule])
        self.assertEqual(self.rules(PROMPT, GOOD, result="Stopped at its 10-turn limit before finishing."), ["turn-limit"])

    def test_marker_quoted_inside_a_long_report_is_ignored(self):
        text = "a" * 2000 + " turn limit before finishing " + "b" * 2000
        self.assertEqual(self.rules(PROMPT, GOOD, result=text), [])

    def test_tool_problems(self):
        self.assertEqual(self.rules(PROMPT, call(1, "Grep"), fail(1, "Error: No such tool available: Grep. x"), GOOD),
                         ["missing-tool"])
        self.assertEqual(self.rules(PROMPT, call(1), fail(1, "nope", permissionDecision={"decision": "reject"}), GOOD),
                         ["denied"])
        same = [x for i in range(3) for x in (call(i, command="make"), fail(i, "exit 2"))]
        self.assertEqual(self.rules(PROMPT, *same, GOOD), ["repeated-failure"])
        varied = [x for i in range(3) for x in (call(i, command="make %d" % i), fail(i, "exit 2"))]
        self.assertEqual(self.rules(PROMPT, *varied, GOOD), [])

    def test_tool_the_session_lacks_is_not_blamed_on_the_agent_file(self):
        text = "Error: No such tool available: Grep. Grep is not available in this session"
        self.assertEqual(self.rules(PROMPT, call(1, "Grep"), fail(1, text), GOOD), ["tool-not-in-session"])

    def test_reports(self):
        self.assertEqual(self.rules(PROMPT, call(1)), ["empty-report"])
        self.assertEqual(self.rules(PROMPT, call(1), status="unknown"), [])  # may still be running
        self.assertEqual(self.rules(PROMPT, call(1, "SubagentHandback", message="Found two bugs in parser.py")), [])
        self.assertEqual(self.rules(line("user", "fix it"), report("Which file? Could you please provide the path?")),
                         ["asked-back", "thin-handoff"])

    def test_api_error_line_counts_only_if_last(self):
        err = line("assistant", [{"type": "text", "text": "API Error: 529"}], isApiErrorMessage=True)
        self.assertEqual(self.rules(PROMPT, call(1), err, status="error"), ["api-error"])
        self.assertEqual(self.rules(PROMPT, err, GOOD), [])

    def test_messages_are_redacted(self):
        out = problems.find("failed: password=hunter2xyz", "error")
        self.assertNotIn("hunter2xyz", json.dumps(out))

    def test_every_rule_documented(self):
        with open(os.path.join(ROOT, "plugin", "skills", "subagent-doctor", "references", "run-problems.md")) as fh:
            self.assertEqual(set(re.findall(r"^\| `([\w-]+)`", fh.read(), re.M)), set(problems.FIX))


class CostTest(Tmp):
    def test_idle_gaps_do_not_count_as_run_time(self):
        s = self.sub(PROMPT, line("assistant", [], "2026-12-01T10:01:00Z", "a"), line("assistant", [], "2026-12-02T10:01:00Z", "b"),
                     line("assistant", [], "2026-12-02T10:01:30Z", "c"))
        self.assertEqual(s["duration_s"], 90)

    def test_current_models_and_long_prompts(self):
        prices, m = trace.load_prices(), {"input": 1000000}
        self.assertEqual(trace.cost({"claude-opus-5-6": m}, prices), 4.0)
        self.assertEqual(trace.cost({"claude-opus-5-20260101": m}, prices), 5.0)
        s = self.sub(*[line("assistant", [], mid=str(n), model="claude-haiku-5-5", usage={"input_tokens": n})
                       for n in (100000, 200000)])
        self.assertEqual(trace.cost(s["by_model"], prices), round(0.01 + 0.10, 4))


class BlockedTest(Tmp):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(lint, "home", return_value=os.path.join(self.tmp, "home"))
        p.start()
        self.addCleanup(p.stop)
        os.makedirs(os.path.join(self.tmp, "proj", ".git"))
        self.cwd = os.path.join(self.tmp, "proj")

    def deny(self, *rules, where="proj/.claude/settings.json"):
        return self.write(where, {"permissions": {"deny": list(rules)}})

    def test_deny_rules(self):
        path = self.deny("Bash(rm *)", "Agent(test-runner)")
        self.assertEqual(lint.denied_by("test-runner", self.cwd), ("Agent(test-runner)", path))
        self.assertIsNone(lint.denied_by("code-reviewer", self.cwd))
        self.deny("Agent", where="home/.claude/settings.json")
        self.assertEqual(lint.denied_by("code-reviewer", self.cwd)[0], "Agent")

    def test_broken_settings_are_skipped(self):
        for bad in ("{", "[]", '{"permissions": []}', '{"permissions": {"deny": "Agent"}}'):
            self.write("proj/.claude/settings.json", bad)
            self.assertIsNone(lint.denied_by("x", self.cwd))

    def test_why_not_and_checkup_report_it(self):
        self.deny("Agent(test-runner)")
        good = [("project", os.path.join(AGENTS, "good"))]
        with mock.patch("os.getcwd", return_value=self.cwd):
            self.assertEqual(why_not.diagnose("test-runner", root=TRANSCRIPTS, dirs=good)["verdict"], "blocked")
            items = checkup.checkup(TRANSCRIPTS, dirs=good)["items"]
        self.assertEqual((items[0]["group"], items[0]["agent"]), ("broken", "test-runner"))
        self.assertEqual([i["group"] for i in items], sorted((i["group"] for i in items), key=checkup.ORDER.index))
        self.assertTrue(any(i["agent"] == "code-reviewer" and i["what"].startswith("launch-failed") for i in items))

    def test_unused_needs_enough_sessions_in_the_agents_project(self):
        self.write("proj/.claude/agents/idle.md", "---\nname: idle\ndescription: Use when testing idle agents in a project\n---\nOnly read. Return a list.")
        dirs = [("project", os.path.join(self.cwd, ".claude", "agents"))]

        def unused(n, cwd):
            for i in range(n):
                self.write("logs/p/%s%d.jsonl" % (os.path.basename(cwd), i), {"type": "user", "cwd": cwd})
            items = checkup.checkup(os.path.join(self.tmp, "logs"), dirs=dirs)["items"]
            return [i["what"] for i in items if i["what"].startswith("unused")]
        self.assertEqual(unused(9, self.cwd), [])
        self.assertEqual(unused(12, self.cwd + "-other"), [])
        self.assertEqual(unused(10, self.cwd), ["unused: no runs in 10 sessions"])

    def test_sessions_from_before_the_agent_existed_do_not_count(self):
        self.one()
        for i in range(12):
            os.utime(self.write("logs/p/s%d.jsonl" % i, {"type": "user", "cwd": self.cwd}), (1000, 1000))
        items = checkup.checkup(os.path.join(self.tmp, "logs"), dirs=lint.default_dirs(self.cwd))["items"]
        self.assertEqual(items, [])

    def test_a_skipped_copy_overrides_nothing(self):
        text = "---\nname: twin\n%s---\nOnly review. Return a list."
        near = self.write("proj/.claude/agents/twin.md", text % "")  # no description
        far = self.write("home/.claude/agents/twin.md", text % "description: Use after code changes to review the diff for bugs\n")
        items = checkup.checkup(self.tmp, dirs=lint.default_dirs(self.cwd))["items"]
        self.assertEqual([(i["group"], i["what"].split(":")[0]) for i in items], [("broken", "missing-description")])
        r = why_not.diagnose("twin", root=self.tmp, dirs=lint.default_dirs(self.cwd))
        self.assertEqual((r["verdict"], r["file"]), ("never-chosen", far))
        self.assertIn(near, r["note"])

    def test_why_not_finds_a_file_that_is_never_read(self):
        self.write("proj/.claude/agent/solo.md", "---\nname: solo\ndescription: Use when needed\n---\nx")
        with mock.patch("os.getcwd", return_value=self.cwd):
            r = why_not.diagnose("solo", root=self.tmp)
        self.assertEqual(r["verdict"], "not-loading")
        self.assertIn("wrong-folder", r["fix"][0])

    def test_readme_is_not_an_agent(self):
        self.write("proj/.claude/agents/README.md", "# Our agents")
        self.assertEqual(self.one(), set())

    def test_no_agents_is_not_a_clean_result(self):
        self.assertIn("No agent files found", checkup.render({"agents": 0, "runs": 0, "sessions": 0, "items": []}))

    def test_overridden_copy_is_reported_only_if_it_differs(self):
        text = "---\nname: twin\ndescription: Use after code changes to review the diff for bugs\n---\nOnly review. Return a list."
        self.write("proj/.claude/agents/twin.md", text)
        dirs = lint.default_dirs(self.cwd)
        for extra, want in (("", []), ("\nNew rule.", ["shadowed-differs"])):
            self.write("home/.claude/agents/twin.md", text + extra)
            items = checkup.checkup(self.tmp, dirs=dirs)["items"]
            self.assertEqual([i["what"].split(":")[0] for i in items], want)

    def test_failures_older_than_the_agent_file_are_marked(self):
        path = self.write("home/.claude/agents/code-reviewer.md", "---\nname: code-reviewer\n"
                          "description: Use after code changes to review the diff for bugs\n---\nOnly review. Return a list.")
        dirs = lint.default_dirs(self.cwd)
        for day, group in (("2026-11-01", "failing"), ("2026-12-20", "improve")):  # the fixture run is from 2026-12-01
            t = trace.parse_ts(day).timestamp()
            os.utime(path, (t, t))
            items = checkup.checkup(TRANSCRIPTS, dirs=dirs)["items"]
            got = {i["group"] for i in items if i["agent"] == "code-reviewer" and "launch-failed" in i["what"]}
            self.assertEqual(got, {group})

    def one(self, extra="", body="Only review. Return a list.", name="solo", where="proj/.claude/agents/solo.md"):
        self.write(where, "---\nname: %s\ndescription: Use after code changes to review the diff for bugs\n%s---\n%s" % (name, extra, body))
        with mock.patch("os.getcwd", return_value=self.cwd):
            _, results = lint.lint([d for d in lint.default_dirs() if os.path.isdir(d[1])], self.cwd)
        return {f["rule"] for r in results for f in r["findings"]}

    def test_files_that_are_never_read(self):
        self.assertEqual(self.one(where="proj/.claude/agent/solo.md"), {"wrong-folder"})
        os.remove(os.path.join(self.tmp, "proj/.claude/agent/solo.md"))
        self.assertEqual(self.one(where="proj/.claude/agents/solo.txt"), {"wrong-extension"})
        self.write("proj/.claude/agents/solo.txt", "just notes")
        self.write("proj/.claude/agent/readme.md", "# Notes, not an agent")
        self.assertEqual(self.one(), set())

    def test_settings_that_quietly_do_nothing(self):
        load = "Load the `patterns` skill first. Return a list."
        for extra, body, want in [
                ("tools: Read\ndisallowedTools: Read\n", "", {"tools-cancelled"}),
                ("tools: Read\ndisallowedTools: Read\nmemory: user\n", "", set()),
                ("disallowedTools: Bash(git push *)\n", "", {"disallowed-specifier"}),
                ("disallowedTools: Bash, Agent(helper)\n", "", set()),
                ("tools: []\n", "", {"empty-tools"}), ("tools:\n", "", {"empty-tools"}),
                ("model: sonnet # fast\n", "", set()), ("model: us.anthropic.claude-opus-5-6-v1:0\n", "", set()), ("model: gpt\n", "", {"bad-model"}),
                ("maxTurns: many\n", "", {"bad-value"}), ("maxTurns: 0\n", "", {"bad-value"}), ("maxTurns: 20\n", "", set()),
                ("skills: patterns\n", "", {"missing-skill"}),
                ("tools: Read\n", load, {"skill-without-tool"}),
                ("tools: Read, Skill\n", load, set()), ("", load, set()),
                ("tools: Read\n", "Never " + load.lower(), set())]:
            self.assertEqual(self.one(extra, "Only review. Return a list. " + body), want, (extra, body))
        self.write("home/.claude/skills/patterns/SKILL.md", "x")
        self.assertEqual(self.one("tools: Read\nskills: patterns\n", "Only review. " + load), set())

    def test_name_of_a_builtin_agent(self):
        self.assertIn("overrides-builtin", self.one(name="Explore"))

    def test_runs_of_a_same_named_agent_elsewhere_do_not_count(self):
        self.one()
        launch = {"type": "tool_use", "id": "t1", "name": "Agent", "input": {"subagent_type": "solo", "prompt": "p"}}
        failed = {"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": "boom"}
        for cwd, want in ((self.cwd + "-other", 0), (self.cwd, 1), (os.path.join(self.cwd, "src"), 1)):
            rows = [dict(line(k, [b], "2099-01-01T00:00:00Z"), isSidechain=False, cwd=cwd) for k, b in (("assistant", launch), ("user", failed))]
            self.write("logs/p/s.jsonl", "\n".join(map(json.dumps, rows)))
            items = checkup.checkup(os.path.join(self.tmp, "logs"), dirs=lint.default_dirs(self.cwd))["items"]
            self.assertEqual(sum("launch-failed" in i["what"] for i in items), want, cwd)
        os.remove(os.path.join(self.cwd, ".claude/agents/solo.md"))
        with mock.patch("os.getcwd", return_value=self.cwd):  # not defined here at all
            self.assertEqual(checkup.checkup(os.path.join(self.tmp, "logs"))["items"], [])

    def test_disabled_plugins_are_ignored(self):
        for name in ("on", "off"):
            self.write("home/.claude/plugins/cache/shop/%s/1.0/agents/a.md" % name, "x")
        self.write("home/.claude/settings.json", {"enabledPlugins": {"on@shop": True, "off@shop": False}})
        self.assertEqual([s for s, _ in lint.plugin_dirs(self.cwd)], ["plugin:on"])


class LintGroupsTest(Tmp):
    def agent(self, name, desc, extra=""):
        self.write("agents/%s.md" % name, "---\nname: %s\ndescription: %s\n%s---\nYou only read. Return a list.\n" % (name, desc, extra))

    def lint(self):
        return lint.lint([("project", os.path.join(self.tmp, "agents"))])

    def test_similar_agents_get_one_finding(self):
        for n in ("go", "rust", "java", "swift"):
            self.agent(n + "-fixer", "Use when the %s compiler build breaks with linker or dependency errors" % n)
        found = [f for r in self.lint()[1] for f in r["findings"] if f["rule"] == "similar-description"]
        self.assertEqual(len(found), 1)
        self.assertIn("'go-fixer', 'java-fixer', 'rust-fixer'", found[0]["msg"])

    def test_spawn_rule_needs_an_instruction(self):
        for body, hit in [("Retry with the Agent tool's model override.", False), ("The Agent tool starts you.", False),
                          ("Use the Agent tool for each file.", True), ("Launch a reviewer agent.", True)]:
            self.assertEqual(bool(lint.SPAWNS.search(body)), hit, body)

    def test_output_instructions_are_recognized(self):
        for body, hit in [("## Output\nA table.", True), ("# Final report\nx", True), ("Only read. Report findings as a list.", True),
                          ("- Report exactly which files you edited.", True), ("Only read the sales report and the output folder.", False),
                          ("If it is a blocker: report it.", False), ("Only read.", False)]:
            self.assertEqual(bool(lint.STOP.search(body)), hit, body)

    def test_foreground_only_tool(self):
        self.agent("cron", "Use when a scheduled job must be created or listed", "tools: Read, CronCreate\n")
        self.assertIn("tool-foreground-only", [f["rule"] for f in self.lint()[1][0]["findings"]])

    def test_description_budget(self):
        self.agent("small", "Use when testing")
        self.assertIsNone(lint.budget_note(self.lint()[0]))
        self.agent("big", "Use when " + "x" * 61000)
        self.assertIn("description-budget", lint.budget_note(self.lint()[0]))


class SavingsTest(Tmp):
    def run_(self, tools, model="claude-opus-5-6"):
        by = {model: {"input": 1000000}}
        return {"type": "r", "tools": tools, "model": model, "by_model": by, "cost_usd": trace.cost(by, trace.load_prices())}

    def test_cheaper_model_only_for_repeated_read_only_work(self):
        prices = trace.load_prices()
        self.assertEqual(checkup.cheaper_model([self.run_({"Read": 1})] * 3, prices), [("r", "sonnet", 6.0)])
        self.assertEqual(checkup.cheaper_model([self.run_({"Read": 1})] * 2, prices), [])
        self.assertEqual(checkup.cheaper_model([self.run_({"Read": 1, "Edit": 1})] * 3, prices), [])
        self.assertEqual(checkup.cheaper_model([self.run_({"Read": 1}, "claude-haiku-5-5")] * 3, prices), [])

    def test_preloaded_skill_size(self):
        self.write(".claude/skills/big/SKILL.md", "x" * 9000)
        a = {"fm": {"skills": "big, missing"}, "dir": os.path.join(self.tmp, ".claude", "agents")}
        self.assertEqual(checkup.preload_tokens(a), 2250)


if __name__ == "__main__":
    unittest.main()
