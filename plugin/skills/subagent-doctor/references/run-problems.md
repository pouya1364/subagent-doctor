# Run problems

Check one subagent run against these rules. **error** = the run did not finish
its work; **warn** = it finished, but likely worse than it should have;
**info** = a possible contributing cause.

Two places hold the evidence: the run's **result** in the main session (the
tool result of the launch, or the later task notification), and the run's own
transcript. Match the quoted wording only in the first or last lines of the
result, where Claude Code adds its notes; the middle is the agent's own words.

| rule | severity | evidence | fix |
|---|---|---|---|
| `launch-refused` | error | The result says the agent "would be spawned with zero tools". | correct the names in the tools field, or remove the field to inherit all |
| `launch-failed` | error | The launch is marked as an error and the run has no transcript of its own. | read the error, then lint the agent file |
| `api-error` | error | The result says "Agent terminated early due to an API error", or the last line of the run is marked `isApiErrorMessage`. | wait for the limit or outage to clear, then ask Claude to resume the subagent |
| `turn-limit` | error | The result says the agent stopped at its turn limit, or that the result is partial for that reason. | raise or remove `maxTurns`, narrow the task, or ask Claude to resume the subagent |
| `missing-tool` | warn | A tool result in the run says "No such tool available". | add the tool to the tools field; if only foreground runs get it, ask Claude to wait for the subagent |
| `tool-not-in-session` | warn | The same message goes on to say the tool "is not available in this session". The whole session lacked it, so the agent file is not the cause. | adding it to the tools field will not help; tell the agent what to use instead, for example a search command in the terminal tool |
| `denied` | warn | A tool result says the action "has been denied" or that the user "doesn't want to proceed". | allow the action in Claude Code's access rules, or tell the agent to work without it |
| `repeated-failure` | warn | The same tool call, with the same input, failed three times or more. | say in the agent file what to do when this call fails, for example stop and report after two tries |
| `empty-report` | warn | The run finished, but its last response has no text, or under 20 characters. A report sent with the SubagentHandback tool counts as text. | end the agent's instructions with exactly what to return |
| `asked-back` | warn | The report ends by asking for missing information. | a subagent cannot ask the user: put the facts in the request or the agent file |
| `thin-handoff` | info | Another rule matched and the prompt Claude wrote has fewer than 12 words. | name the files, goal and expected output in the request, so Claude passes them on |
| `model-fallback` | info | The result says the agent switched models because its earlier model could not be used. | check the model field and which models the plan includes |

Several rules can match one run. Report the first cause in time: a missing
tool often leads to repeated failures and then to an empty report.

If no rule matches, read the prompt and the final report side by side. Say
which part of the request is missing from the report, and whether the prompt
or the agent's instructions left it out. That is a judgement; call it one.
