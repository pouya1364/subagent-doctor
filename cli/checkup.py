"""Check every agent at once: loading, blocking, failed runs, savings, in one ranked list. Read-only, stdlib only.

Usage: checkup.py [--root DIR] [--since 30d] [--project TEXT] [--dirs DIR ...] [--json]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fmparse  # noqa: E402
import lint_agents as lint  # noqa: E402
import trace_agents as trace  # noqa: E402

READ_ONLY = {"Read", "Grep", "Glob", "LSP", "WebFetch", "WebSearch", "ToolSearch", "TodoWrite", "SubagentHandback"}
CHEAPER = [("claude-fable", "sonnet", "claude-sonnet-5-6"), ("claude-opus", "sonnet", "claude-sonnet-5-6"),
           ("claude-sonnet", "haiku", "claude-haiku-5-5")]
MIN_RUNS = 3
MIN_SESSIONS = 10  # fewer say little about whether an agent is needed
PRELOAD_TOKENS = 2000
ORDER = ["broken", "failing", "improve", "save"]


def cheaper_model(runs, prices):
    """Agents that only read and run on a pricier model -> [(name, alias, usd saved)]."""
    out, by_type = [], {}
    for r in runs:
        by_type.setdefault(r["type"], []).append(r)
    for name, rs in by_type.items():
        used = {t for r in rs for t in r["tools"]}
        if len(rs) < MIN_RUNS or not used or used - READ_ONLY:
            continue
        for prefix, alias, model in CHEAPER:
            if not all(str(r["model"]).startswith(prefix) for r in rs):
                continue
            now = sum(r["cost_usd"] or 0 for r in rs)
            then = sum(trace.cost({model + (trace.LONG if k.endswith(trace.LONG) else ""): t}, prices) or 0
                       for r in rs for k, t in r["by_model"].items())
            if now - then >= 0.01:
                out.append((name, alias, now - then))
    return out


def preload_tokens(agent):
    """Estimated tokens of the user and project skills this agent preloads on every launch."""
    n = 0
    for skill in fmparse.as_list(agent["fm"].get("skills")):
        for base in (os.path.dirname(agent["dir"]), os.path.join(lint.home(), ".claude")):
            try:
                n += os.path.getsize(os.path.join(base, "skills", skill, "SKILL.md")) // 4
                break
            except OSError:
                continue
    return n


def created(path):
    """When the file was made, or last changed where the system does not record that."""
    st = os.stat(path)
    return getattr(st, "st_birthtime", st.st_mtime)


def checkup(root, since=None, project=None, dirs=None):
    """-> {items: [{group, agent, what, fix}], agents, runs, sessions}; items are ranked, worst first."""
    own = [(s, d) for s, d in (dirs or lint.default_dirs()) if os.path.isdir(d)]
    agents, results = lint.lint(own, None if dirs else os.getcwd())
    runs, sessions = trace.collect(root, since, project)
    in_use = {}  # name -> the file that wins
    for a, r in sorted(zip(agents, results), key=lambda x: lint.is_skipped(x[1]["findings"])):
        if a["name"]:
            in_use.setdefault(a["name"], a)
    # another project's agent is a different agent, even if it has the same name
    runs = [r for r in runs if (lint.could_use(in_use[r["type"]], r["cwd"]) if r["type"] in in_use else
                                dirs or r["type"] in lint.BUILT_IN or ":" in r["type"])]
    items = []

    def add(group, agent, what, fix, weight=1):
        items.append({"group": group, "agent": agent, "what": what, "fix": fix, "weight": weight})

    for r in results[len(agents):]:
        for f in r["findings"]:
            add("broken", r["name"], "%s: %s (%s)" % (f["rule"], f["msg"], r["path"]), f["fix"])
    for a, r in zip(agents, results):
        label = r["name"] or os.path.basename(r["path"])
        for f in r["findings"]:
            if f["sev"] != "info":
                add("broken" if f["sev"] == "error" else "improve", label, "%s: %s" % (f["rule"], f["msg"]), f["fix"])
        if lint.has_errors(r):
            continue
        blocked = lint.denied_by(a["name"])
        if blocked:
            add("broken", label, "blocked: deny rule %s in %s" % blocked, "remove the rule if you want this agent back")
            continue
        used = any(x["type"] == a["name"] for x in runs)
        is_old = not since or os.path.getmtime(a["path"]) < since.timestamp()
        born = created(a["path"])  # sessions that ended before then could not use it
        n = sum(lint.could_use(a, s["cwd"]) and os.path.getmtime(s["path"]) >= born for s in sessions)
        if n >= MIN_SESSIONS and not used and is_old:
            add("improve", label, "unused: no runs in %d sessions" % n,
                "run why_not.py --agent %s, or delete the file if you no longer need it" % label, 0)
        n = preload_tokens(a)
        if n >= PRELOAD_TOKENS:
            add("save", label, "preload: skills add about %d tokens to every launch" % n,
                "drop skills it rarely needs; it can still load them on demand", 0)
    everyone = agents if dirs else agents + lint.load(lint.plugin_dirs())
    tokens = lint.description_tokens(everyone)
    if tokens > lint.DESCRIPTION_BUDGET:
        add("improve", "all agents", "description-budget: descriptions total about %d tokens; Claude Code warns above %d"
            % (tokens, lint.DESCRIPTION_BUDGET), lint.FIX["description-budget"])

    changed = {name: os.path.getmtime(a["path"]) for name, a in in_use.items()}
    grouped, old = {}, {}
    for r in runs:
        ts = trace.parse_ts(r["ts"])
        before = ts and ts.timestamp() < changed.get(r["type"], 0)
        for x in r["problems"]:
            if x["sev"] != "info":
                (old if before else grouped).setdefault((r["type"], x["rule"]), []).append(x)
    for (name, rule), xs in old.items():
        if (name, rule) not in grouped:
            add("improve", name, "%s in %d run(s), all before its file last changed, so it may already be fixed"
                % (rule, len(xs)), "run it again to see whether this still happens", 0)
    for (name, rule), xs in grouped.items():
        total = sum(r["type"] == name for r in runs)
        add("failing", name, "%s in %d of %d runs, e.g. %s" % (rule, len(xs), total, xs[-1]["msg"]), xs[0]["fix"],
            len(xs) * (3 if xs[0]["sev"] == "error" else 1))
    for name, alias, usd in cheaper_model([r for r in runs if r["type"] in in_use], trace.load_prices()):
        add("save", name, "model: it only read files or pages; about $%.2f less on %s in this range" % (usd, alias),
            "try model: %s and compare the results before keeping it" % alias, usd)
    items.sort(key=lambda i: (ORDER.index(i["group"]), -i["weight"]))
    return {"items": items, "agents": len(agents), "runs": len(runs), "sessions": len(sessions)}


def render(r):
    lines = ["Checked %(agents)d agent file(s) and %(runs)d run(s) in %(sessions)d session(s)." % r]
    if not r["agents"]:
        lines.append("No agent files found. Run this inside a project that has them, or pass --dirs.")
    elif not r["items"]:
        lines.append("Nothing to fix.")
    for n, i in enumerate(r["items"], 1):
        lines.append("%2d. %-8s %s: %s\n    fix: %s" % (n, i["group"].upper(), i["agent"], i["what"], i["fix"]))
    if any(i["group"] == "save" for i in r["items"]):
        lines.append("\nSavings are estimates from list prices; subscription plans are not billed per token.")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check all your agents and list fixes, worst first (read-only).")
    ap.add_argument("--root", default=os.path.join(os.path.expanduser("~"), ".claude", "projects"))
    ap.add_argument("--since", type=trace.since_arg, default="30d", help="e.g. 30d, 12h, 2026-11-01; 'all' for everything")
    ap.add_argument("--project", help="only project folders whose name contains this text")
    ap.add_argument("--dirs", nargs="+", help="agents folders to check (default: project and user agents folders)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    r = checkup(args.root, args.since, args.project, [("custom", d) for d in args.dirs] if args.dirs else None)
    print(json.dumps(r, indent=2) if args.json else render(r))
    return 1 if any(i["group"] == "broken" for i in r["items"]) else 0


if __name__ == "__main__":
    sys.exit(main())
