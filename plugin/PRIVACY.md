# Privacy

subagent-doctor's scripts run entirely on your computer. The publisher has no server and
receives no data from you or from Claude.

## What it reads

- Agent definition files in your project's and your home folder's agents
  folders, and, when you ask, those of installed plugins.
- Your local Claude Code session transcripts, by default the last 30 days
  (cost report) or 90 days (delegation check). Transcripts can contain
  anything you typed or Claude read.

## Where that goes

The scripts print a report in your terminal or conversation. They make no
network requests. Secrets that look like keys, tokens or passwords are
replaced with `[REDACTED]` in the output. Claude reads the report the same way
it reads any command output in your session.

## What it writes

Nothing, unless you approve a specific change to one of your agent files after
seeing it as a diff.

## Retention

The publisher retains nothing.

## Contact

Use the issue tracker on the project page.
