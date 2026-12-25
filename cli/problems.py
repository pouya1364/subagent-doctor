"""Why did a subagent run go wrong? Rules over one run's evidence. Stdlib only.

Markers were read from Claude Code 2.1 output. Rules and fixes: references/run-problems.md.
"""
import re

from redact import redact

FIX = {  # rule -> one-line fix (same rules as references/run-problems.md)
    "launch-refused": "correct the names in tools:, or remove tools: to inherit all",
    "launch-failed": "read the error; lint the agent file",
    "api-error": "wait for the limit or outage to clear, then ask Claude to resume the subagent",
    "turn-limit": "raise or remove maxTurns, narrow the task, or ask Claude to resume the subagent",
    "missing-tool": "add the tool to tools:; if it only exists in foreground runs, ask Claude to wait for the subagent",
    "tool-not-in-session": "adding it to tools: will not help; tell the agent what to use instead, e.g. grep through Bash",
    "denied": "allow the action in your permission rules, or tell the agent to work without it",
    "repeated-failure": "tell the agent what to do when this call fails, e.g. stop and report after two tries",
    "empty-report": "end the agent's instructions with exactly what to return",
    "asked-back": "a subagent cannot ask you questions: put the missing facts in the request or the agent file",
    "thin-handoff": "name the files, goal and expected output in your request so Claude passes them on",
    "model-fallback": "its model was unavailable; check the model: value and your plan's access",
}
SEVERITY = {"launch-refused": "error", "launch-failed": "error", "api-error": "error", "turn-limit": "error",
            "thin-handoff": "info", "model-fallback": "info"}  # the rest are warn

TURN_LIMIT = re.compile(r"turn limit (before finishing|\(partial result)")
API_ERROR = re.compile(r"Agent terminated early due to an API error|(?:run|agent) (?:was )?cut off by")
FALLBACK = re.compile(r"This agent switched to \S+ because its earlier model could not be used")
NO_TOOL = re.compile(r"No such tool available: ([\w-]+)")
NOT_IN_SESSION = re.compile(r"is not available in this session")
DENIED = re.compile(r"has been denied|doesn't want to proceed with this tool use|haven't granted it yet")
ASKED = re.compile(r"(?i)\b(could|can|would) you (please )?(provide|share|clarify|specify|tell me|confirm)\b|"
                   r"\bplease (provide|share|clarify|specify)\b|\bI (need|require) more (information|context|details)\b")
MIN_HANDOFF_WORDS = 12


def edges(text, n=600):
    """Harness notes sit at the start or end of a result; the middle is the agent's own words."""
    text = text or ""
    return text if len(text) <= 2 * n else text[:n] + "\n" + text[-n:]


def find(result_text, status, sub=None, prompt=""):
    """-> [{sev, rule, msg, fix}] for one run. sub: trace_agents.load_subagent(), or None if no file exists."""
    out, res = [], edges(result_text)

    def add(rule, msg):
        out.append({"sev": SEVERITY.get(rule, "warn"), "rule": rule, "msg": redact(" ".join(msg.split()))[:240],
                    "fix": FIX[rule]})

    if "would be spawned with zero tools" in res:
        add("launch-refused", "none of its tools could be used, so it never started")
        return out
    if API_ERROR.search(res) or (sub and sub["api_error"]):
        add("api-error", "stopped by an API error: %s" % ((sub or {}).get("api_error") or res)[:160])
    elif status == "error" and not sub:
        add("launch-failed", "failed with no transcript of its own: %s" % (res[:160] or "no message"))
    if TURN_LIMIT.search(res):
        add("turn-limit", "stopped at its turn limit; the result is partial")
    if FALLBACK.search(res):
        add("model-fallback", "finished on a fallback model")
    if sub:
        missing, absent, denied, repeats = {}, {}, {}, {}
        for tool, key, text, rejected in sub["errors"]:
            m = NO_TOOL.search(text)
            if m:
                kind = absent if NOT_IN_SESSION.search(text) else missing
                kind[m.group(1)] = kind.get(m.group(1), 0) + 1
            elif rejected or DENIED.search(text):
                denied[tool] = denied.get(tool, 0) + 1
            repeats[(tool, key)] = repeats.get((tool, key), 0) + 1
        if missing:
            add("missing-tool", "tried tools it does not have: " + _counts(missing))
        if absent:
            add("tool-not-in-session", "tried tools the whole session lacked: " + _counts(absent))
        if denied:
            add("denied", "tool calls were denied: " + _counts(denied))
        worst = max(repeats.items(), key=lambda kv: kv[1], default=None)
        if worst and worst[1] >= 3:
            add("repeated-failure", "the same %s call failed %d times" % (worst[0][0], worst[1]))
        final = sub["final"].strip()
        if status == "ok" and len(final) < 20:
            add("empty-report", "finished with %s" % ("a %d-character report" % len(final) if final else "no report"))
        elif "?" in final[-400:] and ASKED.search(final[-400:]):
            add("asked-back", "its report ends by asking for information")
        prompt = prompt or sub["prompt"]
    if prompt and len(prompt.split()) < MIN_HANDOFF_WORDS and any(x["rule"] != "model-fallback" for x in out):
        add("thin-handoff", "Claude's handoff was only %d word(s)" % len(prompt.split()))
    return out


def _counts(d):
    return ", ".join("%s (%d)" % kv for kv in sorted(d.items(), key=lambda kv: -kv[1]))
