"""Static checks on Claude Code agent files. Stdlib only. Read-only.

Usage: lint_agents.py [--dirs DIR ...] [--plugins] [--json]
Exit 1 when any file has an error (a problem that stops the agent loading).
Rules and fixes: references/lint-rules.md. Spec: references/subagent-spec.md.
"""
import argparse
import difflib
import fnmatch
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmparse  # noqa: E402
from redact import redact  # noqa: E402

FIELDS = {"name", "description", "tools", "disallowedTools", "model", "permissionMode", "maxTurns",
          "autoCompactWindow", "skills", "mcpServers", "hooks", "memory", "background", "omitClaudeMd",
          "effort", "isolation", "color", "initialPrompt", "experimental"}
MODELS = {"sonnet", "opus", "haiku", "fable", "inherit"}
COLORS = {"red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"}
ENUMS = {
    "permissionMode": {"default", "acceptEdits", "auto", "dontAsk", "bypassPermissions", "plan", "manual"},
    "effort": {"low", "medium", "high", "xhigh", "max"},
    "memory": {"user", "project", "local"},
    "isolation": {"worktree"},
}
TOOLS = set("""Agent Artifact AskUserQuestion Bash CodeHost CronCreate CronDelete CronList Edit EndConversation
EnterPlanMode EnterWorktree ExitPlanMode ExitWorktree Glob Grep ListAgents ListMcpResourcesTool ListPlugins
ListSkills LSP Monitor NotebookEdit PowerShell propose_skills PushNotification Read ReadMcpResourceTool
RemoteTrigger REPL ReportFindings ScheduleWakeup SearchPlugins SearchSkills SendFeedback SendMessage
SendUserFile ShareOnboardingGuide Skill SubagentHandback SuggestPluginInstall SuggestSkills TaskCreate TaskGet
TaskList TaskStop TaskUpdate TodoWrite ToolSearch WaitForMcpServers WebFetch WebSearch Workflow Write""".split())
LEGACY_TOOLS = {"Task": "Agent", "MultiEdit": "Edit", "LS": "Glob", "NotebookRead": "Read", "TaskOutput": "Read"}
NOT_IN_SUBAGENTS = {"AskUserQuestion", "CodeHost", "EndConversation", "EnterPlanMode", "ExitPlanMode", "propose_skills",
                    "ScheduleWakeup", "WaitForMcpServers", "Workflow"}
IN_BACKGROUND = set("""Agent Read Grep Glob LSP Bash PowerShell Edit Write NotebookEdit WebFetch WebSearch TodoWrite
Skill ToolSearch EnterWorktree ExitWorktree Monitor TaskStop SendMessage Artifact ListPlugins ListSkills SearchPlugins
SearchSkills REPL SubagentHandback""".split())  # background runs, the default, drop other built-in tools
DESCRIPTION_BUDGET = 15000  # estimated tokens for all agents together; Claude Code warns above this
BUILT_IN = {"claude", "claude-code-guide", "Explore", "general-purpose", "Plan", "statusline-setup", "web-fetch"}
NEAR_FOLDERS = ("agent", "subagent", "subagents")  # beside the real folder, agents
PLUGIN_IGNORED = {"permissionMode", "mcpServers", "hooks", "initialPrompt"}

TRIGGER = re.compile(r"(?i)\buse (it |this (agent )?|me )?(when|whenever|for|to|after|before|proactively|immediately)\b|"
                     r"\bproactively\b|\bmust be used\b|\binvoke (it )?(when|for|after)\b|\bwhen (the )?user\b|"
                     r"\bwhenever\b|\bdelegate\b|\btrigger")
SCOPE = re.compile(r"(?i)\byou are\b|\byour (job|role|task|goal|purpose|responsibilit)|\bfocus(es)? on\b|\bonly\b|"
                   r"\bscope\b|\bresponsib|\bdo not\b|\bnever\b")
