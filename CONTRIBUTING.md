# Contributing to skillpack

Thanks for helping. skillpack is a small, dependency-free Python
CLI for packaging reusable skills for AI assistants. Contributions
that keep it small, tested, and universal (any skill, any model,
any user) are welcome.

## Setup

```bash
git clone https://github.com/SaifullahFayyaz12300/skillpack
cd skillpack
python -m venv .venv && source .venv/bin/activate
pip install pytest
python -m pytest tests/ -q
```

Python 3.10+. The package itself has no runtime dependencies —
please keep it that way; use the standard library.

## Making a change

- One feature or fix per pull request, with tests. New commands
  follow the existing shape: a module in `skillpack/` with the
  logic and dataclass results, a thin `_cmd_*` function and
  subparser in `skillpack/cli.py`, exports in
  `skillpack/__init__.py`, a README section, and a CHANGELOG
  entry under a new version heading.
- Read-only commands stay read-only. Anything that writes must
  refuse unsafe paths (traversal, symlinks, folders that are not
  skills) the way `remove`/`rename`/`show` do.
- `--json` output for new reports, `--strict` where warnings
  exist, exit codes scripts can rely on.
- Run the full suite before pushing: `python -m pytest tests/ -q`
  must pass. If you bump the version, update `pyproject.toml`,
  `skillpack/__init__.py`, and the version test together.

## Reporting bugs and ideas

Use the issue templates: bug report (what you ran, what happened,
what you expected, your Python version) or feature request (the
job you are trying to do, not only the command you imagine).
For a broken skill folder, `skillpack lint --json <folder>`
output is the most useful thing you can attach.

## Style

Plain, direct code; docstrings that say why, not only what;
comments where behaviour is surprising. No generated filler —
every line should earn its place, like the skills this tool
packages.
