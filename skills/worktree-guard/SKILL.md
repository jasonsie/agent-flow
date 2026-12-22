---
name: worktree-guard
description: Name work and edit in its own worktree, and clear linked worktrees. Use when a worktree-guard message says to name this work or that a worktree belongs to another session, when work in a .claude/worktrees/ folder is done, or when the user asks about agents' linked worktrees (new, list, rm, release, share).
---

# Worktree guard

A repo that is off gets nothing from the guard: every edit passes, with no owner and no
message. In a repo that is on (see Flow switch), each task has a worktree and each worktree
one session, its owner; another session's edit there is refused. The hook in
[scripts/worktree_guard.py](../../features/worktree-guard/scripts/worktree_guard.py) does the gating, and its docstring
defines the terms (main checkout, worktree, work name, flow switch, owner, first-edit gate,
cap, leftover); this skill is what a session does.

## Commands

`agent-flow worktree new | pr | shipped | list | done | rm | prune | release | share`; `--help`
describes each. `shipped` is what `ship-pr` runs; `approve`, run inside a worktree, deletes it the
same way once its PR is merged. `release` (clear a stale owner) and `share` (let every session
edit a worktree) are the person's, run in a terminal, as is `--over-cap` on `new` and `pr`. So is
`rm --force` on a worktree another live session owns or one holding uncommitted files, even the
agent's own. The guard refuses all of them from an agent, so ask the user. An agent may still
`rm --force` its own clean worktree, or an unowned one with only unpushed commits (the archive tag
keeps them).

