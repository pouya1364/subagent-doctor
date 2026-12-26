# Claude Code subagent spec (as checked 2026-12-25)

Source: the Claude Code docs, sub-agents page and tools reference, read on
2026-12-25 against Claude Code 2.1. The spec changes between releases; update
this page and the lint rules together.

## File

Markdown with YAML frontmatter. Only `name` and `description` are required.
Unrecognized fields are silently ignored.

A file is **skipped** when it has no `name` (treated as documentation), a
`name` starting with `-`, containing `:` or longer than 256 characters, no
`description`, or YAML that does not parse. A `name` or `description` that YAML
reads as a number, true, false or null also counts as absent. A skipped file
overrides nothing: the next file with that name loads instead.

Observed: Claude Code 2.1 loaded a file whose description held an unquoted
`: ` (strict YAML rejects it) with the full description intact. Such
value-quoting issues are therefore warnings, not errors. Version 2.1.348 also
loaded files with a byte-order mark, a repeated key (the last one counts), an
unclosed square bracket, tabs before list items, and list items that start in
the first column.

## Fields

| field | values |
|---|---|
| `name` | unique, at most 256 chars, no `:`, not starting with `-`. Filename need not match. |
| `description` | when Claude should delegate to it |
| `tools` | comma-separated string or YAML list; omitted or empty = inherit all tools available to subagents. If none resolves, the agent usually fails to launch. |
| `disallowedTools` | same format; removed from the inherited or listed set |
| `model` | `sonnet`, `opus`, `haiku`, `fable`, `inherit`, or a full model ID |
| `maxTurns` | integer |
| `autoCompactWindow` | integer, 100000 or more (from version 2.1.296) |
| `skills` | list of skill names preloaded at start |
| `memory` | `user`, `project`, `local` |
| `background` | `true` |
| `effort` | `low`, `medium`, `high`, `xhigh`, `max` |
| `isolation` | `worktree` |
| `color` | `red`, `blue`, `green`, `yellow`, `purple`, `orange`, `pink`, `cyan` |
| `experimental` | map; `cacheTtl` (`5m`, `1h`) |

Claude Code also accepts a few fields for permissions, connected servers,
lifecycle events and the first prompt; the Claude Code docs list their
values. Plugin agents ignore those four.

## Tool names

Agent, Artifact, AskUserQuestion, CronCreate, CronDelete, CronList, Edit,
EndConversation, EnterPlanMode, EnterWorktree, ExitPlanMode, ExitWorktree, Glob,
Grep, ListAgents, ListPlugins, ListSkills, LSP, Monitor, NotebookEdit,
propose_skills, PushNotification, Read, RemoteTrigger, REPL, ReportFindings,
ScheduleWakeup, SearchPlugins, SearchSkills, SendFeedback, SendMessage,
SendUserFile, ShareOnboardingGuide, Skill, SubagentHandback, SuggestSkills,
TaskCreate, TaskGet, TaskList, TaskStop, TaskUpdate, TodoWrite, ToolSearch,
WebFetch, WebSearch, Workflow, Write. Also valid: Claude Code's terminal tool,
its Windows terminal tool, its plugin-suggestion tool, and tools from
connected servers, whose names start with the server's prefix.
`TaskOutput` was removed in version 2.1.277; `Task` is the old name of `Agent`.

Never given to subagents, even if listed: AskUserQuestion, CodeHost, EndConversation,
EnterPlanMode, ExitPlanMode (unless the agent runs in plan mode),
propose_skills, ScheduleWakeup, Workflow; Agent at the depth limit.

Subagents run in the background by default. Background runs keep the terminal
tools, tools from connected servers, and these: Agent, Artifact, Edit,
EnterWorktree, ExitWorktree, Glob, Grep, ListPlugins, ListSkills, LSP, Monitor,
NotebookEdit, Read, REPL, SearchPlugins, SearchSkills, SendMessage, Skill,
SubagentHandback, TaskStop, TodoWrite, ToolSearch, WebFetch, WebSearch, Write.
Most others are dropped without an error, even if listed. A run that Claude
waits for is in the foreground and keeps them.

## Locations and precedence (highest first)

1. Agents set by the organization's administrator
2. Agents passed for one session when Claude Code starts
3. The project's agents folder, found walking up from the working directory
   to the repo root; nearest wins. Extra folders added to a session also load
   theirs.
4. The user's own agents folder, in their home folder
5. Plugin agents (named with the plugin's name as a prefix)

Project and user folders are scanned recursively; subfolders do not change
identity. The same name at a higher level wins.

## Reloading

Project and user folders are watched; edits apply within seconds. Agents in
extra folders added to a session need a restart. The quickstart still says to
restart if a new agent is not found.

## Nesting

A subagent can start subagents up to three levels below the main session, and
only if it has the Agent tool.
