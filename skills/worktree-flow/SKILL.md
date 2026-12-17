---
name: worktree-flow
description: Toggle this repository's worktree flow on or off, after the person's yes in a macOS dialog or at their terminal.
disable-model-invocation: true
---

# Worktree flow

worktree-guard's flow switch decides whether worktree-guard gates a repo: on, each task works in its own
worktree (the `worktree-guard` skill); off, the default, plain git. This skill is the only way to
flip it, and the person's invoking it is the only reason to.

1. Run `python3 <this skill's folder>/../../features/worktree-guard/scripts/worktree_flow.py` from the repo (`--repo DIR` for
   another one). It asks "Turn the worktree flow on|off in <repo>?" and flips the switch only on the
   person's yes: on macOS an OK in a dialog; on Linux, the code it shows, typed at the terminal it
   runs in. The yes is the person's: run the script and let it ask, once, and never answer it for
   them. Allow the command 90 seconds (the shell tool's timeout, where it has one): it waits 60.
2. Report the line it prints: `flow: on|off in <repo>`, or, exit 1, `unchanged` with the reason
   (no, no answer within a minute, or nowhere to ask). On Linux an agent's shell usually has no
   terminal: give the person the command the line names, to run in a terminal of their own.

**In-place paths.** When the person asks for them (`/worktree-flow --in-place "<globs>"`), run the
script with `--in-place "<globs>"` instead; `--in-place ""` clears them. It asks "Let agents edit
<globs> in place in <repo>?" the same way and prints `in-place: <globs>|none in <repo>`. Listed
main-checkout files then take file edits without a worktree (worktree-guard's "In-place paths").

Done when the person has the new state or the reason it stayed. `ai-dotfiles worktree list` shows
the state at any time.
