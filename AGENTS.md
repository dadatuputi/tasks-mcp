Read the charter first: https://github.com/dadatuputi/tools/blob/main/charter/CHARTER.md (past work reviewed: v1.3.0)

# Notes for coding agents

Then the shared [standards](https://github.com/dadatuputi/tools/blob/main/STANDARDS.md): how to name commits, pull requests and issues, and how to
number releases. This project uses calendar versions.

## This project

- Standards first (RFC 4791, RFC 5545). A departure is listed in the README.
- Every change in behaviour has a test in `tests/test_tasks.py`, which runs the real server against a real CalDAV server.
- Never log a to-do's title or notes, or a credential. Test data is invented.
- A release is a `YYYY.M.D` tag on `main` with a CHANGELOG.md entry.

## Cleanup in this repository

The rows of the charter's Hygiene section that apply here (C6):

- **Branches:** GitHub's "Automatically delete head branches" setting. The owner keeps it on.
- **Scratch files and worktrees:** kept outside the checkout and removed by whoever made them, when the task ends.
- **Artifacts and caches:** CI uploads none, and its runners are discarded after each run.
- **Backups:** none; git is the record.
- **Remote:** GitHub, `dadatuputi/tasks-mcp`.
