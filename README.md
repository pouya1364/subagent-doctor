# subagent-doctor

A Claude Code plugin for custom subagents. It answers four questions:

1. **Why isn't my agent loading?** It lints the files in `.claude/agents/` and
   `~/.claude/agents/` for the problems that make Claude Code skip a file:
   a blank line above `---`, a missing `description`, broken YAML, a bad name,
   duplicate names, or tools that don't exist.
2. **Why didn't Claude use it?** It compares your request with the agent's
   description and with the descriptions of competing agents. It checks the
   session's own list of available agents and suggests a better description.
3. **Why did a run go wrong?** It finds runs that hit their turn limit, were
   cut off by an API error, lacked a tool, were denied, kept repeating a
   failing call or returned an empty report, and says what to change.
4. **What do my agents cost?** For each subagent type it reports runs,
   success/error, tokens, tool calls, time, estimated cost, the most expensive
   runs, and requests Claude handled itself that an agent's description
   matched. It also points out savings: a cheaper model, unused agents, heavy
   preloaded skills.

Or ask for a checkup of all your agents: one ranked list of fixes.

The plugin (`plugin/`) is instructions only: Claude does the checks with its
own Read, Glob and Grep tools. Read-only: it shows fixes and changes no files.

## Privacy

Nothing goes to the publisher. What Claude reads, which can include your
prompts and agent descriptions, enters your normal Claude Code conversation
like any file it reads. Claude is told to write `[REDACTED]` instead of
quoting secrets. Details: [PRIVACY.md](plugin/PRIVACY.md).

## Install

```
/plugin marketplace add pouya1364/subagent-doctor
/plugin install subagent-doctor@subagent-doctor
```

Then ask Claude: "my subagent isn't showing up", "why didn't Claude use my
reviewer agent", "why did my agent stop early", "check all my agents", or
"which subagents do I use and what do they cost".

Wrong diagnosis? [Open an issue](https://github.com/pouya1364/subagent-doctor/issues/new/choose).

## Command-line version

`cli/` holds a standalone version of the same checks as Python scripts
(3.9+, standard library only). It is not part of the plugin; clone the repo
to use it. It also finds agents blocked by a deny rule in your settings, gives
exact token totals over any number of runs, and redacts secrets in its output.

```
python3 cli/checkup.py [--since 30d] [--project TEXT] [--dirs DIR ...] [--json]
python3 cli/lint_agents.py [--dirs DIR ...] [--plugins] [--json]
python3 cli/why_not.py --agent NAME [--prompt "..."] [--session ID]
python3 cli/trace_agents.py [--since 30d] [--project TEXT] [--agent NAME] [--json]
```

## Sample output (CLI)

From the synthetic test fixtures in `tests/fixtures/`:

```
$ lint_agents.py --dirs tests/fixtures/agents/bad tests/fixtures/agents/good
ERROR  blank-above.md (custom) blank-above:2: 1 blank line(s) above the opening ---
       fix: delete the blank lines so --- is the very first line
WARN   colon-desc (custom) yaml-colon:3: description has an unquoted ': ', which strict YAML rejects (Claude Code 2.1 recovers; other tools may not)
       fix: wrap the whole value in double quotes
OK     code-reviewer (custom)

$ why_not.py --agent test-runner --prompt "fix the flaky login test"
Verdict: matched-but-skipped: description matches well; Claude chose to do the work itself, ...
Prompt: "fix the flaky login test"
  match 0.28, place 1 of 2; competitors: code-reviewer 0.14
Fix: Short requests are often answered in the main session. Name the agent: @agent-test-runner <your request>

$ trace_agents.py --root tests/fixtures/transcripts --since all
| subagent        | runs | ok | error | total tokens | time | est. cost | top tools      |
| code-reviewer   | 2    | 1  | 1     | 12.2k        | 2m   | $0.01+?   | Read 2, Grep 1 |
| general-purpose | 1    | 1  | 0     | 1.0k         | 0m   | $0.00     | WebFetch 1     |
| test-runner     | 1    | 1  | 0     | 10           | 0m   | $0.00     |                |
```

## Limitations

- **Routing is probabilistic.** Claude decides when to delegate. The match
  scores are word overlap, a hint and not a prediction.
- **The transcript format is undocumented** and can change in any release.
  The parser skips what it does not recognize; if numbers look wrong, check
  `plugin/skills/subagent-doctor/references/transcript-format.md`.
- **Cost is an estimate** from API list prices in
  `plugin/skills/subagent-doctor/references/prices.json`. Edit that file for your rates.
  Subscription plans are not billed per token.
- Run time leaves out silences over 10 minutes (sleep, unanswered prompts).
- Failure detection matches messages written by Claude Code 2.1; a reworded
  message is missed. A cheaper-model hint only means the agent used no tool
  that changes anything, not that its work is easy.
- Runs from older Claude Code versions that wrote no per-subagent file are
  undercounted: only their last turn's usage was recorded.
- Lint severities follow the documented skip rules and observed behavior of
  Claude Code 2.1. Some strict-YAML problems (an unquoted `: `) still load
  today, so they are warnings.
- Managed settings (agents and deny rules), agents passed with `--agents` and
  tools blocked with `--disallowedTools` are not scanned.

## Development

```
python3 -m unittest discover -s tests
claude plugin validate .
claude plugin validate plugin
```

Fixtures under `tests/fixtures/` are synthetic; no real transcripts are
included.

## License

MIT
