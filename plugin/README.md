# subagent-doctor

Diagnoses custom Claude Code subagents. Ask Claude:

- "my subagent isn't showing up": checks agent files for the problems that
  stop them loading, and shows each fix as a diff.
- "why didn't Claude use my reviewer agent": compares your request with the
  agent's description and its competitors, and suggests a better description.
- "my researcher agent stopped halfway": finds why a run failed, stopped early
  or returned little, and what to change.
- "which subagents do I use and what do they cost": runs, errors, tokens,
  tools, time and estimated cost per subagent, from your local transcripts,
  with ways to spend less.
- "check all my agents": everything above in one ranked list of fixes.

Read-only unless you approve a diff. No code: Claude does the checks with its
own file tools.
Nothing goes to the publisher; the privacy notice in this folder has the
details.

MIT license.