STOP = re.compile(r"(?i)\breturn\b|\breport (back|to)\b|\bwhen (you are |you're )?(done|finished|complete)|\bstop\b|"
                  r"\bhand ?back\b|\bsummar|\bfinal (answer|report|message|output)|\boutput format\b|\brespond with\b|"
                  r"\byour (reply|response|report)\b|(?m:^#+ *(final )?(output|report|response)\b)|"
                  r"(?m:(^[ \t]*([-*]|\d+\.)?[ \t]*|\. )report )")
SPAWNS = re.compile(r"(?i)\b(spawn|launch|dispatch|delegate to|hand off to|start)\s+(an?\s+|another\s+|the\s+)?"
                    r"([\w-]+\s+)?(sub-?agents?|agents?)\b|\b(use|call|with|via|through) the Agent tool\b(?!['’])")

LOADS_SKILL = re.compile(r"(?i)(\b(?:not|never|don't)\s+)?\b(?:load|invoke|use|run)\s+the\s+[`\"'*]+([\w:-]+)[`\"'*]+(?:'s)?\s+skill\b")

FIX = {  # rule -> one-line fix (same text as references/lint-rules.md)
    "bom": "save the file as UTF-8 without BOM",
    "blank-above": "delete the blank lines so --- is the very first line",
    "no-frontmatter": "start the file with ---, name:, description:, ---",
    "unclosed": "add a line with only --- after the last frontmatter field",
    "yaml-tab": "indent with spaces",
    "yaml-indent": "remove the indentation or attach the line to the key above",
    "yaml-syntax": "write each field as 'key: value' on its own line",
    "yaml-duplicate-key": "keep one copy of the key",
    "yaml-unclosed-quote": "close the quote, or remove it",
    "yaml-after-quote": "move the text inside the quotes",
    "yaml-unclosed-flow": "close the bracket, or write the list as 'a, b'",
    "yaml-not-text": "wrap the value in double quotes, or use a real word",
    "yaml-reserved": "wrap the whole value in double quotes",
    "yaml-anchor-tag": "wrap the whole value in double quotes",
    "yaml-comment": "wrap the whole value in double quotes so # is kept",
    "yaml-colon": "wrap the whole value in double quotes",
    "missing-name": "add name: your-agent-name",
    "bad-name": "use a name without ':' that does not start with '-', at most 256 chars",
    "name-style": "use lowercase words joined by hyphens, e.g. code-reviewer",
    "name-filename": "rename the file to <name>.md so it is easy to find (optional)",
    "duplicate-name": "rename one agent; only one of them loads",
    "shadowed": "rename one if you want both; otherwise this is expected",
    "shadowed-differs": "copy the newer text into the file that wins, or delete or rename one of them",
    "wrong-folder": "move the file to the agents folder next to it",
    "wrong-extension": "rename the file so it ends in .md",
    "overrides-builtin": "rename it, unless you mean to replace the built-in agent",
    "missing-skill": "fix the name, install the skill, or remove it from skills:",
    "skill-without-tool": "add skills: with that name, or add Skill to tools",
    "tools-cancelled": "remove the tools it needs from disallowedTools",
    "disallowed-specifier": "remove the entry to keep the tool, and block the command with a deny rule in your settings",
    "missing-description": "add description: Use when ... (one line)",
    "description-multiline": "put the description on one line, in double quotes if it has ': ' or '#'",
    "description-length": "keep the description between 30 and 500 characters",
    "description-no-trigger": "start with 'Use when ...' or 'Use proactively after ...' and name concrete tasks",
    "similar-description": "make each description name tasks the other does not cover",
    "description-budget": "shorten the longest descriptions, or remove agents you no longer use",
    "unknown-field": "fix the spelling; unknown fields are silently ignored",
    "unknown-tool": "use a name from the tools list, or mcp__<server>__<tool>",
    "legacy-tool": "use the current tool name",
    "empty-tools": "remove tools: if you want all tools, or list the ones it needs",
    "no-valid-tools": "list at least one real tool, or remove tools: to inherit all",
    "tool-unavailable": "remove it; subagents never get this tool",
    "tool-foreground-only": "ask Claude to wait for the subagent when it needs this tool, or remove it",
    "bad-model": "use sonnet, opus, haiku, fable, inherit or a full claude-... model ID",
    "bad-color": "use red, blue, green, yellow, purple, orange, pink or cyan",
    "bad-value": "use one of the listed values, or a whole number",
    "plugin-ignored": "remove it; plugin agents ignore this field",
    "empty-body": "write the agent's instructions below the frontmatter",
    "body-too-long": "move reference material out; keep instructions under 300 lines",
    "no-scope": "say what the agent does and what it must not do",
    "no-stop": "say when to stop and what to return to the main session",
    "spawn-without-agent": "add Agent to tools, or drop the spawning instructions",
}


