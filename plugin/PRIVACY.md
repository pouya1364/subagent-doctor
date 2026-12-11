# Privacy

subagent-doctor is a set of instructions that Claude follows on your computer.
It contains no code. The publisher has no server and receives no data from
you or from Claude.

## What it reads

Claude reads, with its own file tools:

- Agent definition files in your project's and your home folder's agents
  folders, and, when you ask, those of installed plugins.
- Your local Claude Code session transcripts, by default the last 30 days.
  Transcripts can contain anything you typed or Claude read.

## Where that goes

What Claude reads enters your normal Claude Code conversation, like any file
it reads for you. The skill tells Claude not to quote secrets that look like
keys, tokens or passwords and to write `[REDACTED]` instead.

## What it writes

Nothing, unless you approve a specific change to one of your agent files after
seeing it as a diff.

## Retention

The publisher retains nothing.

## Contact

Use the issue tracker on the project page.
