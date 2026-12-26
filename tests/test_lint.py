import os
import contextlib
import io
import re
import shutil
import tempfile
import unittest

from helpers import AGENTS, ROOT  # noqa: F401  (sets sys.path)
import fmparse
import lint_agents as lint


def run(*dirs):
    _, results = lint.lint([("custom", os.path.join(AGENTS, d)) for d in dirs])
    return {os.path.basename(r["path"]): r for r in results}


def rules(result, sev=None):
    return {f["rule"] for f in result["findings"] if sev is None or f["sev"] == sev}


class LintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bad = run("bad")
        cls.good = run("good")

    def test_clean_agents_have_no_errors_or_warnings(self):
        for name, r in self.good.items():
            self.assertFalse(rules(r, "error") | rules(r, "warn"), (name, r["findings"]))

    def test_yaml_list_tools_and_mcp_tools_accepted(self):
        self.assertNotIn("unknown-tool", rules(self.good["test-runner.md"]))

    def test_every_planted_failure_is_caught(self):
        expect = {
            "blank-above.md": ("error", "blank-above"),
            "no-close.md": ("error", "unclosed"),
            "no-desc.md": ("error", "missing-description"),
            "no-name.md": ("error", "missing-name"),
            "colon-name.md": ("error", "bad-name"),
            "unclosed-quote.md": ("error", "yaml-unclosed-quote"),
            "tab.md": ("warn", "yaml-tab"),
            "dupkey.md": ("warn", "yaml-duplicate-key"),
            "bom.md": ("warn", "bom"),
            "no-tools.md": ("error", "no-valid-tools"),
            "folded.md": ("warn", "description-multiline"),
            "colon-desc.md": ("warn", "yaml-colon"),
            "no-trigger.md": ("warn", "description-no-trigger"),
            "empty-body.md": ("warn", "empty-body"),
            "long-body.md": ("warn", "body-too-long"),
            "spawner.md": ("warn", "spawn-without-agent"),
        }
        for f, (sev, rule) in expect.items():
            self.assertIn(rule, rules(self.bad[f], sev), (f, self.bad[f]["findings"]))

    def test_bad_values(self):
        r = rules(self.bad["bad-values.md"], "warn")
        self.assertTrue({"unknown-tool", "legacy-tool", "bad-model", "bad-color", "unknown-field", "bad-value"} <= r, r)
        msgs = " ".join(f["msg"] for f in self.bad["bad-values.md"]["findings"])
        self.assertIn("did you mean 'description'", msgs)

    def test_errors_match_what_really_loads(self):
        """Each file was put in a project, and the agents listed by a 2.1.348 session were compared."""
        name, desc = "name: x\n", "description: Use when the user asks for this to be done\n"
        loads = ["tools:\n- Read\n- Grep\n", "tools: [\n  Read,\n  Grep\n]\n", "tools: [Read, Grep\n", "tools:\n\t- Read\n",
                 "tools: Agent(worker, researcher), Read\n", "color: [red]\n", "effort:\n  a: b\n", "tools: []\n", "tools:\n",
                 "model: haiku\nmodel: sonnet\n", "model: sonnet[1m]\n", "\t\n", "maxTurns: many\n", "experimental: {a: b\n"]
        skipped = ["just words\n", "tools\n", "model:haiku\n", "color: 'red\n", 'color: "red" x\n', "\n  foo: 1\n"]
        cases = [(name + desc + x, True) for x in loads] + [(name + desc + x, False) for x in skipped]
        cases += [("name: %s\n%s" % (v, desc), ok) for v, ok in [
            ("123", False), ("1.5", False), ("1e3", False), ("0x1F", False), ("007", False), ("true", False), ("False", False),
            ("null", False), ("~", False), ('"123"', True), ("yes", True), ("on", True), ("1.2.3", True), ("2026-01-01", True), ("x # note", True)]]
        cases += [(name + "description: %s\n" % v, ok) for v, ok in [
            ("123", False), ("true", False), ("[a, b]", False), ("\n  a: b", False), ("|\n\tUse when this is done", False),
            ("Use when this\n\tis done", True), ("Use when: this is done", True), ("Use when: this\n  is done", False), ("Use when done.\n  Example: foo", False),
            ("Use when this\n  # note: here", True), ("Use when this\n  needs http://x.y now", True), ("[Use when this is done", True)]]
        cases += [('"name": x\n' + desc, True), ("  name: x\n  description: Use when this is needed\n", True), ("  name: x\n" + desc, False)]
        for text, ok in cases:
            a = {"path": "/p/x.md", "scope": "project", "dir": "/p", "parsed": fmparse.parse("---\n" + text + "---\nx")}
            a["fm"] = a["parsed"]["fm"]
            found = lint.check(a)
            self.assertEqual(not lint.is_skipped(found), ok, (text, found))
        self.assertTrue(lint.is_skipped(fmparse.parse("\n---\n" + name + desc + "---\nx")["issues"]))
        self.assertFalse(lint.is_skipped(fmparse.parse("\ufeff---\n" + name + desc + "---\nx")["issues"]))

    def test_commas_inside_brackets_do_not_split(self):
        self.assertEqual(fmparse.as_list("Agent(a, b), Read"), ["Agent(a, b)", "Read"])
        self.assertEqual(fmparse.parse("---\nt: [\"Bash(a, b)\", 'Read']\n---")["fm"]["t"], ["Bash(a, b)", "Read"])

    def test_colon_in_description_still_parses_whole_value(self):
        with open(os.path.join(AGENTS, "bad", "colon-desc.md")) as fh:
            p = fmparse.parse(fh.read())
        self.assertEqual(p["fm"]["description"], "Use when x: an unquoted colon inside the description value.")

    def test_folded_description_joined(self):
        with open(os.path.join(AGENTS, "bad", "folded.md")) as fh:
            p = fmparse.parse(fh.read())
        self.assertEqual(p["fm"]["description"], "Use when testing a folded description that spans two lines.")

    def test_duplicate_names_same_folder_is_error(self):
        r = run("dup")
        self.assertIn("duplicate-name", rules(r["b.md"], "error"))
        self.assertIn("similar-description", rules(r["c.md"], "warn"))

    def test_project_shadows_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(AGENTS, "good", "code-reviewer.md"), tmp)
            _, results = lint.lint([("project", os.path.join(AGENTS, "good")), ("user", tmp)])
        user = next(r for r in results if r["scope"] == "user")
        self.assertIn("shadowed", rules(user, "info"))
        self.assertNotIn("duplicate-name", rules(user))

    def test_parser_never_crashes_on_garbage(self):
        for text in ["", "---", "---\n---", "---\n: :\n- x\n  y\n---", "\x00\xff---", "---\nk: [a, b\n---",
                     "---\nk: |\n---", "---\nk:\n  - a\n  - 'b'\n---\n", "---\na: 'it''s'\n---"]:
            fmparse.parse(text)

    def test_every_rule_documented(self):
        with open(os.path.join(ROOT, "plugin", "skills", "subagent-doctor", "references", "lint-rules.md")) as fh:
            doc = fh.read()
        missing = [r for r in lint.FIX if not re.search(r"`%s`" % re.escape(r), doc)]
        self.assertEqual(missing, [])

    def test_exit_codes(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(lint.main(["--dirs", os.path.join(AGENTS, "good"), "--json"]), 0)
            self.assertEqual(lint.main(["--dirs", os.path.join(AGENTS, "bad")]), 1)
            self.assertEqual(lint.main(["--dirs", "/nonexistent-agents-dir"]), 2)


if __name__ == "__main__":
    unittest.main()
