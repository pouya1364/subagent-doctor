# Claude Code subagent spec (as checked 2026-12-11)

Source: the Claude Code docs, sub-agents page and tools reference, read on
2026-12-11 against Claude Code 2.1.x. The spec changes between releases; update
this page and the constants at the top of `scripts/lint_agents.py` together.

## File

Markdown with YAML frontmatter. Only `name` and `description` are required.
Unrecognized fields are silently ignored.

A file is **skipped** when it has no `name` (treated as documentation), a
`name` starting with `-`, containing `:` or longer than 256 characters, no
`description`, or YAML that does not parse.

Observed: Claude Code 2.1 loaded a file whose description held an unquoted
`: ` (strict YAML rejects it) with the full description intact. The linter
therefore treats such value-quoting issues as warnings, not errors.

## Fields

| field | values |
|---|---|
| `name` | unique, at most 256 chars, no `:`, not starting with `-`. Filename need not match. |
| `description` | when Claude should delegate to it |
| `tools` | comma-separated string or YAML list; omitted = inherit all tools available to subagents. If none resolves, the agent usually fails to launch. `Agent(a, b)` limits spawnable types (main-thread only). |
| `disallowedTools` | same format; removed from the inherited or listed set |
| `model` | `sonnet`, `opus`, `haiku`, `fable`, `inherit`, or a full model ID |
| `permissionMode` | `default`, `acceptEdits`, `auto`, `dontAsk`, `bypassPermissions`, `plan`, `manual` |
| `maxTurns` | integer |
| `autoCompactWindow` | integer, 100000 or more (2.1.296+) |
| `skills` | list of skill names preloaded at start |
| `mcpServers` | list of server names or inline definitions |
| `hooks` | lifecycle hooks (`Stop` becomes `SubagentStop`) |
| `memory` | `user`, `project`, `local` |
| `background` | `true` |
| `omitClaudeMd` | `true` (2.1.271+) |
| `effort` | `low`, `medium`, `high`, `xhigh`, `max` |
| `isolation` | `worktree` |
| `color` | `red`, `blue`, `green`, `yellow`, `purple`, `orange`, `pink`, `cyan` |
| `initialPrompt` | first user turn when run as the main session |
| `experimental` | map; `cacheTtl` (`5m`, `1h`) |

Plugin agents ignore `permissionMode`, `mcpServers`, `hooks`, `initialPrompt`.

## Tool names

Agent, Artifact, AskUserQuestion, Bash, CronCreate, CronDelete, CronList, Edit,
EndConversation, EnterPlanMode, EnterWorktree, ExitPlanMode, ExitWorktree, Glob,
Grep, ListAgents, ListMcpResourcesTool, ListPlugins, ListSkills, LSP, Monitor,
NotebookEdit, PowerShell, propose_skills, PushNotification, Read,
ReadMcpResourceTool, RemoteTrigger, REPL, ReportFindings, ScheduleWakeup,
SearchPlugins, SearchSkills, SendFeedback, SendMessage, SendUserFile,
ShareOnboardingGuide, Skill, SubagentHandback, SuggestPluginInstall,
SuggestSkills, TaskCreate, TaskGet, TaskList, TaskStop, TaskUpdate, TodoWrite,
ToolSearch, WaitForMcpServers, WebFetch, WebSearch, Workflow, Write; plus
`mcp__<server>__<tool>`. `TaskOutput` was removed in 2.1.277; `Task` is the
old name of `Agent`.

Never given to subagents, even if listed: AskUserQuestion, EndConversation,
EnterPlanMode, ExitPlanMode (unless `permissionMode: plan`), propose_skills,
ScheduleWakeup, WaitForMcpServers, Workflow; Agent at the depth limit.

## Locations and precedence (highest first)

1. Managed settings `.claude/agents/`
2. `--agents` CLI flag (JSON, session only)
3. Project `.claude/agents/`, found walking up from the working directory to
   the repo root; nearest wins. `--add-dir` folders also load theirs.
4. User `~/.claude/agents/`
5. Plugin `agents/` (named `plugin:name`)

Project and user folders are scanned recursively; subfolders do not change
identity. The same name at a higher level wins.

## Reloading

Project and user folders are watched; edits apply within seconds. `--add-dir`
folders and sessions started with `--disable-slash-commands` need a restart.
The quickstart still says to restart if a new agent is not found.

## Nesting

A subagent can start subagents up to three levels below the main session
(`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`, `"1"` disables). It needs the Agent
tool to do so.

## Explicit invocation

"Use the test-runner subagent to ...", `@agent-<name>` (plugin:
`@agent-plugin:name`), `claude --agent <name>`, or `"agent"` in project
settings for the whole session.
