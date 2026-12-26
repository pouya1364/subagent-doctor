"""Per-subagent delegations, failures, tool use, tokens and estimated cost from local Claude Code transcripts.

Usage: trace_agents.py [--root DIR] [--since 30d] [--project TEXT] [--agent NAME] [--json]
Read-only, stdlib only; the script sends nothing. Format notes: references/transcript-format.md.
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lint_agents  # noqa: E402
import problems  # noqa: E402
from redact import redact  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PRICES = os.path.join(HERE, "..", "plugin", "skills", "subagent-doctor", "references", "prices.json")
NOT_PROMPT = ("<command-", "<local-command", "[Request interrupted", "<task-notification>", "Base directory for this skill")
WRAPPERS = re.compile(r"<(system-reminder|ide_[a-z_]+|browser_instruction)\b.*?</\1>", re.S)
MAX_PROBLEMS = 20
IDLE_S = 600  # a longer silence is a sleeping laptop or an unanswered prompt, not work
LONG_PROMPT = 100000  # some models charge more per token above this prompt size
LONG = "@long"
AGENT_LIST = "Available agent types for the Agent tool:"


NUM = (int, float)
TYPES = {"message": dict, "origin": dict, "usage": dict, "cache_creation": dict, "attachment": dict, "timestamp": str,
         "cwd": str, "id": str, "uuid": str, "tool_use_id": str, "name": str, "model": str, "text": str, "resolvedModel": str,
         "toolsUsed": list, "totalTokens": NUM, "totalDurationMs": NUM, "input_tokens": NUM, "output_tokens": NUM,
         "cache_creation_input_tokens": NUM, "cache_read_input_tokens": NUM, "ephemeral_1h_input_tokens": NUM,
         "agentType": str, "description": str, "toolUseId": str, "subagent_type": str, "prompt": str}


def _clean(o):
    """Drop fields of an unexpected type: the format is undocumented, and a change must not stop the report."""
    if not isinstance(o, dict):
        return {}
    o = {k: v for k, v in o.items() if k not in TYPES or isinstance(v, TYPES[k])}
    for k in ("message", "usage", "cache_creation"):
        if k in o:
            o[k] = _clean(o[k])
    if isinstance(o.get("content"), list):
        o["content"] = [_clean(b) for b in o["content"] if isinstance(b, dict)]
    if isinstance(o.get("toolUseResult"), dict):
        o["toolUseResult"] = _clean(o["toolUseResult"])
    if o.get("type") == "tool_use" and o.get("name") in ("Agent", "Task"):
        o["input"] = _clean(o.get("input"))
    return o


def iter_jsonl(path):
    """Yield dicts; skip blank, broken or non-object lines. Never raises on content."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield _clean(d)
    except OSError:
        return


def parse_since(s):
    """'30d', '12h', '2026-11-01' -> aware datetime or None."""
    if not s:
        return None
    m = re.fullmatch(r"(\d+)([dh])", s)
    now = dt.datetime.now(dt.timezone.utc)
    if m:
        n = int(m.group(1))
        return now - (dt.timedelta(days=n) if m.group(2) == "d" else dt.timedelta(hours=n))
    return parse_ts(s if "T" in s else s + "T00:00:00Z")


def since_arg(s):
    """The --since option: a mistyped range must not quietly mean everything."""
    if s == "all":
        return None
    d = parse_since(s)
    if not d:
        raise argparse.ArgumentTypeError("%r is not a range; use 30d, 12h, 2026-11-01 or all" % s)
    return d


def parse_ts(s):
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def session_files(root, project=None, since=None):
    """Main-session transcripts directly inside each project folder."""
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        proj = os.path.basename(os.path.dirname(path))
        if project and project.lower() not in proj.lower():
            continue
        if since and dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc) < since:
            continue
        yield proj, path


def _blocks(d):
    c = (d.get("message") or {}).get("content")
    return c if isinstance(c, list) else ([{"type": "text", "text": c}] if isinstance(c, str) else [])


def prompt_text(d):
    """Text the user typed on this line, or None if it is not a human prompt."""
    if d.get("type") != "user" or d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
        return None
    kind = (d.get("origin") or {}).get("kind")
    if kind not in (None, "human") or (kind is None and d.get("promptSource") == "sdk"):
        return None
    parts = [b.get("text", "") for b in _blocks(d) if isinstance(b, dict) and b.get("type") == "text"]
    if not parts or any(b.get("type") == "tool_result" for b in _blocks(d) if isinstance(b, dict)):
        return None
    text = WRAPPERS.sub("", "\n".join(parts)).strip()
    if not text or text.startswith(NOT_PROMPT):
        return None
    return text


