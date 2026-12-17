---
name: approve
description: "Land a PR the user has reviewed and said 'approve 57' to, from any session; run in the work's own linked worktree, it deletes that worktree last. Use when the user says 'approve', 'approve 57', 'land it' or 'ship it', or when an `ai-dotfiles approve` run stopped and has to be resumed."
---

# Approve

The user reviewed PR #n and said "approve <n>". [scripts/approve.py](../../features/git/approve/scripts/approve.py) lands it
as `ai-dotfiles approve <n>`, running the git step skills in order. The reviewer account approves,
the archive tag is made at the PR's head, the PR is merged by merge commit, the remote branch is
deleted, and the main checkout is fast-forwarded only when git can do it without touching
uncommitted files (never a stash or reset; otherwise the `main` line says `skipped:` and why).
A local branch of the PR's name, such as one made in a worktree `ship-pr` has since deleted, is
deleted too (`prune`) when no worktree has it checked out and its tip is merged or archive-tagged;
otherwise the `prune` line says `skipped:` and why. Nothing else local changes, unless the run is
in PR n's own worktree (below). Each step is skipped when done.

A bare "approve" names no PR: take the one this conversation shipped, else ask which. In a repo
whose flow is off, "approve" of uncommitted work on a branch is the review: commit it
(`small-commits`), write the PR body (the `matt-pr` skill; `pr` in an install without agent-setup), run `ai-dotfiles git push`, then `ai-dotfiles git pr
--title "<title>" --body-file <file>`, and land the PR it prints with `approve <n>`.

Run in the linked worktree that holds the work, it leaves only the archive tag: the branch deleted
(`prune`), the main checkout fast-forwarded (`main`), then the worktree deleted, last
(`worktree`). worktree-guard deletes it only when it made it in a repo whose flow is on, no other
live session owns it, and it holds nothing origin lacks; otherwise the `worktree` line says
`skipped:` and why. A worktree holding other work is never touched, nor is PR n's own while it
holds uncommitted files or commits the PR lacks: its branch and folder stay.

## On "approve <n>"

Run `ai-dotfiles approve <n> --dry-run`, read the plan, then the same without `--dry-run`.
Report its `landed` line (the PR URL) and any `skipped:` line. A last line `Back in ...` means
the session's worktree is gone: Claude Code, call `ExitWorktree` with action `keep` (or `cd`
to the main checkout it names). A stop is resumed as below.

## When it stops

The message names the step, then the command when one failed, e.g. `approve stopped at merge:
gh pr: …`. Open that step's skill for the fix, then rerun the same command; the steps already
done are skipped. Nothing is undone. The run needs `git` and an authenticated `gh`.

| Step | Skill |
|---|---|
| reviewer, review | `approve-pr` (exit 3: ask the user for the reviewer login) |
| tag | `archive-tag` |
| merge | `merge-pr` |
| branch, prune | `prune-branch` |

The steps are reviewer, review, tag, merge, branch (remote branch deleted) and main
(fast-forward), with prune before main and worktree after it in PR n's own worktree; rerun
`ai-dotfiles approve <n>`.

A stop at `base` means the PR's base is not the default branch, usually another work's branch it
is stacked on: land that one first. If it has landed, was closed or has no PR, the message gives
the `gh pr edit` command that retargets this PR; ask the user before retargeting off a base that
never landed, since its commits then join this PR. The default branch is read from `origin/HEAD`
(`git remote set-head origin -a` sets it). Landing a base prints `retarget` lines for the PRs
stacked on it.

A `worktree` line with `skipped:` is not a stop: the PR has landed. Say why the folder stays;
once it is clean, `ai-dotfiles worktree shipped <folder>` deletes it, with no second tag.
