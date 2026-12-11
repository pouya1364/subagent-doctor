import os
import unittest

from helpers import AGENTS, TRANSCRIPTS
import why_not


def diag(name, **kw):
    dirs = kw.pop("dirs", [("project", os.path.join(AGENTS, "good")), ("user", os.path.join(AGENTS, "bad"))])
    return why_not.diagnose(name, root=TRANSCRIPTS, dirs=dirs, **kw)


class WhyNotTest(unittest.TestCase):
    def test_lint_errors_are_the_cause(self):
        r = diag("no-desc")
        self.assertEqual(r["verdict"], "not-loading")
        self.assertTrue(any("missing-description" in f for f in r["fix"]))

    def test_not_found_suggests_close_names(self):
        r = diag("code-reviewr")
        self.assertEqual(r["verdict"], "not-found")
        self.assertIn("code-reviewer", r["did_you_mean"])

    def test_weak_match_ranks_competitor_and_rewrites_description(self):
        r = diag("code-reviewer", prompt="run the test suite and fix the failing parser tests please today")
        self.assertEqual(r["verdict"], "weak-match")
        self.assertEqual(r["prompts"][0]["competitors"][0]["name"], "test-runner")
        self.assertTrue(any(f.startswith("Rewrite the description") for f in r["fix"]))

    def test_good_match_small_task_suggests_explicit_mention(self):
        r = diag("test-runner", prompt="tests fail: run the suite and propose fixes")
        self.assertEqual(r["prompts"][0]["place"], 1)
        self.assertTrue(any("@agent-test-runner" in f for f in r["fix"]))

    def test_session_listing_used_as_ground_truth(self):
        r = diag("test-runner", session="s1")
        self.assertFalse(r["loaded_in_session"])
        self.assertEqual(r["verdict"], "not-listed")
        r = diag("code-reviewer", session="s1")
        self.assertTrue(r["loaded_in_session"])
        self.assertEqual(r["launched"], 2)

    def test_unknown_session(self):
        self.assertEqual(diag("code-reviewer", session="nope")["verdict"], "error")

    def test_output_is_hint_not_guarantee(self):
        self.assertIn("hint", why_not.render(diag("code-reviewer", prompt="review this diff")))

    def test_secrets_never_reach_output(self):
        import json
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        src = open(os.path.join(AGENTS, "good", "code-reviewer.md")).read()
        with open(os.path.join(d, "code-reviewer.md"), "w") as fh:
            fh.write(src.replace("description: ", "description: api_key=AbCdEf123456789xyz ", 1))
        shutil.copy(os.path.join(AGENTS, "good", "test-runner.md"), d)
        r = diag("code-reviewer", dirs=[("project", d)], prompt="run the failing tests with "
                 "sk-" "ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123 and AKIAIOSFODNN7EXAMPLE password=hunter2xyz")
        out = (json.dumps(r) + why_not.render(r)).lower()
        for s in ("abcdef123456789xyz", "sk-ant-api03", "akiaiosfodnn7", "hunter2xyz"):
            self.assertNotIn(s, out)
        self.assertNotIn("password", r["prompts"][0]["missing_words"])
        self.assertTrue(any(f.startswith("Rewrite the description") for f in r["fix"]))


if __name__ == "__main__":
    unittest.main()