def usage_of(u):
    u = u if isinstance(u, dict) else {}
    cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
    cw1h = cc.get("ephemeral_1h_input_tokens") or 0
    cw = u.get("cache_creation_input_tokens") or 0
    return Counter({"input": u.get("input_tokens") or 0, "output": u.get("output_tokens") or 0,
                    "cache_write_5m": max(cw - cw1h, 0), "cache_write_1h": cw1h,
                    "cache_read": u.get("cache_read_input_tokens") or 0})


def _text(content):
    """Plain text of a tool_result's content (string or list of blocks)."""
    if isinstance(content, str):
        return content
    return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict)) if isinstance(content, list) else ""


def loaded_agents(lines):
    """Names of the agents the session had at its end, or None if none were recorded."""
    found, listed = None, None
    for d in lines:
        a = d.get("attachment") or {}
        if a.get("type") == "agent_listing_delta":  # a full list first, then only what changed
            add, gone = ({str(n) for n in a.get(k) or []} if isinstance(a.get(k), list) else set() for k in ("addedTypes", "removedTypes"))
            found = (set() if a.get("isInitial") or found is None else found) - gone | add
        elif d.get("isMeta"):  # older transcripts; other lines may only quote such a list
            for s in _strings(d):
                if AGENT_LIST in s:
                    block = s.split(AGENT_LIST, 1)[1].split("\n\n", 1)[0]
                    listed = set(re.findall(r"^- (\S[^\n]*?): ", block, re.M)) or listed
    return listed if found is None else found


def is_listed(name, loaded):
    """Plugin agents are listed as plugin:folder:name when they sit in a subfolder."""
    parts = name.split(":")
    return name in loaded or len(parts) > 1 and any(
        (n.split(":")[0], n.split(":")[-1]) == (parts[0], parts[-1]) for n in loaded)


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


def load_session(path, project=""):
    """-> dict(calls, prompts, cwd, loaded). calls: one per Agent/Task tool_use in the main session."""
    calls, results, notes, prompts, cwd = {}, {}, {}, [], None
    turn, turn_tools = -1, Counter()
    lines = list(iter_jsonl(path))
    for d in lines:
        cwd = cwd or d.get("cwd")
        if d.get("isSidechain"):
            continue
        p = prompt_text(d)
        if p is not None:
            turn += 1
            prompts.append({"text": p, "ts": d.get("timestamp"), "turn": turn, "agents": set()})
            continue
        for b in _blocks(d):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                turn_tools[turn] += 1
                if b.get("name") in ("Agent", "Task"):
                    i = b.get("input") if isinstance(b.get("input"), dict) else {}
                    kind = i.get("subagent_type") or "general-purpose"
                    calls[b.get("id")] = {"id": b.get("id"), "type": kind, "description": i.get("description") or "",
                                          "prompt": i.get("prompt") or "", "ts": d.get("timestamp"), "turn": turn,
                                          "cwd": cwd, "session": os.path.basename(path)[:-6], "project": project}
                    if prompts:
                        prompts[-1]["agents"].add(kind)
            elif b.get("type") == "tool_result":
                results[b.get("tool_use_id")] = (bool(b.get("is_error")), d.get("toolUseResult"), _text(b.get("content")))
            elif b.get("type") == "text" and "<task-notification>" in (b.get("text") or ""):
                _notes(b["text"], notes)
        c = (d.get("message") or {}).get("content")
        if isinstance(c, str) and "<task-notification>" in c:
            _notes(c, notes)
    for p in prompts:
        p["tools"] = turn_tools[p["turn"]]
    for cid, call in calls.items():
        is_err, tur, text = results.get(cid, (False, None, ""))
        call["is_error"], call["result"] = is_err, tur if isinstance(tur, dict) else {}
        call["notified"], note = notes.get(cid, (None, ""))
        call["result_text"] = note or text
    return {"calls": calls, "prompts": prompts, "cwd": cwd, "loaded": loaded_agents(lines)}


def _notes(text, notes):
    for m in re.finditer(r"<task-notification>(.*?)</task-notification>", text, re.S):
        tid = re.search(r"<tool-use-id>(.*?)</tool-use-id>", m.group(1))
        st = re.search(r"<status>(.*?)</status>", m.group(1))
        if tid and st:
            notes[tid.group(1).strip()] = (st.group(1).strip(), _note_body(m.group(1)))


