"""Explain why Claude did not delegate to a custom agent. Read-only, stdlib only.

Usage: why_not.py --agent NAME [--prompt "what you asked"] [--session ID] [--root DIR] [--dirs DIR ...] [--json]
Order: 1) does the file load (lint errors)? 2) does a deny rule block it? 3) did a session list it as available?
4) was it ever launched? 5) how well does the description match the prompt, versus the other agents?
Routing is decided by the model: scores here are likelihood hints, not guarantees.
"""
import argparse
import difflib
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lint_agents as lint  # noqa: E402
import trace_agents as trace  # noqa: E402
from redact import redact  # noqa: E402

SMALL_TASK_WORDS = 25


def find_agent(agents, name):
    exact = [a for a in agents if a["name"] == name]
    if exact:
        return sorted(exact, key=lambda a: a["rank"]), []
    by_file = [a for a in agents if os.path.splitext(os.path.basename(a["path"]))[0] == name or
               (a["name"] or "").endswith(":" + name)]
    if by_file:
        return sorted(by_file, key=lambda a: a["rank"]), []
    names = sorted({a["name"] for a in agents if a["name"]})
    return [], difflib.get_close_matches(name, names, n=3, cutoff=0.5)


def session_path(root, sid):
    hits = glob.glob(os.path.join(root, "*", sid + ".jsonl")) or glob.glob(os.path.join(root, "*", sid + "*.jsonl"))
    return hits[0] if hits else None


def rank(prompt, target, agents):
    prompt = redact(prompt)  # before words() lowercases secrets past the patterns
    keys = " ".join(re.findall(r"([\w.-]+)[\"']?\s*[:=]\s*[\"']?\[REDACTED\]", prompt))  # e.g. "password" in password=...
    pw = lint.words(prompt) - lint.words(keys) - {"redact"}
    scored = sorted(((round(lint.similarity(pw, lint.words(a["description"])), 3), a["name"])
                     for a in agents if a["name"] and a["description"]), reverse=True)
    mine = next((s for s, n in scored if n == target["name"]), 0.0)
    place = 1 + sum(1 for s, n in scored if s > mine and n != target["name"])
    dw = lint.words(target["description"])
    missing = [w for w in sorted(pw - dw, key=lambda w: -len(w))][:8]
    return {"prompt": " ".join(prompt.split())[:200], "score": mine, "place": place, "of": len(scored),
            "competitors": [{"name": n, "score": s} for s, n in scored if n != target["name"]][:3],
            "missing_words": missing, "small_task": len(prompt.split()) < SMALL_TASK_WORDS}


def suggest(desc, missing):
    base = desc.strip().rstrip(".")
    lead = "" if lint.TRIGGER.search(desc) else "Use proactively when the user asks to "
    extra = ", ".join(missing[:5])
    if lead:
        return "%s%s. %s." % (lead, extra or "<concrete task>", base)
    return "%s. Also use for: %s." % (base, extra) if extra else base + "."


