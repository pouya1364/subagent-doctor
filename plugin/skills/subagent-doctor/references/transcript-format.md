# Transcript format: subagent runs (as observed)

Observed in Claude Code 2.1 transcripts, 2026-11 to 2026-12. Undocumented and
subject to change: every field is optional to the parser, and unknown or
broken lines are skipped.

## Files

Claude Code keeps one transcript folder per working directory, inside the
projects folder of its folder in the user's home folder. The transcript
folder's name is the working directory with every non-alphanumeric character
replaced by `-`. In it, all files are JSON Lines except the meta files,
which are plain JSON:

| file | holds |
|---|---|
| a file named after the session ID | the main session |
| in the `subagents` folder of the folder named after the session ID, a file named `agent-` plus the run ID | one subagent run |
| the same name with `meta` added before the JSON extension | that run's summary |

## Launch (main session, `assistant` line)

A `tool_use` block with `name` set to `Agent`, an `id` starting `toolu_`, and
an `input` object holding `subagent_type` (for example `code-reviewer`),
`description` and `prompt`.

Older transcripts use the name `Task`. No `subagent_type` means general-purpose.

## Result (main session, `user` line with `tool_result`)

`toolUseResult` on the same line:

- background: `"status":"async_launched"` with an `agentId`; completion comes
  later as a task notification user message with the tool use ID and
  status `completed`.
- foreground: `"status":"completed"` with `agentId`, `agentType`,
  `totalTokens`, `totalDurationMs`, `totalToolUseCount`, `usage`, `toolsUsed`
  and `resolvedModel`.
- failure: the `tool_result` block has `"is_error": true`.

`totalTokens` and `usage` here describe the **last** API call only (input +
cache + output of the final turn: the context size at the end), not the run's
total. Verified: 2 + 6178 + 16896 + 41334 = 64410. `totalToolUseCount` and
`totalDurationMs` do cover the whole run and match the subagent file. When the
subagent file is missing (older versions), use this summary and say those
runs are undercounted.

## Subagent file

Every line has `isSidechain: true` and `agentId`. The first `user` line is the
prompt Claude wrote. `assistant` lines carry a `message` object with `model`,
`usage` and `id`, and `tool_use` blocks.

**One API response is split over several lines** (one per content block), each
repeating the same message ID and the same `usage`. Sum usage once per
message ID, or totals come out two to four times too high.

`usage`: `input_tokens`, `output_tokens`, `cache_creation_input_tokens`
(split by cache lifetime inside `cache_creation`: `ephemeral_5m_input_tokens`
and `ephemeral_1h_input_tokens`),
`cache_read_input_tokens`.

A line marked `isApiErrorMessage` was written by Claude Code, not by the model.

Timestamps can be hours apart when the computer slept or a question waited for
an answer. Leave out gaps over 10 minutes when adding up run time.

## Meta file

One JSON object with `agentType` (for example `code-reviewer`), `isBuiltIn`,
`description`, `toolUseId`, `spawnDepth`, `requestShape` (`background` or
foreground), `model` (a full Claude model ID) and `finished`.

`toolUseId` joins the run to its launch. Nested runs (launched by another
subagent) have a `toolUseId` that is not in the main session.

## Which agents were loaded

The main session records the list Claude saw, in a system reminder that
starts `Available agent types for the Agent tool:`, one `- name: description`
line per agent. Newer versions store it on a line of type `agent_listing_delta`:
the first holds the full list, later ones only the names in `addedTypes` and
`removedTypes`. Other lines may quote such a list; ignore those.

This is ground truth for "did my agent load in that session": if the name is
missing there, it did not load (or was overridden). The last list in a session
wins, since agents can be added mid-session.

## Human prompts

`type: "user"`, not `isMeta`, not `isCompactSummary`, not sidechain,
`kind` inside `origin` absent or `"human"`, no `tool_result` blocks, and not
a slash command echo, an interruption notice or a task notification. Ignore injected
system reminder, editor and browser blocks inside the text.