def home():
    return os.path.expanduser("~")


def default_dirs(cwd=None, plugins=False):
    """-> [(scope, dir)] in precedence order: project (nearest first), user, plugins."""
    user = os.path.join(home(), ".claude", "agents")
    out, d = [], os.path.abspath(cwd or os.getcwd())
    while True:
        p = os.path.join(d, ".claude", "agents")
        if os.path.isdir(p) and os.path.realpath(p) != os.path.realpath(user):
            out.append(("project", p))
        if os.path.exists(os.path.join(d, ".git")) or d in (home(), os.path.dirname(d)):
            break
        d = os.path.dirname(d)
    out.append(("user", user))
    if plugins:
        out += plugin_dirs(cwd)
    return out


def config_dirs(cwd=None):
    """The .claude folders that apply in cwd, nearest first, user's last. They may not exist."""
    dirs, d = [], os.path.abspath(cwd or os.getcwd())
    while True:
        dirs.append(d)
        if os.path.exists(os.path.join(d, ".git")) or d in (home(), os.path.dirname(d)):
            break
        d = os.path.dirname(d)
    if home() not in dirs:
        dirs.append(home())
    return [os.path.join(d, ".claude") for d in dirs]


def settings_files(cwd=None):
    """Settings files that apply in cwd, nearest first, user's last. Managed settings are not read."""
    out = [os.path.join(d, f) for d in config_dirs(cwd) for f in ("settings.local.json", "settings.json")]
    return [p for p in out if os.path.isfile(p)]


def _settings(cwd):
    """Yield (path, dict) for each readable settings file."""
    for path in settings_files(cwd):
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            yield path, d


def denied_by(name, cwd=None):
    """-> (rule, settings file) that stops Claude from starting this agent, or None."""
    for path, d in _settings(cwd):
        perms = d.get("permissions")
        rules = perms.get("deny") if isinstance(perms, dict) else None
        for rule in rules if isinstance(rules, list) else []:
            m = re.fullmatch(r"(?:Agent|Task)(?:\((.*)\))?", str(rule).strip())
            if m and (m.group(1) is None or fnmatch.fnmatchcase(name, m.group(1).strip())):
                return str(rule), path
    return None


def plugin_dirs(cwd=None):
    """Enabled plugins' agents dirs, newest cached version of each plugin."""
    enabled = {}
    for _, d in _settings(cwd):  # nearest file wins
        for k, v in (d.get("enabledPlugins") if isinstance(d.get("enabledPlugins"), dict) else {}).items():
            enabled.setdefault(k, v)
    best = {}
    for p in glob.glob(os.path.join(home(), ".claude", "plugins", "cache", "*", "*", "*", "agents")):
        market, plugin = p.split(os.sep)[-4:-2]
        if enabled and not enabled.get(plugin + "@" + market):
            continue
        if plugin not in best or os.path.getmtime(p) > os.path.getmtime(best[plugin]):
            best[plugin] = p
    return [("plugin:" + k, v) for k, v in sorted(best.items())]


def description_tokens(agents):
    """Estimated tokens of every distinct agent's name and description (4 characters per token)."""
    # ponytail: chars/4 estimate, use a tokenizer if the limit ever needs an exact answer
    return sum(len(n) + len(d) for n, d in {a["name"]: a["description"] for a in reversed(agents)
                                            if a["name"] and a["description"]}.items()) // 4


def budget_note(agents):
    n = description_tokens(agents)
    return None if n <= DESCRIPTION_BUDGET else (
        "WARN   description-budget: all agent descriptions together are about %d tokens; Claude Code warns above %d\n"
        "       fix: %s" % (n, DESCRIPTION_BUDGET, FIX["description-budget"]))