def _note_body(text):
    """The summary and result of a notification, without its tags."""
    parts = re.findall(r"<(summary|result|note)>(.*?)</\1>", text, re.S)
    return "\n".join(p[1].strip() for p in parts)


def load_subagent(path):
    """Summary of one subagents/agent-<id>.jsonl (+ .meta.json). Tokens deduped by message id."""
    meta = {}
    try:
        with open(path[:-6] + ".meta.json", encoding="utf-8") as fh:
            meta = _clean(json.load(fh))
    except (OSError, ValueError):
        pass
    seen, tokens, by_model, tools, ts, model = set(), Counter(), defaultdict(Counter), Counter(), [], None
    uses, errors, prompt, api_error, final, final_id, handback = {}, [], "", None, "", None, ""
    for d in iter_jsonl(path):
        if d.get("timestamp"):
            ts.append(d["timestamp"])
        blocks = [b for b in _blocks(d) if isinstance(b, dict)]
        if d.get("type") == "user":
            if not prompt:
                prompt = "\n".join(b.get("text") or "" for b in blocks if b.get("type") == "text")
            pd = d.get("permissionDecision")
            rejected = isinstance(pd, dict) and pd.get("decision") == "reject"
            for b in blocks:
                if b.get("type") == "tool_result" and (b.get("is_error") or rejected):
                    errors.append(uses.get(b.get("tool_use_id"), ("?", "")) + (_text(b.get("content")), rejected))
        if d.get("type") != "assistant":
            continue
        m = d.get("message") or {}
        if d.get("isApiErrorMessage"):  # written by Claude Code, not the model
            api_error = _text(m.get("content")) or str(d.get("error") or "unknown")
            continue
        api_error = None  # a later answer means the run recovered
        model = m.get("model") or model
        if m.get("id") != final_id:  # keep only the last response's text; one response spans several lines
            final, final_id = "", m.get("id")
        for b in blocks:
            if b.get("type") == "text":
                final += b.get("text") or ""
            elif b.get("type") == "tool_use":
                tools[b.get("name") or "?"] += 1
                i = b.get("input") if isinstance(b.get("input"), dict) else {}
                uses[b.get("id")] = (b.get("name") or "?", json.dumps(i, sort_keys=True))
                if b.get("name") == "SubagentHandback":
                    handback = str(i.get("message") or "")
        key = m.get("id") or d.get("uuid")
        if key in seen:
            continue
        seen.add(key)
        u = usage_of(m.get("usage"))
        tokens.update(u)
        size = u["input"] + u["cache_write_5m"] + u["cache_write_1h"] + u["cache_read"]
        by_model[(model or meta.get("model") or "?") + (LONG if size > LONG_PROMPT else "")].update(u)
    times = sorted(t for t in map(parse_ts, ts) if t)
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    return {"agentId": os.path.basename(path)[6:-6], "meta": meta, "tokens": tokens, "by_model": by_model,
            "tools": tools, "start": ts[0] if ts else None,
            "duration_s": sum(g for g in gaps if g <= IDLE_S) if times else None,
            "model": model or meta.get("model"), "errors": errors, "prompt": prompt, "api_error": api_error,
            "final": handback or final}


def load_prices(path=PRICES):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh).get("models", {})
    except (OSError, ValueError):
        return {}


def cost(by_model, prices):
    """USD estimate. Longest matching model-id prefix wins; unknown models cost None."""
    total, known = 0.0, False
    for model, t in by_model.items():
        key = max((k for k in prices if str(model).startswith(k)), key=len, default=None)
        if not key:
            continue
        known, p = True, prices[key]
        if str(model).endswith(LONG):
            p = p.get("over_100k", p)
        total += sum(t[k] * p.get(k, 0) for k in t) / 1e6
    return round(total, 4) if known else None


def status(call):
    r = call.get("result") or {}
    st = str(r.get("status") or "")
    if call.get("is_error") or st in ("failed", "error", "killed", "cancelled"):
        return "error"
    if st == "completed":
        return "ok"
    n = call.get("notified")
    if n:
        return "ok" if n == "completed" else "error"
    return "unknown"


