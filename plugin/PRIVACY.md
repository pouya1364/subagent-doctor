# Privacy

subagent-doctor is a set of instructions that Claude follows on your computer.
It contains no code. The publisher has no server and receives no data from
you or from Claude.

## What it reads

Claude reads, with its own file tools:

- Agent definition files in your project's and your home folder's agents
  folders, and, when you ask, those of your plugins.
- Skill files that your agents preload, to estimate their size.
- Your local Claude Code session transcripts, by default the last 30 days.
  Transcripts can contain anything you typed or Claude read.

## Where that goes

What Claude reads enters your normal Claude Code conversation, like any file
it reads for you. The skill tells Claude not to quote anything that looks secret and to
write `[REDACTED]` instead.

## What it writes

Nothing. It shows you the corrected lines, and you decide what to change.

## Retention

The publisher retains nothing.

## Contact

Use the issue tracker on the project page.
