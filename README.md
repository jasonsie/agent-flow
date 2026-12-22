# agent-flow

One plugin that keeps coding agents tidy. It works in Claude Code, Codex, Pi and Antigravity, and the same rules hold
in all four. Hooks enforce them: programs the agent runs before each tool call, which can refuse the call.

| Part | What it does |
|---|---|
| Worktree guard | In a repo you switch on, each task gets its own copy of the checkout (a git worktree), and each worktree belongs to one session. An edit in the main checkout is refused, with the command to run instead |
| Small commits | A commit over 300 changed lines, or without a reason in its message, is refused. The agent splits it, or repeats the command to keep it whole. Over 600 lines, only you can let it through |
| Git steps | `agent-flow ship-pr` checks the work, pushes it and opens the pull request. After your review, `agent-flow approve <n>` tags, merges and cleans up. `agent-flow land` does this for tools that edit your main checkout in place |
| Herdr labels | In [Herdr](https://herdr.dev)'s sidebar, each agent's row says what it does and whether it waits for you, such as `execute › wait › ask` |
| Status line | Folder, branch or work name, model, context left, usage limits and cost |

[docs/how-it-works.md](docs/how-it-works.md) has the details.

## Install

[agent-setup](https://github.com/jasonsie/agent-setup) will install it in all four agents. By hand:

| Agent | Install | Then |
|---|---|---|
| Claude Code | `claude plugin marketplace add jasonsie/agent-flow`, then `claude plugin install agent-flow@agent-flow-marketplace` | For the status line: link the command and set it, below |
| Codex | `codex plugin marketplace add jasonsie/agent-flow`, then `codex plugin add agent-flow@agent-flow-marketplace` | Link the command and add the hooks, below |
| Pi | `pi install git:github.com/jasonsie/agent-flow` | Link the command |
| Antigravity | `agy plugin install https://github.com/jasonsie/agent-flow` | Link the command and set the status line |

**Link the command.** Claude Code's own shell finds `agent-flow` by itself. The other agents, the status line and your
terminal need a link. From a clone:

```bash
ln -s "$PWD/bin/agent-flow" ~/.local/bin/agent-flow
```

Keep that clone in place, and pull it when you update the plugin. If it goes, Codex runs without the guards and does
not say so.

**Codex's hooks.** Merge `hooks/codex.json` into `~/.codex/hooks.json`, then approve the hooks once with `/hooks`.
They are not in the Codex plugin on purpose: Codex would switch them off at every update until you approve them again.
Until you approve them, Codex runs without the guards and does not say so.

**Status line.** A plugin cannot set it. Add this to `~/.claude/settings.json`, and to
`~/.gemini/antigravity-cli/settings.json` for Antigravity:

```json
{"statusLine": {"type": "command", "command": "~/.local/bin/agent-flow statusline", "padding": 0}}
```

Leave `padding` out for Antigravity.

## Needs

- macOS or Linux, `git`, and Python 3.11 or later. The first hook finds that Python and remembers it.
- `gh`, signed in, for the git steps.
- `claude`, signed in, for Herdr labels: a small model reads the end of a turn to tell a question from a finished job.
  The [daily-log](https://github.com/jasonsie/daily-log-plugin) plugin lets labels read a past session, once its
  own command is linked at `~/.local/bin/daily-log`.

## Use

Small commits and labels work at once. The worktree guard is off in every repo until you switch it on there, with
`/worktree-flow`. Only you can: it asks in a dialog, or at your terminal on Linux.

```bash
agent-flow --help                      # every command
agent-flow worktree new feat/search    # a worktree for one task
agent-flow commit check -a             # what the commit check would say
agent-flow ship-pr --dry-run           # what shipping would do
agent-flow approve 57                  # land PR 57
```

## Support

| | Claude Code | Codex | Pi | Antigravity |
|---|---|---|---|---|
| 12 skills | yes | yes | yes | yes |
| `agent-flow` on PATH | in its own shell | link it | link it | link it |
| Worktree guard, small commits | plugin hooks | `~/.codex/hooks.json` | extension | plugin hooks |
| Claude's own worktrees go through the guard | yes | has none | has none | has none |
| Herdr labels | yes | yes, but a failed turn reads as done | yes | no: it has no hook for a typed prompt |
| Status line | by a setting | Codex draws its own | extension | by a setting |
| In a cloud session | small commits only, not tried | not tried | not tried | not tried |

## Where it keeps things

State is in `~/.local/state/agent-flow/`: who owns which worktree, the label of each session, the Python link. Per repo,
the switch and the reviewer's name are in the repo's own git config (`worktree-guard.flow`, `approve.reviewer`).

## History

This repo was cut from jasonsie/ai-dotfiles, with its history. `ai-dotfiles-123` in a commit message is an issue or
pull request there.

## License

MIT, see [LICENSE](LICENSE).
