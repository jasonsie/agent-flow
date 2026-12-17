---
name: prune-branch
description: "After a merge, check out the base, pull it, and delete the branch locally and on origin; run in a linked worktree, delete that worktree too, last. Use when a merged branch or its worktree is left behind, or when an approve run stopped at prune."
---

# Prune branch

Tag the branch first (`archive-tag`): a deleted branch is kept nowhere else. Then run
`ai-dotfiles git prune` while on the merged branch. It checks out the base, pulls it
fast-forward, and deletes the branch locally and on origin, skipping what is gone already.

**"neither in origin/main nor under an archive tag"**: the branch, here or on origin, holds a
commit that the delete would lose, so the run stopped with nothing deleted. Do what the message
says (pull origin's commits in when it names origin's branch), tag with `ai-dotfiles git tag`
(`--unmerged` when the branch never merged), then rerun.

`approve <n>` run outside PR n's worktree deletes a local branch of the PR's name the same way
(`prune      local branch <name> deleted`), and leaves it, with a `skipped:` line, while a worktree
has it checked out or its tip is neither merged nor archive-tagged. Such a branch is what is left
when someone ran `git switch -c` in a worktree that `ship-pr` then deleted. A dry run fetches nothing and does not
make this check.

Run in a linked worktree, it detaches there instead, fast-forwards the main checkout when git
can, and deletes the worktree last, so only the archive tag is left. worktree-guard keeps it,
as a `skipped:` line with why, unless the guard made it in a repo whose flow is on, no other
live session owns it, and it holds nothing origin lacks. Deleted: go back as the last line says
(Claude Code: `ExitWorktree` with action `keep`).
