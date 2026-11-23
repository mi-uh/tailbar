# tailbar project rules

These rules apply to the entire repository.

## Project

- Python 3.11+, standard library only; code in `src/tailbar/`, tests in `tests/`.
- The development container has no access to tailscaled: never use the Tailscale
  socket or network. Work against `tests/fixtures/` and mocked
  `subprocess`/socket only. Tests may run small local `/bin/sh` scripts; never
  tailscale, network or desktop programs.
- Run from the repository root: `make test`, `make lint`, `make bench`.
- Use placeholder data only (`alice`, `/home/alice`, `example.com`,
  `100.101.102.x`); never real user names, paths, hostnames or IPs.

## Documentation

Write everything in the repository in English: code, comments, UI and error
texts, documentation and commit messages.

Keep documentation minimal: necessary commands and brief descriptions only.
Avoid lengthy explanations and repeated instructions; link to existing
documentation instead.

Organize by purpose with meaningful headings and selective emphasis, not long,
unbroken bullet lists. Separate prerequisites from the actions to perform.
Briefly state required working directories, privileges, restarts, and
essential safety warnings when relevant.

## Changes and safety

Keep changes focused on the requested task and consistent with existing patterns.
Preserve unrelated work, personal configuration, themes and backups. Do not run
the installer, change host configuration or restart live desktop services without
explicit permission. Isolated tests are safe to run.

## Git

Use a separate branch for each task and keep one cohesive change per commit.
**Commit or push only when explicitly requested.** Do not rewrite history without
permission.

Write commit messages in English: `<type>: <short description>`.
Allowed types: `feat`, `fix`, `docs`, `refactor`, `chore`, `test`.
Use the imperative, no trailing period, and at most 72 characters for the subject.
Add a body only when needed to explain why the change is necessary.