def diagnose(name, prompt=None, session=None, root=None, dirs=None):
    root = root or os.path.join(os.path.expanduser("~"), ".claude", "projects")
    s = None
    if session:
        path = session_path(root, session)
        if not path:
            return {"verdict": "error", "reason": "no transcript for session %r under %s" % (session, root)}
        s = trace.load_session(path)
        s["path"] = path
    cwd = s["cwd"] if s and s.get("cwd") else None
    here = (cwd or os.getcwd()) if dirs is None else None
    if dirs is None:
        dirs = lint.default_dirs(cwd, plugins=True)
    dirs = [(sc, d) for sc, d in dirs if os.path.isdir(d)]
    agents, results = lint.lint(dirs, here)
    broken = {r["path"] for r in results if lint.is_skipped(r["findings"])}
    matches, close = find_agent(agents, name)
    out = {"agent": name, "dirs": [d for _, d in dirs], "hint": "Routing is model-driven; scores are hints, not guarantees."}
    matches.sort(key=lambda a: a["path"] in broken)  # a skipped file overrides nothing
    stray = next((r for r in results[len(agents):] if r["name"] == name), None)
    if stray and not matches:
        out.update(verdict="not-loading", file=stray["path"], scope=stray["scope"], reason="the file is never read", fix=[
            "%s: %s -> %s" % (f["rule"], f["msg"], f["fix"]) for f in stray["findings"]])
        return out
    if not matches:
        out.update(verdict="not-found", reason="no agent file in these folders has name: %s" % name, did_you_mean=close)
        return out
    target = matches[0]
    out["file"], out["scope"] = target["path"], target["scope"]
    if len(matches) > 1:
        out["note"] = "%d files define this name; the %s one wins: %s" % (len(matches), target["scope"], target["path"])
        skipped = [a["path"] for a in matches[1:] if a["path"] in broken]
        if skipped and target["path"] not in broken:
            out["note"] += "; skipped because of errors: " + ", ".join(skipped)
    findings = next(r["findings"] for r in results if r["path"] == target["path"])
    errors = [f for f in findings if f["sev"] == "error"]
    out["lint"] = findings
    if errors:
        out.update(verdict="not-loading", reason="the file has errors that stop it loading", fix=[
            "%s: %s -> %s" % (f["rule"], f["msg"], f["fix"]) for f in errors])
        return out
    blocked = lint.denied_by(target["name"], cwd)
    if blocked:
        out.update(verdict="blocked", reason="the deny rule %s in %s stops Claude from starting it" % blocked,
                   fix=["Remove %s from permissions.deny in %s if you want this agent back" % blocked])
        return out
    if lint.budget_note(agents):
        out["budget"] = lint.budget_note(agents)

    sessions = [s] if s else [dict(trace.load_session(p, proj), path=p)
                              for proj, p in trace.session_files(root, since=trace.parse_since("90d"))]
    launches = [c for x in sessions for c in x["calls"].values()
                if lint.could_use(target, c["cwd"]) and (c["type"] == target["name"] or c["type"].endswith(":" + name))]
    listed = [x for x in sessions if x.get("loaded") is not None]
    out["launched"] = len(launches)
    if s and s.get("loaded") is not None and not trace.is_listed(target["name"], s["loaded"]):
        out["loaded_in_session"] = False
    elif s and s.get("loaded") is not None:
        out["loaded_in_session"] = True

    prompts = [prompt] if prompt else [p["text"] for p in (s["prompts"] if s else []) if not p["agents"]][:5]
    out["prompts"] = [rank(p, target, agents) for p in prompts]
    weak = [r for r in out["prompts"] if r["place"] > 1 or r["score"] < 0.15]
    if out.get("loaded_in_session") is False:
        out.update(verdict="not-listed", reason="the session's list of available agents did not include it. The file "
                   "lints clean, so it was probably created after the session started, sits in a folder that "
                   "session did not read, or is overridden; restart the session in that project.")
    elif not launches and not prompts:
        out.update(verdict="never-chosen", reason="loads cleanly but was never launched in the last 90 days")
    elif weak:
        out.update(verdict="weak-match", reason="its description matches the request less than other agents do, "
                   "or barely at all")
    else:
        out.update(verdict="matched-but-skipped", reason="description matches well; Claude chose to do the work "
                   "itself, which is common for small or conversational tasks")
    fixes = []
    if weak or out["verdict"] == "never-chosen" or not lint.TRIGGER.search(target["description"]):
        missing = weak[0]["missing_words"] if weak else []
        fixes.append("Rewrite the description (shown, not applied): " + suggest(redact(target["description"]), missing))
    if any(r["small_task"] for r in out["prompts"]):
        fixes.append("Short requests are often answered in the main session. Name the agent: "
                     "@agent-%s <your request>" % target["name"])
    elif out["verdict"] == "matched-but-skipped" or not fixes:
        fixes.append("Name it in the request: @agent-%s <your request>, or 'use the %s agent to ...'"
                     % (target["name"], target["name"]))
    out["fix"] = fixes
    return out


def render(r):
    lines = ["Agent: %s" % r["agent"], "Verdict: %s: %s" % (r["verdict"], r.get("reason", ""))]
    if r.get("did_you_mean"):
        lines.append("Did you mean: " + ", ".join(r["did_you_mean"]))
    if r.get("file"):
        lines.append("File: %s (%s)" % (r["file"], r["scope"]))
    if r.get("note"):
        lines.append("Note: " + r["note"])
    if "launched" in r:
        lines.append("Launched in transcripts: %d time(s)" % r["launched"])
    if "loaded_in_session" in r:
        lines.append("Listed as available in that session: %s" % ("yes" if r["loaded_in_session"] else "no"))
    for p in r.get("prompts", []):
        comp = ", ".join("%s %.2f" % (c["name"], c["score"]) for c in p["competitors"])
        lines.append("Prompt: \"%s\"\n  match %.2f, place %d of %d; competitors: %s" % (
            p["prompt"][:100], p["score"], p["place"], p["of"], comp or "none"))
        if p["missing_words"]:
            lines.append("  words in the request but not the description: " + ", ".join(p["missing_words"]))
    if r.get("budget"):
        lines.append(r["budget"])
    for f in r.get("fix", []):
        lines.append("Fix: " + f)
    lines.append(r.get("hint", ""))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Explain why an agent was not used (read-only).")
    ap.add_argument("--agent", required=True)
    ap.add_argument("--prompt", help="the request you expected it to handle")
    ap.add_argument("--session", help="session id (transcript file name without .jsonl)")
    ap.add_argument("--root", default=os.path.join(os.path.expanduser("~"), ".claude", "projects"))
    ap.add_argument("--dirs", nargs="+", help="agents folders (default: project, user and plugin agents)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    dirs = [("custom", d) for d in args.dirs] if args.dirs else None
    r = diagnose(args.agent, args.prompt, args.session, args.root, dirs)
    print(redact(json.dumps(r, indent=2, default=str) if args.json else render(r)))
    return {"not-loading": 1, "not-found": 2, "error": 2}.get(r["verdict"], 0)


if __name__ == "__main__":
    sys.exit(main())