def collect(root, since=None, project=None, agent=None):
    """-> (runs, sessions). One run per subagent launch found."""
    prices, runs, sessions = load_prices(), [], []
    for proj, path in session_files(root, project, since):
        s = load_session(path, proj)
        s["path"], s["project"] = path, proj
        if since:  # a long session can start before the range
            s["prompts"] = [p for p in s["prompts"] if (parse_ts(p["ts"]) or since) >= since]
        sessions.append(s)
        subs = {}
        for sp in glob.glob(os.path.join(path[:-6], "subagents", "agent-*.jsonl")):
            sub = load_subagent(sp)
            subs[sub["meta"].get("toolUseId") or sub["agentId"]] = sub
        by_agent_id = {v["agentId"]: v for v in subs.values()}
        for cid, call in s["calls"].items():
            sub = subs.pop(cid, None) or by_agent_id.get(str(call["result"].get("agentId")))
            if sub:
                subs.pop(sub["meta"].get("toolUseId") or sub["agentId"], None)
            runs.append(_run(call, sub, prices))
        for sub in subs.values():  # nested launches: their Agent call lives in another subagent's file
            m = sub["meta"]
            runs.append(_run({"type": m.get("agentType") or "?", "description": m.get("description") or "",
                              "ts": sub["start"], "cwd": s["cwd"], "session": os.path.basename(path)[:-6], "project": proj,
                              "notified": "completed" if m.get("finished") else None, "result": {}}, sub, prices))
    if since:
        runs = [r for r in runs if (parse_ts(r["ts"]) or since) >= since]
    if agent:
        runs = [r for r in runs if r["type"] == agent or r["type"].endswith(":" + agent)]
    return runs, sessions


def _run(call, sub, prices):
    r = call.get("result") or {}
    if sub:
        tokens, by_model, tools, dur = sub["tokens"], sub["by_model"], sub["tools"], sub["duration_s"]
        model = sub["model"]
        if status(call) == "unknown" and sub["meta"].get("finished"):
            call = dict(call, notified="completed")
    else:  # older transcripts: only the summary on the tool result
        model = r.get("resolvedModel")
        tokens = usage_of(r.get("usage"))
        if not sum(tokens.values()) and r.get("totalTokens"):
            tokens = Counter({"input": r["totalTokens"]})
        by_model = {model or "?": tokens}
        tools = Counter({t: 1 for t in (r.get("toolsUsed") or []) if isinstance(t, str)})
        dur = (r.get("totalDurationMs") or 0) / 1000 or None
    st = status(call)
    return {"type": call.get("type") or "?", "description": redact(call.get("description") or "")[:120],
            "ts": call.get("ts"), "session": call.get("session"), "project": call.get("project"), "cwd": call.get("cwd"),
            "status": st, "model": model, "problems": problems.find(call.get("result_text"), st, sub, call.get("prompt")),
            "by_model": {k: dict(v) for k, v in by_model.items()}, "tokens": dict(tokens),
            "total_tokens": sum(tokens.values()), "tools": dict(tools), "duration_s": dur,
            "cost_usd": cost(by_model, prices)}


def summarize(runs):
    out = {}
    for r in runs:
        a = out.setdefault(r["type"], {"runs": 0, "ok": 0, "error": 0, "unknown": 0, "tokens": Counter(),
                                       "tools": Counter(), "duration_s": 0.0, "cost_usd": 0.0, "cost_known": True, "all": [], "problems": []})
        a["runs"] += 1
        a[r["status"]] += 1
        a["tokens"].update(r["tokens"])
        a["tools"].update(r["tools"])
        a["duration_s"] += r["duration_s"] or 0
        if r["cost_usd"] is None:
            a["cost_known"] = False
        else:
            a["cost_usd"] += r["cost_usd"]
        a["all"].append(r)
        a["problems"] += [dict(x, run=r["description"], session=r["session"], ts=r["ts"]) for x in r["problems"]]
    for a in out.values():
        a["total_tokens"] = sum(a["tokens"].values())
        a["avg_tokens"] = a["total_tokens"] // max(a["runs"], 1)
        a["cost_usd"] = round(a["cost_usd"], 2)
        a["top"] = sorted(a.pop("all"), key=lambda r: (r["cost_usd"] or 0, r["total_tokens"]), reverse=True)[:3]
        a["tokens"], a["tools"] = dict(a["tokens"]), dict(a["tools"].most_common())
    return out


def misses(sessions, threshold=0.2, min_shared=3, agent=None):
    """Prompts where the main session used tools, no agent was launched, and a defined agent's description matches."""
    out, cache = defaultdict(list), {}
    for s in sessions:
        cwd = s.get("cwd")
        if cwd not in cache:
            dirs = [(sc, d) for sc, d in lint_agents.default_dirs(cwd) if os.path.isdir(d)] if cwd else []
            cache[cwd] = [(a["name"], lint_agents.words(a["description"]))
                          for a in lint_agents.load(dirs) if a["name"] and a["description"]]
        for p in s["prompts"]:
            if p["agents"] or not p["tools"]:
                continue
            pw = lint_agents.words(p["text"])
            for name, dw in cache[cwd]:
                if agent and name != agent:
                    continue
                if len(pw & dw) >= min_shared and lint_agents.similarity(pw, dw) >= threshold:
                    out[name].append({"session": os.path.basename(s["path"])[:-6], "ts": p["ts"],
                                      "score": round(lint_agents.similarity(pw, dw), 2),
                                      "prompt": redact(" ".join(p["text"].split()))[:140]})
    return {k: sorted(v, key=lambda x: -x["score"]) for k, v in out.items()}