The guard also refuses, from an agent, the other ways to delete a worktree it looks after (one git
lists as live that the guard made, which has its record, or that another live session works in):
`git worktree remove`, `move` or `mv` of one, and a recursive `rm` of one, of `.claude/worktrees`
or of `.claude` holding such worktrees (a folder inside a worktree is fine). Use `agent-flow
worktree rm <name>`. A worktree no one works in that the guard did not make (Claude's own `agent-x`),
a folder git lists as prunable that has no record under `.git/worktrees` and no live claim, `git worktree prune`, and a `.claude` without such worktrees
pass. A recursive `rm` fed by `xargs` is refused only where it can reach one. It reads `env -C`,
`eval`, backticks, a wrapper's options (`timeout 5`, `nice -n 5`, `--`) and zsh's `=rm` as the
shell runs them, and a path with a variable in it by the repo it sits in; `xargs` cannot hand
`rm --force` its names, so give the name directly. A word that begins with a `~` zsh expands and
bash does not (`~\/x`, `~"/x"`, `~$USER`) next to such a command is refused: spell the path out.
The names of `rm`, `mv` (every source) and `git worktree remove` are braced and globbed against
the folders there (dot names too after `shopt -s dotglob` or `setopt globdots`; braces that spell more
than 1024 words are refused), and `env -S`/`-P`, `caffeinate` and `$'...'` are read.
Not read, so they pass: `find -delete`, a glob after a variable (`"$PWD"/.cl*`) or in a `cd`
(`cd .cl* && ...`), a `{1..3}` range, dotglob set some other way (`bash -O dotglob`), and a wrapper not named here (`flock`, `setsid`).
A path through a symlink to a worktree is read as the worktree and refused.
A worktree git cannot read (its `.git` is gone) is removed only by a person's `worktree rm <name> --force`: without it, and in `prune` and the sweep, it is kept and named; an agent's `--force` is refused. The person's `--force` tags the commit its record's HEAD holds (when no ref has it) before removing, or says that no HEAD could be read.

## Where the work shows

Claude Code's and Antigravity's status lines show the work name while the session has a worktree.
Pi's footer shows it as the `worktree` status. Codex's footer cannot follow a steered session (it
keeps showing the main checkout), so on the session's next tool call after a worktree is made or
deleted the guard tells Codex in one line. Not an error: the notice is how Codex shows it.

## Flow switch

The person flips it with `/worktree-flow` (the `worktree-flow` skill), never an agent on its
own. `list` shows `flow: on|off`. Reads pass the first-edit gate. The edited file's repo
decides, wherever the session started; a file outside git is never gated.
In a repo that is on, only the main checkout and the worktrees under `.claude/worktrees/` are gated
or claimed; a linked worktree elsewhere (Codex's or Antigravity's app makes them) is left alone.

**In-place paths.** The person may also list, with `/worktree-flow --in-place "<globs>"`, main-checkout
files that a file-edit tool writes without a worktree (`worktree-guard.inPlace`; `*` crosses `/`; never
`.git` or `.claude`). Such an edit passes the first-edit gate, claims nothing and is never steered into
the session's worktree. Git commands that change the main checkout stay gated: a tool built for in-place
work lands those files from its own script, through `agent-flow land`, once the person has approved them.
An agent never sets the paths.

## Name the work (first edit, repo on)

1. **Name it.** Run `agent-flow worktree new <type>/<slug>` (for example
   `fix/prune-worktrees`; lowercase letters, digits, hyphens). It fetches origin and makes
   `.claude/worktrees/<type>-<slug>` detached at origin's default branch (or, with `--on`,
   another work's branch: see Parallel work), with no local
   branch, and copies the files `.worktreeinclude` lists. A name taken by that folder, a
   local branch or an origin branch is refused: pick another.
2. **Enter.** The session owns the worktree. Claude Code: call `EnterWorktree` with the path
   the command prints. Codex, Pi and Antigravity: calls that name files in the main checkout
   are moved into the worktree for you; name files by their paths there.
3. **Work there only.** Edit, test and commit in the worktree, on its detached HEAD. The
   main checkout is never edited by an agent, and another session's worktree is refused.
4. **Finish.** Done and committed: run the `ship-pr` skill (`agent-flow ship-pr`). It runs the
   repo's checks, pushes the work as the branch `<type>/<slug>`, opens the PR and deletes
   the worktree; your session is then back in the main checkout, and your next first edit
   starts a new task. The person reviews the PR and lands it with `approve <n>`.
5. **Gone for good.** Work that was never shipped: `list` shows a worktree with no branch as `<type>/<slug> (no branch)`;
   `rm` tags its tip `archive/<slug>`, and refuses unpushed or uncommitted work without
   `--force`; from an agent the guard refuses that when another live session owns it or it holds
   uncommitted files.

## Parallel work

Agents build faster than the person lands PRs, and a worktree not shipped has no branch and
no PR: once its session ends, only `list` knows it. So:

- **Cap.** The guard enforces it: with three worktrees of this repo not yet shipped (the number
  is in [limits.json](../../features/worktree-guard/limits.json)), `new`, `pr` and Claude Code's own creation refuse another
  and list them, each with why it counts and what to do. Not shipped: nothing pushed yet,
  commits on no remote (also after a push), or uncommitted files; an untouched `worktree pr`
  checkout does not count. Ship your own; leave alone one
  another session works in; one no session owns, take over or `rm`, but one holding work is
  taken over and shipped, not removed unless the user says so. `--over-cap` passes it once and
  is the person's.
- **Build on main, stack when you must.** Stack a task only when it needs another's unlanded
  work, or edits the same lines or files. Ship the lower one first (`ship-pr`), then
  `agent-flow worktree new <type>/<slug> --on <the lower one's type>/<slug>`: it starts from
  that branch on origin, so a base never pushed is refused. `ship-pr` opens the PR against it,
  and `approve` refuses it until the base PR has landed. Never start a worktree on one not
  shipped. A base that gets new commits is merged or rebased in by hand.
- **One worktree per task**, never one per checkpoint.
- **End shipped.** Before the session's last reply, its worktree is shipped (`ship-pr`); work
  not finished ships its finished part, with what is left in the PR body. A draft worth
  keeping is committed and shipped, never left uncommitted.
- **Close what is replaced** in the same session: the issue or PR a new one supersedes.

## Fix an open PR

A first edit with no PR named is a new task. To change a PR that is open, run `agent-flow
worktree pr <n>` instead of `new`: it fetches origin and makes `.claude/worktrees/<branch>`
(slashes become hyphens) detached at the PR's remote branch, with no local branch, bound to your
session as `new` does (enter it the same way). A PR that is not open or comes from a fork is
refused. Commit there, then run the `ship-pr` skill: it pushes to the PR's branch, so the PR
updates, and deletes the worktree. A push that origin refuses, or a branch that moved on, stops
the run and deletes nothing.

Run `new` and `pr` as their own commands in the shell, not inside a script or a quoted string: the hook
that binds the worktree to your session reads the command line. Run by hand (no session
bound), it still makes the worktree and prints its path; the first edit there claims it.

## Leftovers

When a worktree is made, and when a session ends, the guard deletes the leftovers that have
nothing to lose: no uncommitted or untracked files, and every commit on a remote-tracking ref
(pushed). One nobody has claimed yet is spared for an hour.
A session's end sweeps every repo that is on where it edited, claimed a worktree or ran `worktree
new` or `pr`.
Anything else stays, and `list` marks it `LEFT BEHIND: owner gone, 2 commits not pushed, 1 file
uncommitted`.

- **Take it over.** Enter it (Claude Code: `EnterWorktree` with its path) and make your first
  edit there: you own it, and the guard names the uncommitted files and unpushed commits you
  now hold. Finish or discard them, then push.
- **Or drop it.** `agent-flow worktree rm <name>` archive-tags its tip as `archive/<name>`,
  then deletes it; it refuses unpushed or uncommitted work without `--force`; the guard refuses `--force`
  from an agent where another live session owns it or it holds uncommitted files.

## Claude's own worktrees

The plugin adds Claude Code `WorktreeCreate` and `WorktreeRemove` hooks (Claude Code only;
no other CLI has them). `claude -w <name>`, `EnterWorktree` with a name and a subagent's
`isolation: worktree` then ask the guard for the worktree:

- **Repo on:** our shape, as `new` makes it: `.claude/worktrees/<name>` detached at freshly
  fetched origin's default branch, no local branch, `.worktreeinclude` copied, owned by the
  session. Remove deletes the folder and its record; commits it made stay under an
  `archive/<name>` tag.
- **Repo off, or any other repo:** what Claude does itself, so nothing changes there:
  `.claude/worktrees/<name>` on a new branch `worktree-<name>` from the session's HEAD.
  Remove deletes the folder and that branch.
- The hook is global, so it runs in every repo. Outside git, or with a name that is not a
  plain folder name, it fails with the reason on stderr and no path; Claude reports the failed
  creation. Asking again for a name that exists returns that worktree untouched.
- Claude does not call remove for a subagent's or a workflow's worktree; they stay until
  someone removes them (`prune`, `rm`).

Desktop's Worktree toggle stays off, since its worktrees are not known to pass through the hook:
use `worktree new` from a session started in the repo instead.

## Messages

- **Uncommitted changes already there** when you first edit an unowned worktree: leave them
  out of your commits unless your task is to finish them.
- **"belongs to ... session"**: another live session owns that worktree; do not edit it, work in
  your own (`worktree new`).
- **"worktree-guard failed ... not protected"**: that edit ran unguarded; say so in your reply.
- The guard sees file-edit tools and git; in a repo that is on, change files through those
  rather than `sed -i`, redirects or generators.

## Older agent worktrees

The guard used to move a second session's first edit into `.claude/worktrees/<cli>-<session>`
on branch `agent/<cli>-<session>`. It no longer makes them; ones already there stay and are
the person's to clear:

- `agent-flow worktree list` shows them; from inside one, `agent-flow worktree done
  "<one-line description>"` records its summary.
- `agent-flow worktree rm <name>` archives the branch as `archive/<name>` (the description
  becomes the tag's), then deletes worktree and branch; merge the branch first
  (`git merge <branch>` in the main checkout), or it refuses an unmerged one without `--force`.
  `prune` removes every merged, clean, unowned one.
