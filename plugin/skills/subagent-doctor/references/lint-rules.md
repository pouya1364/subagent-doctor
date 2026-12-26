# Lint rules

Check each agent file against these rules. **error** = Claude Code skips the file or the agent cannot launch; **warn** = loads, but likely not as intended; **info** = allowed, mentioned for clarity.

| rule | severity | why | fix |
|---|---|---|---|
| `bom` | warn | An invisible byte-order mark sits before the first line. Claude Code 2.1 recovers; other tools and older versions may not. | save the file as UTF-8 without BOM |
| `blank-above` | error | Frontmatter must start on line 1; otherwise there is no name and the file is skipped. | delete the blank lines so --- is the very first line |
| `no-frontmatter` | error | Without frontmatter the file has no name and is treated as documentation. | start the file with ---, name:, description:, --- |
| `unclosed` | error | No closing `---`, so the frontmatter never ends. | add a line with only --- after the last frontmatter field |
| `yaml-tab` | error | YAML forbids tabs for indentation. Inside a folded or literal block the file fails to parse. Elsewhere Claude Code 2.1 recovers, so there it is only a warn. | indent with spaces |
| `yaml-indent` | error | An indented line with no key above it is invalid YAML. Fine when every line is indented alike. | remove the indentation or attach the line to the key above |
| `yaml-syntax` | error | A line that is not `key: value` is invalid YAML. | write each field as 'key: value' on its own line |
| `yaml-duplicate-key` | warn | Claude Code uses the last one and ignores the others without a message. | keep one copy of the key |
| `yaml-unclosed-quote` | error | An opening quote that never closes is invalid YAML. | close the quote, or remove it |
| `yaml-after-quote` | error | Text after a closing quote is invalid YAML. | move the text inside the quotes |
| `yaml-unclosed-flow` | warn | The file loads, but the bracket becomes part of the first entry, so that entry is not recognized. | close the bracket, or write the list as plain comma-separated words |
| `yaml-not-text` | error | A `name` or `description` that is a bare number, true, false, null, or a nested field is not text, so the file is skipped. | wrap the value in double quotes, or use a real word |
| `yaml-reserved` | warn | Values starting with an at sign, a backtick, a percent sign, an asterisk, or a dash and space are rejected by strict YAML; Claude Code may or may not recover. | wrap the whole value in double quotes |
| `yaml-anchor-tag` | warn | Values starting with an ampersand or an exclamation mark are read as YAML anchors or tags, not text. | wrap the whole value in double quotes |
| `yaml-comment` | warn | A space followed by a hash sign starts a comment, so the rest of the description is dropped. In other fields a comment is fine. | wrap the whole value in double quotes so the hash sign is kept |
| `yaml-colon` | warn | Strict YAML rejects an unquoted `: ` in a value. Claude Code 2.1 was seen loading such a file with the full description; other tools and older versions may not. An **error** when the value also runs over several lines, or an indented field sits below it: then the file is skipped. | wrap the whole value in double quotes |
| `missing-name` | error | No `name:` means the file is treated as documentation. | add name: your-agent-name |
| `bad-name` | error | Names starting with `-`, containing `:` or over 256 chars are skipped. | use a name without ':' that does not start with '-', at most 256 chars |
| `name-style` | info | Allowed, but lowercase-kebab-case is the convention and easier to type. | use lowercase words joined by hyphens, for example code-reviewer |
| `name-filename` | info | Allowed: `name:` decides identity. Mentioned because people look for the file by name. | rename the file after the agent's name so it is easy to find (optional) |
| `duplicate-name` | error | Two files in the same folder with one name: only one loads. Count only files without errors: a skipped file overrides nothing. | rename one agent; only one of them loads |
| `shadowed` | info | Same name at two levels: the higher-precedence one wins (see the subagent spec). The two files are identical. | rename one if you want both; otherwise this is expected |
| `shadowed-differs` | warn | Same name at two levels, and the files differ. Edits to the copy that loses have no effect in this project, and nothing reports it. If the higher one has an error, it is skipped and the other one loads. | copy the newer text into the file that wins, or delete or rename one of them |
| `wrong-folder` | error | An agent file sits in a folder named agent, subagent or subagents. Only the folder named agents is read. | move the file to the agents folder next to it |
| `wrong-extension` | error | An agent file in the agents folder is a text, YAML or other file. Only Markdown files with the short extension, md, are read. | rename the file so it ends in md |
| `overrides-builtin` | info | The name is that of a built-in agent (claude, claude-code-guide, Explore, general-purpose, Plan, statusline-setup, web-fetch), so it replaces that agent. | rename it, unless you mean to replace the built-in agent |
| `missing-description` | error | No `description:` means the file is skipped. | add description: Use when ... (one line) |
| `description-multiline` | warn | Folded, literal or continued descriptions parse in full YAML but basic frontmatter parsers and older versions drop or cut them. | put the description on one line, in double quotes if it has a colon and space or a hash sign |
| `description-length` | warn | Under 30 chars gives routing nothing to match; over 500 dilutes it. | keep the description between 30 and 500 characters |
| `description-no-trigger` | warn | Claude routes on the description. Without 'use when' or 'use proactively' and concrete tasks it rarely delegates. | start with 'Use when ...' or 'Use proactively after ...' and name concrete tasks |
| `similar-description` | warn | Two agents with overlapping descriptions compete for the same requests. | make each description name tasks the other does not cover |
| `description-budget` | warn | Claude Code warns when the names and descriptions of all custom agents together pass about 15,000 tokens. Every agent still loads. | shorten the longest descriptions, or remove agents you no longer use |
| `unknown-field` | warn | Unrecognized fields are silently ignored, often a typo such as `descripton`. | fix the spelling; unknown fields are silently ignored |
| `unknown-tool` | warn | An unknown tool name gives the agent nothing. | use a name from the tools list in the subagent spec |
| `legacy-tool` | warn | Old name (Task, MultiEdit, LS, NotebookRead, TaskOutput). | use the current tool name |
| `empty-tools` | warn | A tools field that is present but empty gives the agent every tool, not none. | remove the field if you want all tools, or list the ones it needs |
| `no-valid-tools` | error | If no entry in `tools` resolves, the subagent usually fails to launch. | list at least one real tool, or remove tools: to inherit all |
| `tool-unavailable` | info | Subagents never get AskUserQuestion, plan-mode tools, ScheduleWakeup and a few others. | remove it; subagents never get this tool |
| `tools-cancelled` | warn | Every tool in the tools field is also in `disallowedTools`, so the agent starts with no tools. Does not apply when `memory` is set. | remove the tools it needs from `disallowedTools` |
| `disallowed-specifier` | warn | An entry in `disallowedTools` with a pattern in round brackets removes the whole tool, not only the matching calls. Does not apply to Agent. | remove the entry to keep the tool |
| `missing-skill` | warn | A name in the `skills` field has no skill folder in the project, the home folder or an installed plugin. A missing skill is skipped without a message. A skill folder can be a link, which Glob does not follow: before reporting, try to Read the SKILL file at each expected place. Bundled skills have no folder, so say when you cannot be sure. | fix the name, install the skill, or remove it from the field |
| `skill-without-tool` | warn | The body tells the agent to load a skill, but the tools field leaves out Skill and the `skills` field does not list it. | list the skill in the `skills` field, or add Skill to the tools field |
| `tool-foreground-only` | info | Subagents run in the background by default, and background runs drop most tools outside the list in the subagent spec. | ask Claude to wait for the subagent when it needs this tool, or remove it |
| `bad-model` | warn | Valid: sonnet, opus, haiku, fable, inherit or a full Claude model ID, also with a long-context or cloud provider marking. | use sonnet, opus, haiku, fable, inherit or a full Claude model ID |
| `bad-color` | warn | Valid: red, blue, green, yellow, purple, orange, pink, cyan. | use red, blue, green, yellow, purple, orange, pink or cyan |
| `bad-value` | warn | Fields such as effort, memory and isolation take fixed values; `maxTurns` and `autoCompactWindow` take whole numbers. | use one of the listed values, or a whole number |
| `plugin-ignored` | warn | Plugin agents ignore four fields that other agents may set (see the subagent spec). | remove it; plugin agents ignore this field |
| `empty-body` | warn | The body is the agent's system prompt; empty means generic behavior. | write the agent's instructions below the frontmatter |
| `body-too-long` | warn | Over 300 lines costs tokens on every launch. | move reference material out; keep instructions under 300 lines |
| `no-scope` | info | Heuristic: no sentence stating what the agent does or must not do. | say what the agent does and what it must not do |
| `no-stop` | info | Heuristic: no instruction on when to stop or what to return. A heading such as Output or Report, or a sentence that starts with Report, counts as one. | say when to stop and what to return to the main session |
| `spawn-without-agent` | warn | Subagents can start subagents (up to 3 levels deep) only if they have the Agent tool. Applies when the body tells the agent to start others, not when it only mentions them. | add Agent to tools, or drop the spawning instructions |

Thresholds: description 30-500 chars; body 300 lines; one token is about four characters; similar descriptions at word-set cosine of 0.5 or more.
