# Prior art (searched 2026-12-11)

Searched: web search for subagent doctor/debug/lint/trace/observability tools,
skills.sh, Smithery, tessl, and the official plugin directory listings that
surfaced in search. No results from agensi.io or claudskills.com.

## Closest tools

| tool | covers | gap |
|---|---|---|
| `claude plugin validate` (built in) | plugin and marketplace manifests | Refuses a bare `.claude/agents` folder ("No manifest found"), though community guides recommend it for this. No routing advice, no usage data. |
| `/doctor`, `--debug-file` (built in) | debug log shows load errors | Manual grep; no fix text; no delegation view. |
| subagent-tax (single-file script) | subagent token spend from local transcripts, list-price dollars | Cost only. No load diagnosis, no delegation misses. |
| ccusage | session cost, counts subagent files in parent totals | No per-subagent-type breakdown. |
| jbabin91/skill-validator (Smithery) | validates skills, commands, agents, hooks, plugins against specs | Schema check only; no routing or transcript analysis. |
| skill-linter, skill-validator, claude-skill-lint, SkillCheck | SKILL.md frontmatter and structure | Skills, not subagents. |
| Blog guides (several) | lists of causes: malformed YAML, missing description, restart needed | Prose, not a tool. |

## Differentiation

None combines the three questions subagent-doctor answers in one place:

1. Does it load? Lint tuned to what Claude Code actually skips, checked
   against transcripts: the "Available agent types" list in a real session is
   ground truth.
2. Why wasn't it used? Description-to-request matching against competing
   agents, with a rewritten description and the explicit-invocation fallback.
3. What does it cost? Per-subagent-type runs, status, tokens deduped by
   message id, tools, time, estimated cost, plus delegation misses.

No strong existing tool, so the plan continued.
