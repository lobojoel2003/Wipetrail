# Contributing to Wipetrail

Thank you for helping refurbishers get more computers to more families. Bug reports, nwipe logs that the
parser gets wrong, documentation fixes and code are all welcome.

## Reporting problems

Open an issue with the version from the page footer, what you did and what happened. Leave out donor names,
serial numbers and anything about recipients. If an nwipe log is parsed wrongly, attach it (with serials
replaced if needed): real logs make the best test fixtures.

Security problems go to the private channel in [SECURITY.md](SECURITY.md), not to issues.

## Development setup

You need Python 3.12 or 3.13 and PostgreSQL 14+. For the agent tests, `dash` and `busybox` are useful.

```bash
make install
```

```bash
export DATABASE_URL=postgres://postgres@localhost:5432/wipetrail
```

```bash
make demo && make run
```

## Before opening a pull request

```bash
make check
```

This runs Ruff (lint and format), ShellCheck and the test suite. CI runs the same, plus a Docker build.

- Add tests for new behavior. Lifecycle rules belong in `services.py` modules and are tested there.
- Every state change must go through a service function that records a custody event. Never update a
  custody event, and never change a device's status directly in a view.
- The agent must stay POSIX `sh` and work with busybox. Run `shellcheck -s sh agent/wipetrail-agent`.
- Keep the UI free of inline scripts (the Content Security Policy blocks them) and of external requests.
- Add a line under **Unreleased** in `CHANGELOG.md` for anything a user would notice.

## Commit messages

Use the imperative mood and explain why, e.g. `Count degaussing as Purge only for magnetic drives`.

## License

By contributing, you agree that your contributions are licensed under the AGPL-3.0-or-later, like the rest
of Wipetrail.
