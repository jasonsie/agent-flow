---
name: ship-pr
description: "Finish the agent's own work in a worktree made by `worktree new` or `worktree pr`: run the repo's checks, push it as a new branch named type/slug (or onto the open PR's branch), open the PR (or update it), delete the worktree. Use when the task in such a worktree is done and committed, or when an `ai-dotfiles ship-pr` run stopped. Not for the user's 'approve', 'land it' or 'ship it' (those are the approve skill)."
---

# Ship

For the agent, once its task is done and committed in the worktree `ai-dotfiles worktree new
<type>/<slug>` made. The person then reviews the PR and says "approve <n>" (`approve` skill).

1. **Commit** per the `small-commits` skill. Nothing tracked may be left uncommitted.
2. **Write the PR body** per the `matt-pr` skill (`pr` in an install without agent-setup) to a file in the scratchpad; pick a
   `type(scope): outcome` title.
3. **Run, from inside the worktree**, `ai-dotfiles ship-pr --dry-run --title "<title>" --body-file
   <file>`, read the plan, then the same without `--dry-run`.
4. **Report** its link line (`shipped <url>`). Then go back: Claude Code, call `ExitWorktree`
   with action `keep` (or `cd` to the main checkout the last line names); the other CLIs need
   nothing. Your next first edit starts a new task: name it with `worktree new`.

`ship-pr` runs, in order, each step skipped when already done:

| Step | What |
|---|---|
| preflight | no tracked changes; commits ahead of the base: the default branch, or a stacked worktree's recorded base |
| checks | the commands of the repo's `AGENTS.md` "Verify" block, run in the worktree; a repo with no Verify block stops here unless `--no-checks` |
| push | HEAD as the new branch `<type>/<slug>` (the work name); a branch of that name already on origin at another commit is refused |
| pr | the PR against that base (`open-pr`); one already open is reused |
| worktree | deleted once the PR exists, by `worktree shipped`; your session's record of it is cleared |

## Stacked work

Stack only when a task needs another's unlanded work, or edits the same lines or files;
otherwise start from the default branch. Ship the lower task first, then name the upper one
`ai-dotfiles worktree new <type>/<slug> --on <the lower one's type>/<slug>` and ship it as usual:
its PR opens against the lower branch and shows only its own commits. Say in the PR body which
PR it sits on. The person lands them bottom up: `approve` refuses the upper PR while the lower
one is open; once it lands, GitHub points the upper PR at the default branch.

## Fixing an open PR

In a worktree `ai-dotfiles worktree pr <n>` made, the same command, with no `--title` or
`--body-file`: `ship-pr` pushes to the PR's own branch, so the PR updates and no new PR opens, then
deletes the worktree. Only this worktree may push to a branch already on origin, and only as a
fast-forward of it: if the branch moved on, fetch it, merge or rebase it in, commit and rerun. A
PR no longer open, or no commit on top of the branch, stops the run.

## When it stops

The message names the step, e.g. `ship-pr stopped at checks: ...`; nothing is undone.

- **preflight, the work name is not `<type>/<slug>`**: the worktree was made by `claude -w foo` or
  by a subagent, so its name is Claude's, never a branch. Rerun with `--work <type>/<slug>`.
- **preflight, the base is gone from origin and has not landed**: its PR was closed, or its
  commits rewritten before the merge. Start again with `worktree new`, `git cherry-pick` your own
  commits there and ship from there; ask the user before removing this worktree. (A base that
  landed as it was is not a stop: the PR opens against the default branch.)
- **checks**: the message names the failing command, its failing lines and the file with its full
  output. Fix it in the worktree, commit, rerun. A test that passes on its own is flaky: open an
  issue naming it. Nothing was pushed. "No Verify block": the repo has no checks to run; ask the user whether to
  add one or ship with `--no-checks`.
- **push (a PR fix), the branch moved on or origin refused**: origin's branch holds a commit this
  worktree lacks, or it is protected. Nothing is deleted; fix the cause and rerun.
- **push (new work), "origin already has" the branch**: the name is taken. Run `ai-dotfiles
  worktree new` with another `<type>/<slug>`, `git cherry-pick` this worktree's commits there and
  ship from there. This worktree stays: ask the user before removing it (`worktree rm`
  archive-tags it).
- **pr**: see `open-pr`; the branch is pushed, rerun once fixed.
- **worktree, kept**: the PR is open but the worktree holds uncommitted files or a commit on no
  remote. Deal with it, then `ai-dotfiles worktree shipped <folder>`, which deletes it with no
  archive tag (`rm` would add one before `approve` makes its own).

The archive tag is not made here; `approve <n>` makes it at the PR's head.