def load(dirs):
    """-> list of agent dicts: path, scope, rank, name, fm, parsed."""
    agents = []
    for rank, (scope, d) in enumerate(dirs):
        for path in sorted(glob.glob(os.path.join(d, "**", "*.md"), recursive=True)):
            if os.path.isdir(path):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    parsed = fmparse.parse(fh.read())
            except OSError as e:
                parsed = {"fm": None, "body": "", "multiline": set(), "issues": [
                    {"sev": "error", "rule": "no-frontmatter", "line": 0, "msg": "cannot read: %s" % e}]}
            fm = parsed["fm"] or {}
            if not fm.get("name") and os.path.basename(path).lower() == "readme.md":
                continue  # notes, not an agent
            name = fm.get("name") if isinstance(fm.get("name"), str) else None
            if name and scope.startswith("plugin:"):
                name = scope.split(":", 1)[1] + ":" + name
            agents.append({"path": path, "scope": scope, "rank": rank, "dir": d, "name": name,
                           "fm": fm, "parsed": parsed, "description": _desc(fm)})
    return agents


def _read(path):
    """Parsed frontmatter if this file looks like an agent, else None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            fm = fmparse.parse(fh.read())["fm"] or {}
    except OSError:
        return None
    return fm if fm.get("name") and fm.get("description") else None


def strays(dirs, cwd=None):
    """Agent files that never load because of where they are or how they are named -> lint results."""
    own = [d for s, d in dirs if not s.startswith("plugin:")]
    bases = {os.path.dirname(os.path.abspath(d)) for d in own if os.path.basename(os.path.abspath(d)) == "agents"}
    bases |= set(config_dirs(cwd)) if cwd else set()
    found = [(p, "wrong-folder", "it is in the folder %r, which is not read" % n) for b in sorted(bases)
             for n in NEAR_FOLDERS for p in sorted(glob.glob(os.path.join(b, n, "**", "*.md"), recursive=True))]
    found += [(p, "wrong-extension", "only files ending in .md are read") for d in own for ext in ("MD", "txt", "markdown", "mdx", "yaml", "yml")
              for p in sorted(glob.glob(os.path.join(d, "**", "*." + ext), recursive=True))]
    out = []
    for path, rule, msg in found:
        fm = _read(path)
        if fm:
            out.append({"path": path, "scope": "not read", "name": str(fm["name"]), "findings": [
                {"sev": "error", "rule": rule, "line": 0, "msg": msg}]})
    return out


def skill_exists(name, agent):
    """Is there a skill of this name in the project, home or an installed plugin?"""
    last = name.split(":")[-1]
    bases = [os.path.dirname(agent["dir"])] + config_dirs()
    if any(os.path.isfile(os.path.join(b, "skills", last, "SKILL.md")) for b in bases):
        return True
    plugins = os.path.join(home(), ".claude", "plugins")
    return any(glob.glob(os.path.join(plugins, *parts, "skills", glob.escape(last), "SKILL.md"))
               for parts in (("cache", "*", "*", "*"), ("synced", "*", "*")))


def could_use(agent, cwd):
    """Could a session in cwd use this agent? A project agent only exists inside its own project."""
    # ponytail: a user agent overridden in another project still counts that project's runs
    d = os.path.abspath(agent["dir"])
    if agent["scope"] == "user" or not d.endswith(os.path.join(".claude", "agents")):
        return True
    root = os.path.dirname(os.path.dirname(d))
    return bool(cwd) and (cwd == root or cwd.startswith(root + os.sep))


def _desc(fm):
    d = fm.get("description")
    return d if isinstance(d, str) else ""


STOPWORDS = set("""a an and or of to in on for with by is are be been this that these those it its as at from your you
use used using when whenever agent agents subagent should can will any all into via per not no do does than then
also only just more most other such they them their there here what which who how why if else after before about
over under like make made need needs please help helps want claude task tasks work me my our we i so get""".split())


def stem(w):
    for suf in ("ing", "ers", "er", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def words(text):
    """Content words, lightly stemmed."""
    return {stem(w) for w in re.findall(r"[a-z][a-z0-9+#-]*[a-z0-9]", (text or "").lower())
            if w not in STOPWORDS and len(w) > 2}


def similarity(a, b):
    """Set cosine of content words: 0..1."""
    wa, wb = (a if isinstance(a, set) else words(a)), (b if isinstance(b, set) else words(b))
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / (len(wa) * len(wb)) ** 0.5


def check(agent):
    """Per-file findings -> list of {sev, rule, line, msg}."""
    p, fm, out = agent["parsed"], agent["fm"], []

    def add(sev, rule, msg, line=0):
        out.append({"sev": sev, "rule": rule, "line": line, "msg": msg})

    out += p["issues"]
    if p["fm"] is None:
        return out
    plugin = agent["scope"].startswith("plugin:")
    name = fm.get("name")
    if not name or not isinstance(name, str):
        add("error", "missing-name", "no name: field, so Claude Code treats the file as documentation")
    elif name.startswith("-") or ":" in name or len(name) > 256:
        add("error", "bad-name", "name %r starts with '-', contains ':' or is too long, so the file is skipped" % name)
    else:
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
            if name not in BUILT_IN:
                add("info", "name-style", "name %r is not lowercase-kebab-case" % name)
        if name in BUILT_IN and not plugin:
            add("info", "overrides-builtin", "it replaces the built-in agent %r" % name)
        stemname = os.path.splitext(os.path.basename(agent["path"]))[0]
        if stemname != name:
            add("info", "name-filename", "file is %s.md but name is %r (allowed: name decides)" % (stemname, name))

    desc = fm.get("description")
    if not desc or not isinstance(desc, str) or not desc.strip():
        add("error", "missing-description", "no description:, so the file is skipped")
    else:
        if "description" in p["multiline"]:
            add("warn", "description-multiline", "description spans several lines; basic frontmatter parsers "
                "and older Claude Code versions drop or cut it")
        if not 30 <= len(desc) <= 500:
            add("warn", "description-length", "description is %d chars (aim for 30-500)" % len(desc))
        if not TRIGGER.search(desc):
            add("warn", "description-no-trigger", "description says what the agent is, not when to use it")
        elif len(words(desc)) < 5:
            add("warn", "description-no-trigger", "description names too few concrete tasks to route on")

    for k in fm:
        if k not in FIELDS:
            close = difflib.get_close_matches(k, FIELDS, n=1)
            add("warn", "unknown-field", "unknown field %r is ignored%s" % (k, " (did you mean %r?)" % close[0] if close else ""))
        elif plugin and k in PLUGIN_IGNORED:
            add("warn", "plugin-ignored", "plugin agents ignore %r" % k)

    tools = fmparse.as_list(fm.get("tools"))
    if "tools" in fm and not tools:
        add("warn", "empty-tools", "tools: is empty, which gives the agent every tool, not none")
    if "tools" in fm and fm["tools"] not in (None, ""):
        valid = 0
        for t in tools:
            base = t.split("(", 1)[0].strip()
            if base in TOOLS or base.startswith("mcp__") or base == "*":
                valid += 1
                if base in NOT_IN_SUBAGENTS and not (base == "ExitPlanMode" and fm.get("permissionMode") == "plan"):
                    add("info", "tool-unavailable", "%s is never given to subagents" % base)
                elif base in TOOLS - IN_BACKGROUND - NOT_IN_SUBAGENTS:
                    add("info", "tool-foreground-only", "%s is usually dropped in background runs, the default" % base)
            elif base in LEGACY_TOOLS:
                valid += 1
                add("warn", "legacy-tool", "%s is an old tool name; use %s" % (base, LEGACY_TOOLS[base]))
            else:
                close = difflib.get_close_matches(base, TOOLS, n=1)
                add("warn", "unknown-tool", "unknown tool %r%s" % (base, " (did you mean %r?)" % close[0] if close else ""))
        if not valid and tools:
            add("error", "no-valid-tools", "no entry in tools: is a real tool, so the agent usually fails to launch")
    for t in fmparse.as_list(fm.get("disallowedTools")):
        base = t.split("(", 1)[0].strip()
        if not (base in TOOLS or base in LEGACY_TOOLS or base.startswith("mcp__")):
            add("warn", "unknown-tool", "unknown tool %r in disallowedTools" % base)
        elif "(" in t and base != "Agent":
            add("warn", "disallowed-specifier", "%s removes %s completely, not only the matching calls" % (t, base))
    denied = {t.split("(", 1)[0].strip() for t in fmparse.as_list(fm.get("disallowedTools"))}
    listed = {t.split("(", 1)[0].strip() for t in tools}
    if listed and listed <= denied and not fm.get("memory"):  # memory adds file tools
        add("warn", "tools-cancelled", "disallowedTools removes every tool in tools:, so it starts with none")
    skills = fmparse.as_list(fm.get("skills"))
    for s in skills:
        if not skill_exists(s, agent):
            add("warn", "missing-skill", "skill %r was not found in the project, home or plugins, and a missing skill "
                "is skipped without a message (bundled skills cannot be checked)" % s)

    model = fm.get("model")
    if model is not None and not (isinstance(model, str) and (
            re.sub(r"\[1m\]$", "", model) in MODELS or re.search(r"(^|[./])claude-[a-z0-9]|^arn:", model))):
        add("warn", "bad-model", "model %r is not a known alias or claude-... ID" % (model,))
    color = fm.get("color")
    if color is not None and str(color) not in COLORS:
        add("warn", "bad-color", "color %r is not supported" % (color,))
    for k, allowed in ENUMS.items():
        if fm.get(k) is not None and str(fm[k]) not in allowed:
            add("warn", "bad-value", "%s %r is not one of: %s" % (k, fm[k], ", ".join(sorted(allowed))))

    for k, low in (("maxTurns", 1), ("autoCompactWindow", 100000)):
        if fm.get(k) is not None and not (re.fullmatch(r"\d+", str(fm[k])) and int(fm[k]) >= low):
            add("warn", "bad-value", "%s %r is not a whole number of %d or more" % (k, fm[k], low))

    body = p["body"].strip()
    if "Skill" in denied or (listed and not listed & {"Skill", "*"}):
        have = {s.split(":")[-1] for s in skills}
        want = {m.group(2) for m in LOADS_SKILL.finditer(body) if not m.group(1)}
        for s in sorted(w for w in want if w.split(":")[-1] not in have):
            add("warn", "skill-without-tool", "told to load the skill %r, but it has no Skill tool" % s)
    n = len(body.splitlines())
    if not body:
        add("warn", "empty-body", "no instructions below the frontmatter")
    else:
        if n > 300:
            add("warn", "body-too-long", "body is %d lines" % n)
        if not SCOPE.search(body):
            add("info", "no-scope", "body does not state the agent's scope or limits")
        if not STOP.search(body):
            add("info", "no-stop", "body does not say when to stop or what to return")
        if SPAWNS.search(body) and "tools" in fm and not any(t.split("(")[0].strip() in ("Agent", "Task") for t in tools):
            add("warn", "spawn-without-agent", "body asks it to start other agents, but tools: omits Agent "
                "(nesting works up to 3 levels only when Agent is available)")
    return out


def cross_check(agents):
    """Findings that need every agent that loads: duplicate names, shadowing, similar descriptions -> {path: [...]}"""
    out = {}
    by_name = {}
    for a in agents:
        if a["name"]:
            by_name.setdefault(a["name"], []).append(a)
    for name, group in by_name.items():
        group.sort(key=lambda a: a["rank"])
        for a in group[1:]:
            winner = group[0]
            if a["dir"] == winner["dir"] or (a["scope"] == winner["scope"] == "custom"):
                out.setdefault(a["path"], []).append({"sev": "error", "rule": "duplicate-name", "line": 0,
                    "msg": "name %r is also used by %s in the same folder; only one loads" % (name, winner["path"])})
            else:
                same = all(a["parsed"][k] == winner["parsed"][k] for k in ("fm", "body"))
                out.setdefault(a["path"], []).append({
                    "sev": "info" if same else "warn", "rule": "shadowed" if same else "shadowed-differs", "line": 0,
                    "msg": "%s agent %r is overridden here by the %s one at %s%s" % (
                        a["scope"], name, winner["scope"], winner["path"],
                        "" if same else ", and the two differ: edits to this copy have no effect here")})
    live = [a for a in agents if a["description"]]
    group = list(range(len(live)))  # agents with overlapping descriptions share a number
    bags = [words(a["description"]) for a in live]
    for i, a in enumerate(live):
        for j in range(i + 1, len(live)):
            if a["name"] != live[j]["name"] and group[i] != group[j] and similarity(bags[i], bags[j]) >= 0.5:
                old, new = group[j], group[i]
                group = [new if g == old else g for g in group]
    for g in set(group):
        members = [a for a, x in zip(live, group) if x == g]
        last = members[-1]
        names = sorted({a["name"] or os.path.basename(a["path"]) for a in members} - {last["name"]})
        if names:  # one finding per group, on its last file
            more = " and %d more" % (len(names) - 8) if len(names) > 8 else ""
            out.setdefault(last["path"], []).append({"sev": "warn", "rule": "similar-description", "line": 0,
                "msg": "description overlaps with %s%s; they compete for the same tasks" % (
                    ", ".join(repr(n) for n in names[:8]), more)})
    return out


def lint(dirs, cwd=None):
    """-> (agents, results). Results start with one per agent, in order; files that never load follow."""
    agents = load(dirs)
    found = [check(a) for a in agents]
    # a file that is skipped overrides nothing: the next copy loads instead
    extra = cross_check([a for a, fs in zip(agents, found) if not is_skipped(fs)])
    results = [{"path": a["path"], "scope": a["scope"], "name": a["name"],
                "findings": fs + extra.get(a["path"], [])} for a, fs in zip(agents, found)] + strays(dirs, cwd)
    for r in results:
        for x in r["findings"]:
            x["fix"] = FIX.get(x["rule"], "")
            x["msg"] = redact(x["msg"])
    return agents, results


def is_skipped(findings):
    """Is the file not loaded at all? An agent without a valid tool loads, and fails when it starts."""
    return any(x["sev"] == "error" and x["rule"] != "no-valid-tools" for x in findings)


def has_errors(result):
    return any(x["sev"] == "error" for x in result["findings"])


def render(results):
    rows = []
    for r in results:
        label = "%s (%s)" % (r["name"] or os.path.basename(r["path"]), r["scope"])
        if not r["findings"]:
            rows.append("OK     %s" % label)
        for x in sorted(r["findings"], key=lambda x: ["error", "warn", "info"].index(x["sev"])):
            line = ":%d" % x["line"] if x["line"] else ""
            rows.append("%-6s %s %s%s: %s\n       fix: %s" % (x["sev"].upper(), label, x["rule"], line, x["msg"], x["fix"]))
    n_err = sum(has_errors(r) for r in results)
    rows.append("\n%d agent file(s), %d with errors (will not load)." % (len(results), n_err))
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Lint Claude Code agent files (read-only).")
    ap.add_argument("--dirs", nargs="+", help="agents folders to check (default: project and user agents folders)")
    ap.add_argument("--plugins", action="store_true", help="also check installed plugins' agents")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    dirs = [("custom", d) for d in args.dirs] if args.dirs else default_dirs(plugins=args.plugins)
    dirs = [(s, d) for s, d in dirs if os.path.isdir(d)]
    cwd = None if args.dirs else os.getcwd()
    if not dirs and not (cwd and strays([], cwd)):
        print("No agents folder found (looked for .claude/agents in this project and your home folder).", file=sys.stderr)
        return 2
    agents, results = lint(dirs, cwd)
    if args.json:
        print(json.dumps({"dirs": [d for _, d in dirs], "results": results,
                          "description_tokens": description_tokens(agents)}, indent=2))
    else:
        print("Checked: " + ", ".join(d for _, d in dirs) + "\n")
        print("\n".join(filter(None, [render(results), budget_note(agents)])))
    return 1 if any(has_errors(r) for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
