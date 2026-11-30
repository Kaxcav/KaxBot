# Contributing to KaxBot

Thanks for taking the time to contribute! This document describes the local
development environment, code conventions and the pull request workflow.

## Development environment

Python **3.8 – 3.11** is supported; 3.11 is the reference version.

```bash
git clone https://github.com/KAXCAV/KaxBot.git
cd KaxBot
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

`.[dev]` pulls in every extra (tests, docs, style tooling). The repo also
ships a `Makefile`:

```bash
make newenv        # (re)create .venv and sync dev requirements
make stylecheck    # black --check over the tree
pytest             # unit tests
```

## Code style

- **Black**, line length **99** (see `[tool.black]` in `pyproject.toml`).
- Type hints on new code; follow the typing patterns already present in
  `kaxbot/core`.
- Docstrings use Sphinx/Napoleon style — they double as help text for the
  built-in `[p]help` command, so keep them readable from Discord.
- User-facing strings go through `_()` (i18n) so they can be translated.
- No new synchronous I/O in command handlers — use `asyncio.to_thread` or the
  async variants of our dependencies.

## Tests

Tests live in `tests/` and run under `pytest` with
`asyncio_mode = "auto"` (configured in `pyproject.toml`). Add tests alongside
the feature; CI runs the suite on Python 3.10 and 3.11 on every PR.

## Pull requests

1. Fork, branch, commit in small logical steps.
2. Keep PRs focused — one feature or fix per PR.
3. Update `CHANGES.rst` with a short entry under the next release section.
4. New cogs ship their own guide in `docs/cog_guides/` and a locale catalog
   structure mirroring core.

## Reporting issues

Use the issue tracker on GitHub. For bugs, include your KaxBot version
(`[p]info`), the command that failed and the relevant log lines
(`[p]debuginfo` produces a shareable report).