def fmt_n(n):
    return "%.1fM" % (n / 1e6) if n >= 1e6 else "%.1fk" % (n / 1e3) if n >= 1e3 else str(int(n))


def render(summary, missed, n_sessions):
    if not summary:
        lines = ["No subagent runs found in %d session(s) for this range." % n_sessions]
    else:
        lines = ["| subagent | runs | ok | error | unknown | total tokens | avg tokens | in / out / cache w / cache r | "
                 "time | est. cost | top tools |", "|" + "---|" * 11]
        for name, a in sorted(summary.items(), key=lambda kv: -kv[1]["total_tokens"]):
            t = a["tokens"]
            cw = t.get("cache_write_5m", 0) + t.get("cache_write_1h", 0)
            c = ("$%.2f" % a["cost_usd"]) + ("" if a["cost_known"] else "+?")
            tools = ", ".join("%s %d" % kv for kv in list(a["tools"].items())[:4])
            lines.append("| %s | %d | %d | %d | %d | %s | %s | %s / %s / %s / %s | %dm | %s | %s |" % (
                name, a["runs"], a["ok"], a["error"], a["unknown"], fmt_n(a["total_tokens"]), fmt_n(a["avg_tokens"]),
                fmt_n(t.get("input", 0)), fmt_n(t.get("output", 0)), fmt_n(cw), fmt_n(t.get("cache_read", 0)),
                a["duration_s"] // 60, c, tools))
        lines.append("\nMost expensive runs:")
        for name, a in summary.items():
            for r in a["top"]:
                lines.append("- %s: %s tokens, %s, %s (%s)" % (name, fmt_n(r["total_tokens"]),
                             "$%.2f" % r["cost_usd"] if r["cost_usd"] is not None else "cost unknown",
                             r["description"] or "(no description)", (r["ts"] or "")[:10]))
        lines.append("\nCost is an estimate from references/prices.json (list prices; edit to match your plan). "
                     "Subscription plans are not billed per token.")
    bad = [(name, x) for name, a in summary.items() for x in a["problems"]]
    if bad:
        bad.sort(key=lambda nx: ["error", "warn", "info"].index(nx[1]["sev"]))
        lines.append("\nRuns that went wrong:")
        for name, x in bad[:MAX_PROBLEMS]:
            lines.append("- %-5s %s %s: %s, in \"%s\" (%s)\n  fix: %s" % (x["sev"].upper(), name, x["rule"], x["msg"],
                         x["run"] or "no description", (x["ts"] or "")[:10], x["fix"]))
        if len(bad) > MAX_PROBLEMS:
            lines.append("- and %d more; narrow with --agent, or use --json" % (len(bad) - MAX_PROBLEMS))
    if missed:
        lines.append("\nDelegation misses (main session did the work; an agent's description matched):")
        for name, xs in sorted(missed.items(), key=lambda kv: -len(kv[1])):
            lines.append("- %s: %d prompt(s), e.g. \"%s\"" % (name, len(xs), xs[0]["prompt"]))
        lines.append("Matches are word overlap, a hint not a verdict.")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Report subagent usage from local transcripts (read-only).")
    ap.add_argument("--root", default=os.path.join(os.path.expanduser("~"), ".claude", "projects"))
    ap.add_argument("--since", type=since_arg, default="30d", help="e.g. 30d, 12h, 2026-11-01; 'all' for everything")
    ap.add_argument("--project", help="only project folders whose name contains this text")
    ap.add_argument("--agent", help="only this subagent type")
    ap.add_argument("--threshold", type=float, default=0.2, help="description match needed to count a miss")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.root):
        print("No transcripts folder at %s." % args.root, file=sys.stderr)
        return 2
    runs, sessions = collect(args.root, args.since, args.project, args.agent)
    summary = summarize(runs)
    missed = misses(sessions, args.threshold, agent=args.agent)
    if args.json:
        print(json.dumps({"sessions": len(sessions), "agents": summary, "misses": missed}, indent=2, default=str))
    else:
        print(render(summary, missed, len(sessions)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
