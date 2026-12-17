# Agents working in this repo

agent-flow is one plugin for four coding agents. Read `README.md` for what it does and `docs/how-it-works.md` for the
layout and the reasons.

## Rules

- A feature never asks which agent it runs in. What differs between agents is an adapter's (`lib/adapters/`), and
  `scripts/tests/test_cli_rule.py` fails when a feature names one.
- Never edit `hooks.json` or `hooks/*.json`. Change a `feature.json`, then run `scripts/write_hooks.py`.
- Never add `hooks/hooks.json`: Claude Code loads it beside `hooks/claude.json`, and every hook would run twice.
- A changed entry in `hooks/codex.json` makes every user approve the hooks again. Say so in the PR.
- A hook never blocks a call because it failed.
- Python 3.11+, standard library only. `lib/python_link.py`, `lib/commands.py` and `lib/features.py` also load on 3.9.
- Skills name files by paths from their own folder, and other skills by bare name.
- No machine paths (`/Users/<name>`, a Homebrew folder) and no secrets in tracked files.
- One version: the three `plugin.json` files and `package.json` hold the same one; the marketplace
  entry leaves it out. `test_manifests.py` checks.
- Commits: `type(scope): outcome`, 72 characters or fewer, under 300 changed lines, one concern. The last paragraph
  holds the trailers `Why:`, `Scope:` and `Verified:`.

## Verify

```bash
python3 scripts/run_tests.py
python3 scripts/write_hooks.py --check
```

The suite takes about four minutes. `-p test_door.py` runs one file. Before a release, also run `shellcheck bin/agent-flow`,
`claude plugin validate .` and `agy plugin validate --strict .`.

## Release

Bump the version, merge, then `claude plugin tag --push`. The tag is `agent-flow--v<version>`.
