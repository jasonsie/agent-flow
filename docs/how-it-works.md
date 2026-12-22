# How it works

## Layout

```text
bin/agent-flow      the command; it runs the hook door, the status line and each feature's commands
skills/<name>/      the 12 skills, where every agent finds them
features/<name>/    the code, the declaration (feature.json) and the tests of each feature
lib/                the door, the feature loader, the shell reader and one adapter per agent
extensions/         Pi's: hooks.ts sends each event to the door, statusline.ts draws the footer
hooks/, hooks.json  the hook files, written by scripts/write_hooks.py; never edit them by hand
scripts/            agent_hooks.py (the agents' hook formats), write_hooks.py, run_tests.py, tests/
```

## Hooks

```text
the agent ─► its hook entry ─► agent-flow hook <kind> --cli <cli> ─► lib/door.py
                                                                       │ one process, in order
              the agent's own reply format ◄── one reply ◄─────────────┤ worktree-guard, 10
                                                                       │ small-commits, 20
                                                                       └ herdr-title, 30
```

- A feature says in its `feature.json` which events and tools it wants, in which agent. One entry per event reaches
  the door, whatever the features are. The rules of the chain are in the docstring of `lib/door.py`.
- A hook that fails never blocks a call. Before a tool call the guard says that the call was not protected.
- **Claude Code** reads `hooks/claude.json`, named in `.claude-plugin/plugin.json`. **Antigravity** reads `hooks.json`
  at the root. **Pi** loads `extensions/`.
- **Codex** gets no hooks from the plugin. It ties its trust in them to the plugin's version, so each update would
  switch them off until the person trusts them again, and a headless run goes on without them. `hooks/codex.json` is
  for `~/.codex/hooks.json` instead, where one approval lasts until the events or tools change.
- **Python:** the first hook links a Python 3.11 or later at `~/.local/state/agent-flow/python3`, and every command then
  uses it (`lib/python_link.py`). `$PYTHON` overrides it.
- **In a cloud session** that loads the plugin, only the features whose `feature.json` says `cloud` run: small-commits. The session already
  works alone on its own copy of the repo, and has no Herdr.

## Status line

One script, `features/statusline/statusline.py`, draws the status line in Claude Code and Antigravity. The
`statusLine` key in each one's settings runs `agent-flow statusline` with the session as JSON on stdin and
shows what it prints. Pi runs no command for its footer: an extension,
`extensions/statusline.ts`, replaces it and draws the same lines natively, in Pi's theme colours.
Each payload, and Pi's session, is turned into one set of facts; the golden cases in
`features/statusline/tests/statusline_cases.json` (facts in, lines out) are passed by both renderers, so a
change to the look fails the other's tests until it matches.

```text
📁 ~/repo  🌿 main ⎇ agent-2  🤖 Fable 5.1 · max · ⚡fast  📟 v2.1.318
🧠 Context: 93% [=========-]
⏳ 23% → 14:00  41% → Thu 08:00  💰 $0.12
```

- **Line 1:** the folder; the branch, with the worktree's name when the session works in a
  linked one and the folder does not already end in it (`⎇ fix-x` shows from a subfolder only); the model with its effort, `thinking off` and `⚡fast` only when so; the CLI's
  version. While a session has a worktree of worktree-guard's the work name
  (`🌿 fix/prune-worktrees`) replaces the branch: Claude Code reads it from the record beside
  the worktree its folder is in, Antigravity (its folder stays the main checkout) from the
  guard's record of the session, found by the payload's `session_id`. Once the worktree is
  gone the branch shows again.
- **Line 2:** the context left, from the CLI's own percentage, `?` before the first reply.
  **Line 3:** the rate-limit windows (Claude: the 5-hour then the 7-day window, with no label, and
  the spend limit as `spend`; Antigravity: its quota buckets by name) and the cost, each when the
  CLI sends it; no line when it sends neither. A window shows the share
  used and the local time it resets, with the weekday when that is not today; a window whose
  reset has passed is left out. The figures are those of the session's last API response: the
  CLI re-runs the script on changes in the session and at each reset time, not on a clock, so
  they can lag what other sessions have spent since.
- **Codex** runs no script: `tui.status_line` in `~/.codex/config.toml`, which agent-setup or you set, lists its own items (`current-dir`, `git-branch`,
  `model-with-reasoning`, `codex-version`, `context-remaining`, `five-hour-limit`,
  `weekly-limit`) and cannot follow a steered session, so its footer keeps showing the main checkout: **a gap, not emulated**. Instead
  worktree-guard answers the session's next tool call after a worktree is made or deleted with
  a one-line notice (a `systemMessage`, Codex's own channel for a line to the person: native, not a
  shim): `fix/x works in <path>`, then `fix/x is deleted; the
  session is back in <repo>`. The notice comes with the next call, not the moment the worktree
  changes, so a deletion by `ship-pr` is told only if the session makes another call.
  The two limit items are the share left of the account's primary and secondary usage limit,
  each omitted when there is none (a free plan has one 30-day window, shown by the first); they
  fill in behind a gateway too, since Codex reads them from its own responses.
  **Pi**'s footer is ours (`extensions/statusline.ts`): line 1 shows the session's name after the
  folder, the model's name, the provider its id names (`agy-cli`), the thinking level in place
  of an effort, `→ model` for the model a virtual one sent the last request to, and Pi's version;
  other extensions' statuses get a fourth line. A narrow pane drops, in order, the version, the
  session name and the route, then shortens the folder from the left (`…/ai/my-repo`), down to
  `…` when it only repeats the work name; line 3 drops the window that resets furthest away
  first, the cost last; `…` cuts a line only when nothing else fits. The hooks extension (`extensions/hooks.ts`)
  sets a footer status, `worktree`, with the work name, set and cleared by the same next-call
  answer; the footer shows it in place of the branch, as Antigravity's line does. A resumed Pi
  session shows it after its worktree next changes.
- The script never fails: bad input prints what it can and exits 0.

## Approve

When the user has reviewed an agent's PR and says "approve <n>", the `approve` skill lands it:
`agent-flow approve <n>` runs the git step skills in order. Work reaches a PR through
`ship-pr` in a repo whose flow is on; elsewhere through `agent-flow git push` and `git pr`.

```text
features/git/                          the code; each step's skill is skills/<name>/SKILL.md
  scripts/git_run.py                 the runner every step shares; tests fake git and gh here
  feature.json   the commands this bundle adds (`agent-flow --help` lists them)
  push-branch/   origin gets the branch
  open-pr/       the PR, opened or reused
  approve-pr/    approval as the repo's reviewer (the reviewer command: the cache)
  archive-tag/   archive/<name> at the tip; worktree-guard imports it too
  merge-pr/      a merge commit
  prune-branch/  base pulled; branch deleted here and on origin; then its worktree
  approve/       PR n landed: approve-pr, archive-tag, merge-pr, prune-branch, in that order
  ship-pr/       an agent's finish: checks, push as <type>/<slug>, PR, worktree deleted
  land/          in-place files: committed on the base, then pushed to it or through a merged PR
```

- **Steps:** from any session, with no local branch or worktree: reviewer approval, archive tag
  at the PR head, merge commit, remote branch deleted, then the main checkout fast-forwarded only
  when git can without touching uncommitted files (never a stash or reset; otherwise skipped,
  with the reason). Each is skipped when done, so a stopped run is rerun as is; nothing is undone
  on failure. Each step's skill holds the fix for its own stops.
- **The end:** run in the linked worktree that holds the work, it leaves only the
  archive tag: the branch deleted, the main checkout fast-forwarded, then the worktree deleted,
  last (nothing can run in its folder after it), through worktree-guard, so its record, its
  owner and the session's binding go too. It is kept, as a `skipped:` line, in a repo whose
  flow is off, when the guard did not make it, while another live session owns it, or while it
  holds uncommitted files or a commit on no remote. A worktree holding other work is untouched,
  and so is the PR's own while it holds uncommitted files or commits the PR lacks.
- **`ship-pr`:** `agent-flow ship-pr` is the agent's own finish, before the person reviews: in the worktree
  `worktree new` made (no branch) it runs the checks (the commands of the repo's `AGENTS.md`
  Verify block), pushes HEAD as `<type>/<slug>`, opens the PR and deletes the worktree. It stops
  with no Verify block unless `--no-checks`, and, for a worktree whose name is not
  `<type>/<slug>` (made by `claude -w` or a subagent), unless `--work <type>/<slug>` names the
  branch. In a worktree `worktree pr <n>` made it pushes to that PR's own branch, fast-forward
  only, and opens no PR. It makes no archive tag: `approve <n>` tags the PR's head.
- **`land`:** for the scripts of tools that edit the main checkout in place, such as a note tool whose
  user reads the note in an editor before anything is committed. `land commit` makes one commit of
  exactly the approved files on the base branch; `land push --direct` sends it to origin's base, and
  `land push --pr <type>/<slug>` pushes it as a new branch, opens the PR and runs `approve`. Nothing
  leaves the machine before `push`. In a repo whose flow is on it takes only the in-place paths. It has
  no skill: a tool calls it, reads its JSON, and owns the review. `agent-flow land plan` tells
  that tool what would stop a landing while the person is still reading. The rules are in the docstring of
  `features/git/land/scripts/land.py`.
- **Stacked:** `worktree new <type>/<slug> --on <type>/<slug>` starts from another work's pushed
  branch and records it; `ship-pr` opens the PR against it. `approve` refuses any PR whose base
  is not the default branch; after a merge it points the PRs above at the merged branch's base.
- **The reviewer:** GitHub refuses self-approval, so each repo names its own reviewer login,
  cached in `git config --local approve.reviewer`. None cached: exit 3, and the agent asks
  the user and reruns with `--reviewer LOGIN`. A login is cached only once it has a `gh auth`
  token, is not the PR's author, and can read the repo. The script never invites an account;
  `agent-flow git reviewer [LOGIN | --unset]` shows, sets or clears it.
- **The record:** an annotated `archive/<branch without its first segment>` tag at the branch
  tip, pushed before the merge commit, in the one format `archive-tag` owns: the commits' date
  span, the PR title, "merged and deleted", and a `PR:` line. A name taken by another commit
  gets the date; a tag already at the tip is reused.
- **`--dry-run`** prints each change it would make; read-only commands still run. A dry run of
  `approve <n>` fetches nothing, since a fetch writes refs.

## Terms

- **Worktree flow:** main checkout, worktree, work name, flow switch, in-place paths, owner, first-edit gate, cap
  and leftover are defined in worktree-guard's docstring (`features/worktree-guard/scripts/worktree_guard.py`),
  ship in ship-pr's (`features/git/ship-pr/scripts/ship_pr.py`). The design record (decisions D1 to D9,
  P1 to P4, A1 to A5, S1 to S4, with the options rejected) is in git history:
  `git log --diff-filter=D -- docs/plans/worktree-convention.md docs/plans/flow-switch-skill.md`, the
  commit before the deletion.
- **Label:** the line on an agent's row in Herdr's sidebar, type › status › result: what the
  prompt is for, whose move it is, and what the move is when it is the person's
  (`execute › wait › ask`). The `herdr-title` hook sets it; see `skills/herdr-title/SKILL.md`.
