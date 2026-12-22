#!/usr/bin/env python3
"""worktree-guard: a repo that is on works through worktrees, one per task, one session each.

  worktree-guard list   [--repo DIR]                  linked worktrees: owner, branch, merged, left behind
  worktree-guard done   DESCRIPTION [--path DIR]      a linked worktree's one-line summary
  worktree-guard rm     NAME [--force] [--repo DIR]   archive tag, then remove worktree and branch
                                                      (--force, people only: another live session's, or uncommitted;
                                                      agents use this, not `git worktree remove` or `rm -r`)
  worktree-guard prune  [--repo DIR]                  rm every merged, clean, unowned one
  worktree-guard new    <type>/<slug> [--on <type>/<slug>] [--repo DIR]
                                                      a detached worktree from origin's default branch,
                                                      or, stacked, from another work's pushed branch
  worktree-guard pr     <n> [--repo DIR]              a detached worktree on open PR <n>'s branch, to fix it
                                                      (--over-cap on either, people only: past the limit)
  worktree-guard shipped NAME [--repo DIR]            delete a pushed worktree whose PR is open (ship-pr runs it)
  worktree-guard release [PATH]                       clear a worktree's owner (people only)
  worktree-guard share   [PATH]                       let any session edit it (people only)

The flow, in a repo that is on: a session's first edit stops at the first-edit gate; `new`
makes its worktree; it edits, tests and commits there only; ship-pr pushes it as the branch
<type>/<slug>, opens the PR and deletes the worktree; a change to an open PR starts with `pr <n>`;
the person lands it with `approve <n>`. Why: sessions working at once never touch each other's
files, and finished work ends as a PR (in-place files excepted, below). No local branch exists while working, so one piece
of work never has a worktree and a branch at once.

Terms (ship is ship-pr's: features/git/ship-pr/scripts/ship_pr.py):
  main checkout   the repo's own folder, the one the person's editor opens; in a repo that is
                  on, no agent edits it outside its in-place paths
  worktree        a linked working folder of the repo (git worktree add); the guard's are
                  .claude/worktrees/<type>-<slug>, detached, with no local branch
  work name       <type>/<slug> (fix/prune-worktrees), picked by the agent at its first edit:
                  the worktree's folder and, once shipped, the PR's branch
  flow switch     git config --local worktree-guard.flow true; unset is off, the default. Per
                  repo: nothing committed, unseen by cloud sessions. Only the person's
                  /worktree-flow flips it; the guard refuses an agent's write of the key
  owner           the session that claimed a worktree, from its first edit there until it ends
                  or its process is gone; another live session's edit there is refused
  first-edit gate an edit of a file in the main checkout, or a git command that changes it, is
                  stopped with "name this work"; only the main checkout and .claude/worktrees/
                  are gated or claimed
  in-place paths  git config --local worktree-guard.inPlace: globs (`*` crosses `/`) of main-
                  checkout files a file-edit tool may write without a worktree, never under .git
                  or .claude; git commands there are still gated: a tool built for in-place work
                  lands those files, and no others, with `agent-flow land` once the person has
                  approved them. Only /worktree-flow --in-place sets them, after the person's yes
  cap             at most ../limits.json's count of worktrees not shipped (nothing pushed,
                  commits on no remote, or uncommitted files; an untouched `pr` checkout does
                  not count): at it `new`, `pr` and Claude Code's WorktreeCreate refuse another.
                  The person passes it once with --over-cap; an unreadable limit is not checked
  leftover        a linked worktree whose owner is gone

The CLIs' hooks reach the guard through the door (`agent-flow hook`, lib/door.py), which calls
hook(event) before edits and shell commands, when a session ends, and for Claude Code's own
worktrees; ../feature.json says which events, per CLI. A cloud session runs none of it: the session
already works alone on its own branch, and the guard's records belong to a Mac.

A repo that is off (the default) gets nothing: every edit passes, with no owner, no move and no
message, and Claude's own worktrees there are left alone (a worktree the guard made earlier keeps
its guard against a raw removal). The guard no longer moves a clashing session into an agent/<cli>-<id8> worktree; ones
made before can still be listed and removed. An edit is a file-edit tool or a git command that
changes the working tree or the index. Subagents share their parent's ownership. A failure never
blocks an edit; it says the edit was not protected.

In a repo whose flow is on, the first-edit gate asks the agent to name the work with
`agent-flow worktree new <type>/<slug>`. That fetches origin and makes .claude/worktrees/
<type>-<slug> detached at origin's default branch, with no local branch. The hook notes which
session is about to run it (naming/<CLI pid>.json); the command finds the note by its own pid or
an ancestor's, claims the worktree for that CLI process and records it in the session's state,
so Claude is told to call EnterWorktree and Codex, Pi and Antigravity are steered. Another
session's worktree is refused. The edited file's repo decides, wherever the session started; a
file outside git is never gated.

Leftovers: when the guard makes a worktree, and when a session ends, it removes the leftovers
that have nothing to lose: no uncommitted or untracked files, and every
commit on a remote-tracking ref. A worktree nobody has claimed yet is left alone for an hour. The
rest are never removed automatically: `list` marks them LEFT BEHIND with counts, a new session that
edits there takes them over, and `rm` archive-tags before deleting.

Codex and Pi, which have no status line that follows a steered session, hear it on their next tool
call when the session's worktree was made or deleted: Codex as a line of its own (systemMessage), Pi
as the work name for its footer status (or none).

Claude Code's own worktrees (`claude -w`, EnterWorktree with a name, subagent isolation) go through
its WorktreeCreate and WorktreeRemove hooks. In a repo that is on they are made in the same shape
as `new` makes them; in any other repo exactly as Claude makes them (.claude/worktrees/<name> on
branch worktree-<name> from HEAD), so the global hook changes nothing there.

State: $WORKTREE_GUARD_STATE, else ~/.local/state/agent-flow/worktree-guard/ (claims/ per
worktree, sessions/ per session). The CLIs' hook formats live in the repo's
scripts/agent_hooks.py. Python 3.11+, stdlib only.
"""
from __future__ import annotations

import argparse
import contextlib
from dataclasses import replace
import fcntl
import fnmatch
import functools
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

SKILL = Path(__file__).resolve().parent.parent
LIMITS = SKILL / 'limits.json'  # not in feature.json, whose keys are checked strictly
sys.path.insert(0, str(SKILL.parents[1] / 'scripts'))
import agent_hooks  # noqa: E402  (the CLIs' hook formats, in the repo's scripts folder)
from agent_hooks import Deny, Note, Rewrite, Shown  # noqa: E402
sys.path.insert(0, str(SKILL.parent / 'git' / 'scripts'))
import git_run  # noqa: E402  (the git bundle's runner)
git_run.use('archive-tag')
import archive_tag  # noqa: E402  (the one archive format, shared with approve)
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'lib'))
import shell_reader  # noqa: E402  (reads a command line: the one reader small-commits uses too)
import adapters  # noqa: E402  (what differs between the CLIs)

ENV = 'WORKTREE_GUARD_STATE'
DEFAULT_STATE = '~/.local/state/agent-flow/worktree-guard'
KEEP_SECONDS = 30 * 24 * 3600
SESSIONS = agent_hooks.Store(ENV, DEFAULT_STATE, KEEP_SECONDS, 'sessions')
LINKED = Path('.claude/worktrees')
FLOW_KEY = 'worktree-guard.flow'  # local git config: `true` when the repo works through worktrees
IN_PLACE_KEY = 'worktree-guard.inPlace'  # local git config: globs of main-checkout files agents may edit in place
NEVER_IN_PLACE = ('.git', '.claude')  # the repo's own records and the guard's worktrees, whatever the globs say
GIT_CHANGES = frozenset(
    'add am apply checkout cherry-pick clean commit merge mv pull rebase reset restore revert rm stash switch'.split())
GIT_OPTIONS_WITH_VALUE = frozenset(('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env'))
WRAPPERS = frozenset(('sh', 'bash', 'zsh', 'dash', 'fish', 'ksh', 'env', 'timeout', 'gtimeout', 'nice', 'nohup'))
WORK_NAME = re.compile(r'[a-z][a-z0-9]*/[a-z0-9][a-z0-9-]*')  # <type>/<slug>
FETCH_SECONDS = 120
HOOK_FETCH_SECONDS = 40  # Claude's create hook has 60 s in all
CLAUDE_BRANCH = 'worktree-'  # the branch Claude's own default puts a worktree on: worktree-<name>
FOLDER_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
NAMING_SECONDS = 600  # how long the hook's note of a `worktree new` call stays good
NAMING_KEEP_SECONDS = 3600  # after this a note is deleted, used or not
UNCLAIMED_SECONDS = 3600  # a worktree nobody has claimed yet is left alone this long: its first edit is coming
PERSON_ONLY = frozenset(('release', 'share'))  # worktree commands a person runs
FORCE_NOTE = ('--force removes it anyway; from an agent the guard refuses it when another live session '
              'owns it or it holds uncommitted files.')
STDIN_ARGS = '<stdin>'  # stands in a command's arguments for the ones `xargs` adds, which nobody can read
XARGS_VALUED = frozenset(('-n', '-I', '-P', '-L', '-s', '-d', '-E', '-a', '--max-args', '--max-procs', '--max-lines',
                          '--replace', '--delimiter', '--eof', '--arg-file', '--max-chars'))  # xargs options with a value
UNREADABLE = "xargs would give rm --force names the guard cannot read: run it directly, with the worktree's name"
OVER_CAP = '--over-cap'  # the option of `new` and `pr` that only a person gives
SEPARATORS = frozenset(';&|()\n')
GUARD_NAMES = frozenset(('worktree-guard', 'worktree_guard', 'worktree-guard.py', 'worktree_guard.py'))
COMMAND_NAMES = frozenset(('agent-flow', 'commands.py'))  # bin/agent-flow, and what it starts
SHELLS = frozenset(('bash', 'sh', 'zsh', 'dash'))
GIT_VALUED = frozenset(('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env'))  # git options with a value
CONFIG_READS = frozenset(('--get', '--get-all', '--get-regexp', '--get-urlmatch', '--get-color', '--get-colorbool',
                          '-l', '--list', 'get', 'list'))  # a `git config` that only reads



def state_root():
    return Path(os.environ.get(ENV) or DEFAULT_STATE).expanduser()


# --- processes ---------------------------------------------------------------------------

def process_table():
    """{pid: (parent pid, command name)} for every process."""
    run = subprocess.run(['ps', '-A', '-o', 'pid=,ppid=,comm='], capture_output=True, text=True)
    table = {}
    for line in run.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            table[int(parts[0])] = (int(parts[1]), Path(parts[2]).name if len(parts) > 2 else '')
    return table


def lineage(table, pid):
    """pid's parent, grandparent, ... up to (not including) init."""
    found = []
    while pid in table and len(found) < 64:
        pid = table[pid][0]
        if pid <= 1:
            break
        found.append(pid)
    return found


def cli_pid(table, given=None):
    """The CLI process this hook runs for: the extension says (Pi), or the first ancestor that
    is not a shell, a wrapper or Python."""
    if given:
        return given
    for pid in lineage(table, os.getpid()):
        name = table.get(pid, (0, ''))[1]
        if name not in WRAPPERS and not name.lower().startswith('python'):
            return pid
    return os.getppid()


def started(pid):
    run = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)], capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ''


def alive(claim):
    pid = claim.get('pid')
    if not isinstance(pid, int) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    if not claim.get('started'):
        return True
    # Only a start time ps reads and that differs proves the pid was reused; a failed read is no
    # evidence of reuse, and treating it as one makes a running owner look dead.
    now = started(pid)
    return not now or now == claim['started']


# --- git ---------------------------------------------------------------------------------

def git(cwd, *args, check=True):
    run = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True, text=True)
    if run.returncode:
        if check:
            raise RuntimeError(f'git {" ".join(args)}: {run.stderr.strip()}')
        return None
    return run.stdout.strip()


def worktree_of(path):
    """The worktree a path is in, or None outside git."""
    place = Path(path)
    while not place.exists():
        if place.parent == place:
            return None
        place = place.parent
    top = git(place if place.is_dir() else place.parent, 'rev-parse', '--show-toplevel', check=False)
    return Path(top).resolve() if top else None


def common_dir(worktree):
    return Path(git(worktree, 'rev-parse', '--path-format=absolute', '--git-common-dir')).resolve()


def main_of(worktree):
    common = common_dir(worktree)
    return common.parent if common.name == '.git' else worktree


def ours(worktree):
    """Whether the guard gates and claims `worktree`: the main checkout, or a linked worktree under
    `.claude/worktrees/`. A linked worktree elsewhere (Codex's or Antigravity's app makes them) is
    left to the app."""
    main = main_of(worktree)
    return worktree == main or worktree.parent == main / LINKED


def flow_on(worktree):
    """Whether the repo of `worktree` works through worktrees (/worktree-flow turns it on)."""
    return git(worktree, 'config', '--local', '--bool', '--get', FLOW_KEY, check=False) == 'true'


def in_place(path):
    """Whether a file-edit tool may write `path` in its repo's main checkout of a repo that is on:
    the person listed it in the in-place paths (/worktree-flow --in-place). Only file edits pass this
    way; a git command that changes the main checkout is still stopped."""
    worktree = worktree_of(path)
    if not worktree or worktree != main_of(worktree):
        return False
    try:
        rest = Path(os.path.realpath(path)).relative_to(worktree)
    except ValueError:
        return False
    if not rest.parts or rest.parts[0] in NEVER_IN_PLACE:
        return False
    globs = (git(worktree, 'config', '--local', '--get-all', IN_PLACE_KEY, check=False) or '').split()
    return any(fnmatch.fnmatchcase(rest.as_posix(), glob) for glob in globs)


def head_of(worktree):
    """(branch or None when detached, commit or None before the first commit)."""
    return git(worktree, 'symbolic-ref', '-q', '--short', 'HEAD', check=False) or None, \
        git(worktree, 'rev-parse', '-q', '--verify', 'HEAD', check=False) or None


def readable(worktree):
    """Whether git, asked inside `worktree`, answers for that worktree. Where its `.git` is gone git
    walks up and answers for the main checkout, which also hides the worktree's files."""
    top = git(worktree, 'rev-parse', '--show-toplevel', check=False)
    return bool(top) and Path(top).resolve() == Path(worktree).resolve()


def admin_dir(worktree):
    """The folder under the repo's .git/worktrees that records `worktree`, found by the folder it
    points back to; None when git has none (a folder that was never a worktree, or a pruned one)."""
    common = git(worktree, 'rev-parse', '--path-format=absolute', '--git-common-dir', check=False)
    for gitdir in sorted(Path(common, 'worktrees').glob('*/gitdir')) if common else ():
        try:
            if Path(gitdir.read_text().strip()).parent.resolve() == Path(worktree).resolve():
                return gitdir.parent
        except OSError:
            continue
    return None


def record_head(worktree):
    """The commit a worktree git cannot read was on, read through its record; None when it cannot be."""
    record = admin_dir(worktree)
    if record is None:
        return None
    return git(worktree, f'--git-dir={record}', 'rev-parse', '-q', '--verify', 'HEAD', check=False) or None


def changes_in(worktree):
    """How many files of a worktree are uncommitted. Where git cannot read the worktree (its `.git`
    is gone) it is asked through the worktree's record under .git/worktrees; with no record, every
    file counts (but the stale `.git`): the folder is kept unless a person forces its removal."""
    worktree = Path(worktree)
    if not readable(worktree):
        record = admin_dir(worktree)
        if record is None:
            return sum(1 for path in worktree.rglob('*') if path.is_file() and path != worktree / '.git')
        out = git(worktree, f'--git-dir={record}', f'--work-tree={worktree}', 'status', '--porcelain', check=False)
        if out is None:  # a record git cannot use: no better than none
            return sum(1 for path in worktree.rglob('*') if path.is_file() and path != worktree / '.git')
        return len(out.splitlines()) if out else 0
    out = git(worktree, 'status', '--porcelain', check=False)
    return len(out.splitlines()) if out else 0


def default_ref(worktree):
    ref = git(worktree, 'symbolic-ref', '-q', '--short', 'refs/remotes/origin/HEAD', check=False)
    if ref:
        return ref
    for name in ('main', 'master'):
        if git(worktree, 'rev-parse', '-q', '--verify', f'refs/heads/{name}', check=False):
            return name
    return None


def exclude(main):
    """Keep linked worktrees out of the main worktree's `git status` (local, never committed)."""
    path = common_dir(main) / 'info' / 'exclude'
    line = '/' + LINKED.as_posix() + '/'
    text = path.read_text() if path.exists() else ''
    if line not in text.splitlines():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + ('' if not text or text.endswith('\n') else '\n') + line + '\n')


def copy_included(source, target):
    """Copy the gitignored files `.worktreeinclude` lists (gitignore syntax), as Claude Code does."""
    patterns = source / '.worktreeinclude'
    if not patterns.is_file():
        return []
    listed = git(source, 'ls-files', '--others', '--ignored', f'--exclude-from={patterns}', check=False)
    if not listed:
        return []
    run = subprocess.run(['git', '-C', str(source), 'check-ignore', '--stdin'], input=listed,
                         capture_output=True, text=True)
    copied = []
    for name in run.stdout.splitlines():
        if (source / name).is_file() and not (target / name).exists():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target / name)
            copied.append(name)
    return copied


# --- what a tool call changes ------------------------------------------------------------

def git_changes(command):
    """The folders ('' for the current one) of the git commands in a shell command line that
    change a working tree or the index. A `cd <dir>` before them moves their base, so `cd repo &&
    git commit` names repo, not the current folder; a pipe, the background or a subshell keeps it
    to itself (lib/shell_reader.py tracks that). `-C` and an absolute `cd` resolve on top of it.
    Text in a heredoc is no command."""
    found = []
    for run in shell_reader.read(command):
        words, i = run.words, 0
        argv, moved = program_of(words)
        if argv[:1] == ['eval']:  # read as the shell reads its text
            for inner in git_changes(' '.join(argv[1:])):
                joined = os.path.join(run.folder, moved, inner)
                found.append(os.path.normpath(joined) if joined else '')
            continue
        while i < len(words):
            if Path(words[i].removeprefix('=')).name != 'git':
                i += 1
                continue
            j, where = i + 1, ''
            while j < len(words) and words[j].startswith('-'):
                if words[j] in GIT_OPTIONS_WITH_VALUE:
                    if words[j] == '-C' and j + 1 < len(words):
                        where = os.path.join(where, words[j + 1])
                    j += 2
                else:
                    j += 1
            sub = words[j] if j < len(words) else ''
            reading = sub == 'stash' and j + 1 < len(words) and words[j + 1] in ('list', 'show')
            if sub in GIT_CHANGES and not reading:
                base = where if os.path.isabs(where) else os.path.join(run.folder, moved, where)
                found.append(os.path.normpath(base) if base else '')
            i = j + 1
    return found


def commands(command):
    """[(name, arguments)] for each command a shell command line runs: first on the line or after
    `&&`, `;`, `|`, a newline or a parenthesis, behind `VAR=x`, `sudo`, `env`..., or inside
    `sh -c '...'`. The same words in a quote, a heredoc, a comment or an argument do not count.
    The arguments run to the end of the line, separators included."""
    return [(name, rest) for name, rest, _ in commands_in(command)]


WRAPPER_VALUED = {  # the options of a wrapper that take a value, which is not the program
    'timeout': frozenset(('-s', '--signal', '-k', '--kill-after')), 'gtimeout': frozenset(('-s', '--signal', '-k', '--kill-after')),
    'nice': frozenset(('-n', '--adjustment')), 'ionice': frozenset(('-c', '-n', '-p', '-P', '-u', '--class', '--classdata')),
    'stdbuf': frozenset(('-i', '-o', '-e', '--input', '--output', '--error')), 'sudo': frozenset(('-u', '-g', '-C', '-h', '-p', '-U')),
    'env': frozenset(('-u', '--unset', '-P')), 'caffeinate': frozenset(('-t', '-w'))}
ENV_SPLIT = re.compile(r'(?:-[iv0]*S|--split-string(?:=|$))(.*)', re.DOTALL)  # env's `-S 'words'`


def program_of(words):
    """(the words from the program on, the folder `env -C` or `env --chdir` moves it to, '' for none):
    `Command.argv` that also reads a wrapper's own options and `timeout`'s duration."""
    words, at, where = list(words), 0, ''
    while at < len(words):
        word = words[at]
        name = Path(word).name
        if shell_reader.ASSIGNMENT.match(word) or word in shell_reader.KEYWORDS:
            at += 1
        elif name in shell_reader.WRAPPERS or name in ('stdbuf', 'ionice', 'caffeinate'):
            at += 1
            while at < len(words) and words[at].startswith('-') and words[at] != '--':
                option, at = words[at], at + 1
                if name == 'env' and (split := ENV_SPLIT.match(option)):  # its string holds the next words
                    text = split[1]
                    if not text and at < len(words):
                        text, at = words[at], at + 1
                    words[at:at] = [part for run in shell_reader.read(text) for part in run.words]
                elif name == 'env' and option in ('-C', '--chdir') and at < len(words):
                    where, at = os.path.join(where, words[at]), at + 1
                elif name == 'env' and option.startswith('--chdir='):
                    where = os.path.join(where, option.split('=', 1)[1])
                elif option in WRAPPER_VALUED.get(name, ()) and at < len(words):
                    at += 1
            if at < len(words) and words[at] == '--':
                at += 1
            if name in ('timeout', 'gtimeout') and at < len(words):
                at += 1  # the duration
        else:
            break
    rest = list(words[at:])
    if rest and rest[0].startswith('=') and len(rest[0]) > 1:
        rest[0] = rest[0][1:]  # zsh's `=rm` runs /bin/rm
    return rest, where


def commands_in(command):
    """`commands`, each with the folder it runs in, relative to the shell's own ('' for that one):
    a `cd` or an `env -C` before it moves it. `eval` runs its text as a shell does; `xargs` runs
    its command with more arguments, marked `STDIN_ARGS`."""
    found = []
    for run in shell_reader.read(command):
        argv, moved = program_of(run.words)
        found += program_runs(argv, list(run.tail), os.path.join(run.folder, moved))
    return found


def program_runs(argv, tail, folder):
    """[(name, arguments, folder)] for one command: itself, or what `eval` or `xargs` runs."""
    while argv and (Path(argv[0]).name.startswith('python')
                    or Path(argv[0]).name in SHELLS and argv[1:2] and not argv[1].startswith('-')):
        argv = argv[1:]  # python3 script.py, bash script: the command is the script
    if not argv:
        return []
    name = Path(argv[0]).name
    if name == 'eval':
        return [(n, r, os.path.join(folder, f)) for n, r, f in commands_in(' '.join(argv[1:]))]
    if name == 'xargs':
        at = 1
        while at < len(argv) and argv[at].startswith('-') and argv[at] != '--':
            at += 2 if argv[at] in XARGS_VALUED else 1
        return program_runs(argv[at:], [STDIN_ARGS, *tail], folder) if at < len(argv) else []
    return [(name, argv[1:] + tail, folder)]


def guard_calls(command):
    """[(verb, arguments)] for each worktree command (`agent-flow worktree <verb> ...`, or the
    guard script with a verb) a shell command line runs, read as `commands` reads it."""
    return [(verb, args) for verb, args, _ in guard_runs(command)]


def guard_runs(command):
    """`guard_calls`, each with the folder it runs in (see `commands_in`)."""
    found = []
    for name, rest, folder in commands_in(command):
        if name in COMMAND_NAMES:
            if rest[:1] == ['worktree'] and rest[1:2]:
                found.append((rest[1], rest[2:], folder))
        elif name in GUARD_NAMES and rest[:1]:
            found.append((rest[0], rest[1:], folder))
    return found


def flow_writes(command):
    """Whether a shell command line runs a `git config` that sets or unsets the flow switch or the
    in-place paths (`worktree-guard.flow`, `worktree-guard.inPlace`, or their whole section). Reads,
    and `git -c` for one command, pass."""
    section, keys = FLOW_KEY.split('.')[0], {FLOW_KEY.lower(), IN_PLACE_KEY.lower()}
    for name, rest in commands(command):
        if name != 'git':
            continue
        end = next((n for n, t in enumerate(rest) if set(t) <= SEPARATORS), len(rest))
        words, at = rest[:end], 0
        while at < len(words) and words[at].startswith('-'):
            at += 2 if words[at] in GIT_VALUED else 1
        if words[at:at + 1] != ['config']:
            continue
        args = [word.lower() for word in words[at + 1:]]
        if CONFIG_READS & set(args):
            continue
        if keys & set(args) or (section in args and any('section' in arg for arg in args)):
            return True
    return False


def own_args(args):
    """A call's arguments up to the operator that ends it."""
    return args[:next((n for n, arg in enumerate(args) if set(arg) <= SEPARATORS), len(args))]


def person_only(command):
    """Whether a shell command line runs what only a person may: `release`, `share`, or a `new` or
    `pr` that passes the cap."""
    return any(verb in PERSON_ONLY or (verb in ('new', 'pr') and OVER_CAP in own_args(args))
               for verb, args in guard_calls(command))


def forced_removal_of(event):
    """Why a `worktree rm --force` in this shell call is the person's, or '': it would delete what
    another live session works in (one the calling session runs inside counts as its own, as in
    `take`), or any uncommitted files, even an agent's own: it could take a leftover over by writing
    one file. An agent's own clean worktree, and an unowned one with only unpushed commits (the
    archive tag keeps those), pass."""
    for verb, args, folder in guard_runs(event.command):
        args = own_args(args)
        if verb != 'rm' or '--force' not in args:
            continue
        if STDIN_ARGS in args:
            return UNREADABLE
        words, repo, skip = [], None, False
        for n, arg in enumerate(args):
            if skip:
                repo, skip = arg, False
            elif arg == '--repo':
                skip = True
            elif arg.startswith('--repo='):
                repo = arg.split('=', 1)[1]
            elif not arg.startswith('-'):
                words.append(arg)
        where = worktree_of(os.path.normpath(os.path.join(event.command_folder, folder, repo or '')))
        if not where or not words:
            continue
        main = main_of(where)
        linked = main / LINKED / words[0]
        if read_meta(main, words[0]) is None or not linked.is_dir():
            continue
        claim = owner_of(linked)
        if claim and claim.get('session') != str(event.session) and claim.get('pid') not in lineage(process_table(), os.getpid()):
            return f'{words[0]} belongs to {who(claim)}'
        if linked.is_dir() and not readable(linked):
            return f'git cannot read {words[0]} (its .git is gone)'
        if changes_in(linked):
            return f'{words[0]} holds uncommitted files'
    return ''


def live_worktrees(main):
    """The resolved paths of the worktrees git lists for the repo, except a prunable one (its
    folder is broken or gone: git itself cannot remove it)."""
    paths, here, prunable = set(), None, False
    for line in [*(git(main, 'worktree', 'list', '--porcelain', check=False) or '').splitlines(), '']:
        if line.startswith('worktree '):
            here, prunable = Path(line[9:]).resolve(), False
        elif line.startswith('prunable'):
            prunable = True
        elif not line and here is not None:
            if not prunable:
                paths.add(here)
            here = None
    return paths


@functools.lru_cache(maxsize=None)  # one look per command line: raw_removal clears it
def guarded_children(main, session=None):
    """{name: 'record' | 'claimed'} for each folder under `main`'s .claude/worktrees the guard looks
    after: one it made (it has its record, so `worktree rm` can act on it), or one another live
    session works in (no record). Claude's own `agent-x` worktree, which nobody works in, is none."""
    folder, found = main / LINKED, {}
    live = live_worktrees(main) if folder.is_dir() else set()
    for child in sorted(folder.iterdir()) if folder.is_dir() else ():
        claim = owner_of(child) if child.is_dir() else None
        recorded = child.is_dir() and admin_dir(child) is not None  # prunable, yet git still holds its record
        if child.resolve() not in live and not recorded and not (claim and claim.get('session') != session):
            continue
        if child.is_dir() and read_meta(main, child.name) is not None:
            found[child.name] = 'record'
        elif claim and claim.get('session') != session:
            found[child.name] = 'claimed'
    return found


def guarded_by(path, folder, bare=False, session=None):
    """What the guard looks after that `path` (as a shell command in `folder` names it) reaches, as
    'record', 'claimed' or '': a guarded worktree itself, or `.claude/worktrees` or the `.claude`
    that holds them, or a pattern that could match one, when guarded ones are in it. A folder
    inside a worktree is not reached: an agent clears its own build folders. With `bare`, a bare name
    is also read as git reads its `worktree remove` and `move` arguments, as a worktree of this repo."""
    spelled = Path(os.path.realpath(os.path.join(folder, path))).parts
    options = [spelled]
    top = worktree_of(folder) if bare and FOLDER_NAME.fullmatch(path) and not set(path) <= {'.'} else None
    if top is not None:
        options.append(Path(os.path.realpath(main_of(top) / LINKED / path)).parts)
    kinds = set()
    for parts in options:
        held = [n for n in range(len(parts)) if parts[n:n + 2] == LINKED.parts]
        if held:
            main, rest = Path(*parts[:held[0]]), parts[held[0] + 2:]
            if len(rest) > 1:  # inside a worktree: nothing to look up
                continue
            if not main.is_dir() and (near := worktree_of(main)):  # `$PWD/...`: the part the shell fills in is unread
                main = main_of(near)
            children = guarded_children(main, session)
            if rest and not any(char in rest[0] for char in '*?['):
                children = {name: kind for name, kind in children.items() if name == rest[0]}
            elif rest:
                children = {name: kind for name, kind in children.items() if fnmatch.fnmatchcase(name, rest[0])}
        elif parts[-1:] == ('.claude',):
            children = guarded_children(Path(*parts[:-1]), session)
        elif parts[-2:-1] == ('.claude',) and any(char in parts[-1] for char in '*?[') \
                and fnmatch.fnmatchcase(LINKED.name, parts[-1]):
            children = guarded_children(Path(*parts[:-2]), session)
        else:
            continue
        kinds |= set(children.values())
    return 'record' if 'record' in kinds else 'claimed' if kinds else ''


def inside_worktree(folder):
    """Whether `folder` is a linked worktree or a folder in one."""
    parts = Path(os.path.realpath(folder)).parts
    return any(parts[n:n + 2] == LINKED.parts and len(parts) - n >= 3 for n in range(len(parts)))


def stdin_reaches_worktrees(command, folder, here, session=None):
    """Whether what feeds an `xargs rm -r` run in `here` can name a guarded worktree: it runs in
    `.claude/worktrees` or `.claude`, or a command of the line names a path that reaches one. The
    folder the line runs in, and what is below it, are not that when it is inside a worktree: an
    agent clears its own."""
    if guarded_by('.', here, session=session) and not inside_worktree(here):
        return True
    for _, args, moved in commands_in(command):
        there = os.path.join(folder, moved)
        for word in own_args(args):
            if word.startswith('-') or word == STDIN_ARGS or not guarded_by(word, there, session=session):
                continue
            below = Path(os.path.realpath(os.path.join(there, word))).parts[:len(Path(os.path.realpath(there)).parts)]
            if not (inside_worktree(there) and below == Path(os.path.realpath(there)).parts):
                return True
    return False


BRACE_LIMIT = 1024  # words: each is matched and judged, and a hook past its time budget is skipped


class TooManyWords(Exception):
    pass


def braced(word):
    """`a{b,c}d` as bash splits it into words; `{}` and `${x}` are not braces to split."""
    words, left = [], [word]
    while left:
        word = left.pop()
        parts = split_brace(word)
        if parts:
            left += reversed(parts)
        else:
            words.append(word)
        if len(words) + len(left) > BRACE_LIMIT:
            raise TooManyWords
    return words


def split_brace(word):
    """The words the first `{a,b}` of `word` makes of it; [] when it has none."""
    for match in re.finditer(r'(?<!\$)\{', word):
        depth, commas = 0, []
        for at in range(match.start(), len(word)):
            depth += {'{': 1, '}': -1}.get(word[at], 0)
            if word[at] == ',' and depth == 1:
                commas.append(at)
            if not depth:
                if commas:
                    head, tail = word[:match.start()], word[at + 1:]
                    cuts = [match.start(), *commas, at]
                    return [head + word[a + 1:b] + tail for a, b in zip(cuts, cuts[1:])]
                break
    return []


def expanded(words, folder, dots=False):
    """The words as bash hands them to the program run in `folder`: braces split, and a pattern
    replaced by what it matches there (dot names too with `dots`); one that matches nothing stays
    as written."""
    split = []
    for word in words:
        split += braced(word)
        if len(split) > BRACE_LIMIT and len(split) > len(words):
            raise TooManyWords
    out = []
    for word in split:
        matches = []
        if any(char in word for char in '*?['):
            root = '' if os.path.isabs(word) else os.path.join(glob.escape(folder or '.'), '')
            matches = sorted(glob.glob(root + word, include_hidden=dots))
        out += matches or [word]
    return out


def sets_dotglob(name, args):
    """Whether this command makes a later `*` take dot names too: bash's dotglob, zsh's globdots."""
    if name == 'shopt':
        return '-s' in args and 'dotglob' in args
    return name == 'setopt' and any(word.lower().replace('_', '') == 'globdots' for word in args)

def mv_sources(args):
    """The names an `mv` takes away: all but the last, which is where they go, or all of them when
    `-t` / `--target-directory` says where."""
    names, targeted, at = [], False, 0
    while at < len(args):
        word, at = args[at], at + 1
        if word == '--':
            names += args[at:]
            break
        if word.startswith('--target-directory') or re.match(r'-[A-Za-su-z]*t', word):
            targeted = True
            if word == '--target-directory' or re.fullmatch(r'-[A-Za-su-z]*t', word):
                at += 1  # the folder is the next word
        elif not word.startswith('-'):
            names.append(word)
    if not targeted and len(names) > 1:
        names = names[:-1]
    return [name for name in names if name != STDIN_ARGS]


def raw_removal(command, folder, session=None):
    """removal_refusal's answer, or why the command could not be judged."""
    guarded_children.cache_clear()
    try:
        return removal_refusal(command, folder, session)
    except TooManyWords:
        return (f'worktree-guard: the braces of this command spell more than {BRACE_LIMIT} words, too many to check '
                'for a worktree removal: spell the paths out, or run it in smaller parts.')


def removal_refusal(command, folder, session):
    """The refusal for a shell command line (run in `folder`) that deletes a worktree the guard looks
    after without `worktree rm`'s checks, or '': `git worktree remove` or `move` of one, or a
    recursive `rm` of one. `git worktree prune` only drops the records of folders already gone, so it
    passes, and so does a worktree the guard did not make and no session works in."""
    hit, what, dots = '', '', False
    for name, args, moved in commands_in(command):
        here, args = os.path.join(folder, moved), own_args(args)
        dots = dots or sets_dotglob(name, args)
        if name == 'git':
            at = 0
            while at < len(args) and args[at].startswith('-'):
                if args[at] == '-C' and at + 1 < len(args):
                    here = os.path.join(here, args[at + 1])
                at += 2 if args[at] in GIT_OPTIONS_WITH_VALUE else 1
            if args[at:at + 2] in (['worktree', 'remove'], ['worktree', 'move']):
                words = expanded([word for word in args[at + 2:] if not word.startswith('-')], here, dots)
                if args[at + 1] == 'move':
                    words = words[:1]  # the second is where it goes
                found = [guarded_by(word, here, bare=True, session=session) for word in words if word != STDIN_ARGS]
                if STDIN_ARGS in words and (top := worktree_of(here)) and guarded_children(main_of(top), session):
                    found.append('record')
                kind = 'record' if 'record' in found else 'claimed' if 'claimed' in found else ''
                if kind and hit != 'record':
                    hit, what = kind, f'git worktree {args[at + 1]} of a linked worktree'
        elif name == 'mv':  # what it takes away is moved the way `git worktree move` moves a worktree
            found = [guarded_by(word, here, session=session) for word in mv_sources(expanded(args, here, dots))]
            kind = 'record' if 'record' in found else 'claimed' if 'claimed' in found else ''
            if kind and hit != 'record':
                hit, what = kind, 'a mv of a linked worktree'
        elif name == 'rm':
            options = [word for word in args[:args.index('--')] if word.startswith('-')] if '--' in args else [
                word for word in args if word.startswith('-')]
            if '--recursive' in options or any(re.fullmatch(r'-[A-Za-z]*[rR][A-Za-z]*', word) for word in options):
                paths = args[args.index('--') + 1:] if '--' in args else [word for word in args if not word.startswith('-')]
                found = [('record' if stdin_reaches_worktrees(command, folder, here, session) else '') if word == STDIN_ARGS
                         else guarded_by(word, here, session=session) for word in expanded(paths, here, dots)]
                kind = 'record' if 'record' in found else 'claimed' if 'claimed' in found else ''
                if kind and hit != 'record':
                    hit, what = kind, 'a recursive rm of a linked worktree'
    if hit == 'record':
        return (f"worktree-guard: {what} skips the guard's checks (the owner, uncommitted files, the archive tag). "
                'Run `agent-flow worktree rm <name>` instead.')
    if hit == 'claimed':
        return (f'worktree-guard: {what} would remove a worktree another session works in, and the guard has no '
                'record of it for `worktree rm`: leave it alone, or ask the user.')
    return ''


def marked(command):
    """Whether a word of the command line, or of the text an `eval` in it runs, carries the reader's
    zsh mark (`shell_reader.ZshWord`)."""
    for run in shell_reader.read(command):
        if any(isinstance(word, shell_reader.ZshWord) for word in run.words):
            return True
        argv, _ = program_of(run.words)
        if argv[:1] == ['eval'] and marked(' '.join(argv[1:])):
            return True
    return False


def zsh_tilde(command):
    """Whether a shell command line has a word that begins with a `~` zsh expands and the reader,
    reading as bash, does not (`~\\/x`, `~"/x"`, `~$USER`), next to a command the guard judges (a
    worktree command, a git write, `git` or `rm`): what the path means then depends on the shell, so
    the guard does not guess. Quoted text and heredocs are no words, so a `~$5` in a message is none."""
    if not marked(command):
        return False
    return bool(guard_runs(command) or git_changes(command)
                or any(name in ('git', 'rm') for name, _, _ in commands_in(command)))


def new_names(command):
    """The work a shell command line names to `worktree new` (<type>/<slug>) or `worktree pr` (#<n>)."""
    names = []
    for verb, args in guard_calls(command):
        skip = False
        for arg in args if verb in ('new', 'pr') else ():
            if set(arg) <= SEPARATORS:
                break
            if skip or arg.startswith('-'):
                skip = arg in ('--repo', '--on')
                continue
            names.append(f'#{arg}' if verb == 'pr' else arg)
            break
    return names


def targets(event):
    """Absolute paths whose worktrees this call changes."""
    folder = event.folder or os.getcwd()
    if event.action == 'edit':
        return [Path(os.path.normpath(os.path.join(folder, name))) for name in event.files]
    if event.action == 'shell':
        here = event.command_folder
        return [Path(os.path.normpath(os.path.join(here, where))) for where in git_changes(event.command)]
    return []


# --- steering a moved session -----------------------------------------------------------

def into(path, moved):
    """`path` (absolute) inside the busy worktree, as the same path in the linked one; else None.
    Symlinks are resolved first: git names worktrees by their real paths (/private/var on macOS)."""
    busy, linked = Path(moved['busy']), Path(moved['linked'])
    try:
        rest = Path(os.path.realpath(path)).relative_to(busy)
    except ValueError:
        return None
    if rest.parts[:2] == LINKED.parts:
        return None
    return linked / rest


def aliases(moved, folder):
    """The busy worktree's path as git gives it, and as the session's folder spells it when a
    symlink stands in between."""
    busy, names = moved['busy'], [moved['busy']]
    real = os.path.realpath(folder) if folder else ''
    if folder and (real == busy or real.startswith(busy + '/')):
        rest = real[len(busy):]
        spelled = folder.rstrip('/')
        if spelled.endswith(rest) and spelled[:len(spelled) - len(rest)] not in names:
            names.append(spelled[:len(spelled) - len(rest)])
    return names


def steer_text(text, moved, folder=None):
    """Absolute busy-worktree paths in a command line, pointed at the linked worktree."""
    linked = moved['linked']
    for busy in aliases(moved, folder):
        text = re.sub(re.escape(busy) + r'(?![\w.-])(?!/' + re.escape(LINKED.as_posix()) + r'/)',
                      lambda _: linked, text)
    return text


def steer(event, moved):
    """The tool input with the busy worktree swapped for the linked one, or None if unchanged."""
    if event.action == 'shell':
        steered = steer_text(event.command, moved, event.folder)
        here = into(os.path.normpath(event.command_folder), moved)
        data = event.adapter.with_command(event.tool_input, steered, str(here) if here else None)
    else:
        data = event.adapter.retarget(event.tool_input, event.action, event.folder or os.getcwd(),
                                      lambda path: None if in_place(path) else into(path, moved))
    return data if data != event.tool_input else None


# --- claims ------------------------------------------------------------------------------

def claim_file(worktree):
    return state_root() / 'claims' / (hashlib.sha1(str(worktree).encode()).hexdigest()[:20] + '.json')


def read_claim(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_claim(path, claim):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as handle:
        json.dump(claim, handle, sort_keys=True)
    os.chmod(handle.name, 0o600)
    os.replace(handle.name, path)


@contextlib.contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path.with_suffix('.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def take(worktree, me, table):
    """(verdict, claim, previous owner): 'new' (now ours; previous is a dead owner, if any),
    'mine' (ours already, or our parent's), 'shared', or 'busy' (another live session's)."""
    path = claim_file(worktree)
    with locked(path):
        claim = read_claim(path)
        if claim is not None:
            if claim.get('session') == me['session']:
                return 'mine', claim, None
            if claim.get('shared'):
                return 'shared', claim, None
            if claim.get('pid') in lineage(table, os.getpid()):
                return 'mine', claim, None  # we run inside the owner: a subagent CLI it started
            if alive(claim):
                return 'busy', claim, None
        write_claim(path, {**me, 'worktree': str(worktree)})
        return 'new', me, claim


def release(session):
    """Drop every claim of `session`; the worktrees it owned."""
    folder = state_root() / 'claims'
    freed = []
    for path in folder.glob('*.json') if folder.is_dir() else ():
        with locked(path):
            claim = read_claim(path)
            if claim and claim.get('session') == str(session):
                path.unlink(missing_ok=True)
                freed.append(claim.get('worktree'))
    return [Path(w) for w in freed if w]


# --- the hook ----------------------------------------------------------------------------

def owner(event, table):
    pid = cli_pid(table, event.pid)
    return {'session': str(event.session), 'cli': event.cli, 'pid': pid, 'started': started(pid),
            'since': int(time.time())}


def who(claim):
    return f"{claim.get('cli', 'an agent')} session {str(claim.get('session', '?'))[:8]}"


def make_worktree(main, name, base, branch, source, owner=None, table=None, meta=None, sweep_first=True):
    """The one path that makes a linked worktree: `main/.claude/worktrees/<name>` at commit `base`,
    on a new `branch` (None: detached), kept out of `git status`, with the gitignored files
    `.worktreeinclude` lists copied from `source`, its sidecar written and, given an `owner`
    (claim dict) and process `table`, claimed for that owner. Safe leftovers are swept first
    (`sweep`). Returns the worktree's path."""
    if sweep_first:
        sweep(main)
    linked = main / LINKED / name
    git(main, 'worktree', 'add', '-q', *(('-b', branch) if branch else ('--detach',)), str(linked), base)
    exclude(main)
    copy_included(source, linked)
    write_meta(main, name, {'name': name, 'branch': branch, 'base': base, **(meta or {}),
                            'created': int(time.time())})
    if owner:
        take(linked, owner, table)
    return linked


def leftovers(worktree, previous, state):
    warned = state.setdefault('warned', [])
    count = changes_in(worktree)
    main = main_of(worktree)
    meta = read_meta(main, worktree.name) if worktree.parent == main / LINKED else None  # one we made
    ahead = unpushed(worktree, 'HEAD', meta.get('base')) if meta else 0
    if not (count or ahead) or str(worktree) in warned:
        return ''
    warned.append(str(worktree))
    last = f' (last owner: {who(previous)}, no longer running)' if previous else ''
    held = ' and '.join(x for x in (f'{count} uncommitted change(s)' if count else '',
                                    f'{ahead} commit(s) not pushed' if ahead else '') if x)
    return (f'worktree-guard: {worktree} already had {held} when this session '
            f'started editing it{last}. Check git status and git log; keep them out of your commits unless '
            'your task is to finish them.')


def remember(state, main):
    """Note in the session that it worked in the repo at `main`, for the sweep when it ends."""
    repos = state.setdefault('repos', [])
    if str(main) not in repos:
        repos.append(str(main))


def ran_in(event):
    """{main checkout} of the repo that is on, when a shell command runs `worktree new` or `worktree pr`."""
    if event.action != 'shell' or not new_names(event.command):
        return set()
    where = worktree_of(event.command_folder)
    return {main_of(where)} if where and flow_on(where) else set()


def naming_dir():
    return state_root() / 'naming'


def note_naming(event, table):
    """The hook saw a shell command that runs `worktree new <name>`. The command has no hook input
    of its own, so keep who is running it, by the CLI process, for the command to find. A note
    changes nothing for the call: it keeps its own permissions."""
    names = new_names(event.command) if event.action == 'shell' else []
    if not names:
        return
    me = owner(event, table if table is not None else process_table())
    folder = naming_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for old in folder.glob('*.json'):
        if time.time() - old.stat().st_mtime > NAMING_KEEP_SECONDS:
            old.unlink(missing_ok=True)
    write_claim(folder / f"{me['pid']}.json", {'owner': me, 'names': names, 'at': int(time.time())})


def naming_for(name):
    """(file, owner) of the session whose hook just saw `worktree new <name>` in the CLI process
    this command runs under, else (None, None)."""
    table = process_table()
    for pid in (os.getpid(), *lineage(table, os.getpid())):
        path = naming_dir() / f'{pid}.json'
        note = read_claim(path)
        if (note and name in note.get('names', ()) and time.time() - note.get('at', 0) <= NAMING_SECONDS
                and isinstance(note.get('owner'), dict) and alive(note['owner'])):
            return path, note['owner']
    return None, None


def stop_text(state, worktree):
    """The refusal for an edit in a main checkout of a repo that is on: name the work, or, for a
    session that already did, go where its work is."""
    moved = state.get('moved') or {}
    if moved.get('busy') == str(worktree) and Path(moved.get('linked', '')).is_dir():
        return (f"worktree-guard: {worktree} is not edited by agents; this session works in {moved['linked']}. "
                f"Make this change there (Claude Code: call EnterWorktree with path \"{moved['linked']}\" first).")
    return STOP


STOP = ('worktree-guard: this repo works through worktrees, and its main checkout is not edited by '
        'agents. Name this work: run `agent-flow worktree new <type>/<slug>` (for example '
        'fix/prune-worktrees), then make this change there.')


def seen_work(state):
    """(work name, main checkout) of the worktree `worktree new` bound the session to, while it is
    there; None otherwise, and for a record with no work name (one an older guard wrote)."""
    moved = state.get('moved')
    if isinstance(moved, dict) and moved.get('work') and Path(str(moved.get('linked'))).is_dir():
        return moved['work'], moved.get('busy', '')
    return None


def tell(event, state, reply):
    """`reply` with a line for the person when the session's worktree was made or deleted since it
    was last told. Codex has no status line that follows a steered session and Pi's footer is set by
    its extension, so both hear it on their next tool call; the others show it themselves."""
    if event.kind != 'pre' or event.adapter.shows_worktree_move:
        return reply
    now, before = seen_work(state), state.get('shown')
    if now == (tuple(before) if before else None):
        return reply
    if now is None:
        state.pop('shown')
        text = f'worktree-guard: {before[0]} is deleted; the session is back in {before[1]}'
    else:
        state['shown'] = list(now)
        text = (f"worktree-guard: {now[0]} works in {state['moved']['linked']}; "
                'the footer may still show the main checkout')
    return Shown(reply, text, now[0] if now else None)


def decide(event, state, table=None):
    """The reply to one hook call; `state` is the session's, saved by agent_hooks.handle."""
    return tell(event, state, route(event, state, table))


def route(event, state, table=None):
    """What the guard does with one hook call, before telling the person anything."""
    if event.kind == 'end':
        mains = {main_of(w) for w in release(event.session) if w.is_dir()}
        mains |= {Path(r) for r in state.pop('repos', ()) if flow_on(Path(r))}  # every repo it worked in that is on
        for main in mains:
            sweep(main, gone=True)
        return None
    if event.kind != 'pre':
        return None
    if event.action == 'shell' and person_only(event.command):
        return Deny(f'worktree-guard: release, share and {OVER_CAP} are for a person, run from a terminal; '
                    'ask the user to run it.')
    if event.action == 'shell' and zsh_tilde(event.command):
        return Deny('worktree-guard: zsh reads this ~ as a home folder and the guard cannot tell which; '
                    'spell the path out, or write ~/ or $HOME/.')
    raw = raw_removal(event.command, event.command_folder, str(event.session)) if event.action == 'shell' else ''
    if raw:
        return Deny(raw)
    forced = forced_removal_of(event) if event.action == 'shell' else ''
    if forced == UNREADABLE:
        return Deny(f'worktree-guard: {forced}.')
    if forced:
        return Deny(f"worktree-guard: rm --force: {forced}; that is for a person, run from a terminal. "
                    'Ask the user to run it.')
    if event.action == 'shell' and flow_writes(event.command):
        return Deny('worktree-guard: the worktree flow switch and in-place paths are the person\'s; '
                    'ask them to run /worktree-flow.')
    moved, steered = state.get('moved'), None
    if moved and not event.adapter.enters_worktree:
        steered = steer(event, moved)
        if steered is not None:
            folder = event.folder
            if event.action == 'shell':  # it now starts with `cd <linked>`
                here = into(os.path.normpath(event.command_folder), moved)
                folder = str(here) if here else folder
            event = replace(event, tool_input=steered, folder=folder)
    paths = targets(event)
    if event.action == 'edit':
        paths = [path for path in paths if not in_place(path)]
    worktrees = list(dict.fromkeys(w for w in map(worktree_of, paths) if w and ours(w) and flow_on(w)))  # off: nothing
    notes = []
    note_naming(event, table)
    for main in {main_of(w) for w in worktrees} | ran_in(event):
        remember(state, main)
    if worktrees:
        table = table if table is not None else process_table()
        me = owner(event, table)
        for worktree in worktrees:
            if worktree == main_of(worktree):
                return Deny(stop_text(state, worktree))
            verdict, claim, previous = take(worktree, me, table)
            if verdict == 'busy':  # in a repo that is on, every session has a worktree of its own
                return Deny(f'worktree-guard: {worktree} belongs to {who(claim)}. Do not edit it; work in '
                            'your own worktree: `agent-flow worktree new <type>/<slug>`.')
            if verdict == 'new':
                notes.append(leftovers(worktree, previous, state))
    text = ' '.join(n for n in notes if n)
    if steered is not None:
        return Rewrite(steered, text)
    return Note(text) if text else None


def hook(event):
    """The door's call (lib/door.py): before a tool call and at a session's end, decide() with the
    session's state; Claude Code's WorktreeCreate gets the new worktree's path and WorktreeRemove
    nothing, a failure raising with the reason Claude shows."""
    if event.kind == 'create':
        return native_create(event)
    if event.kind == 'remove':
        return native_remove(event)
    return agent_hooks.handle(event, decide, SESSIONS)


def failed(error):
    """What the door says in the guard's place when it fails before a tool call: never a block."""
    return Note(f'worktree-guard failed ({error}); this edit was not protected from other sessions.')


# --- linked worktrees: metadata, listing, removal --------------------------------------

def meta_file(main, name):
    return main / LINKED / f'{name}.json'


def write_meta(main, name, meta):
    path = meta_file(main, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + '\n')


def read_meta(main, name):
    try:
        meta = json.loads(meta_file(main, name).read_text())
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def repo_main(where):
    worktree = worktree_of(Path(where or os.getcwd()).resolve())
    if not worktree:
        raise SystemExit(f'worktree-guard: not in a git repository: {where or os.getcwd()}')
    return main_of(worktree)


def linked_worktrees(main):
    """{name: metadata} of the linked worktrees this guard made in the repo."""
    folder = main / LINKED
    found = {}
    for path in sorted(folder.glob('*.json')) if folder.is_dir() else ():
        meta = read_meta(main, path.stem)
        if meta:
            found[path.stem] = meta
    return found


def branch_of(main, name, meta):
    linked = main / LINKED / name
    current = git(linked, 'symbolic-ref', '-q', '--short', 'HEAD', check=False) if linked.is_dir() and readable(linked) else None
    return current or meta.get('branch')


def ref_of(main, name, branch):
    """What to read the work's commits from: its branch, else (no branch) the worktree's HEAD
    commit; None when neither is there."""
    if branch:
        return branch
    linked = main / LINKED / name
    return git(linked, 'rev-parse', '-q', '--verify', 'HEAD', check=False) if linked.is_dir() and readable(linked) else None


def label_of(meta, branch):
    return branch or f"{meta.get('work') or '?'} (no branch)"


def branch_exists(main, branch):
    return bool(branch) and git(main, 'rev-parse', '-q', '--verify', f'refs/heads/{branch}', check=False) is not None


def target_of(main, meta):
    source = meta.get('from')
    if source and git(main, 'rev-parse', '-q', '--verify', f'refs/heads/{source}', check=False):
        return source
    return default_ref(main)


def merged(main, ref, meta):
    target = target_of(main, meta)
    return bool(target) and bool(ref) and git(main, 'merge-base', '--is-ancestor', ref, target, check=False) is not None


def pushed(main, ref, branch):
    """Whether every commit of the work is on a remote: the branch's upstream has them, or (no
    branch) some remote-tracking ref does."""
    if not branch:
        return git(main, 'rev-list', '--count', ref, '--not', '--remotes', check=False) == '0'
    ahead = git(main, 'rev-list', '--count', f'{branch}@{{upstream}}..{branch}', check=False)
    return ahead == '0'


def owner_of(worktree):
    claim = read_claim(claim_file(worktree))
    return claim if claim and alive(claim) else None


def span(main, base, ref):
    """The work's commit dates, in archive-tag's words; '' for no commits of its own."""
    return archive_tag.span(base, ref, cwd=main) if ref else ''


def archive(main, name, meta, branch, ref, was_merged):
    """Tag the work's tip with archive-tag; None when it has no commits of its own. A worktree
    with no branch is tagged by its work name (`fix/x` -> `archive/x`)."""
    if not ref or (branch and not branch_exists(main, branch)):
        return None
    description = meta.get('description') or git(main, 'log', '-1', '--format=%s', ref)
    agent = ' '.join(x for x in (meta.get('cli', 'agent'), meta.get('model', '')) if x)
    extra = (f"Agent: {agent}, session {meta.get('session', '?')}; redirected from branch {meta.get('from', '?')}.",)
    return archive_tag.archive(branch or meta.get('work') or name, description, was_merged, meta.get('base', ''),
                               cwd=main, extra=extra, ref=ref)


def remove(main, name, force=False, quiet_refusal=False):
    """Archive and remove one linked worktree; (done, lines to print)."""
    if not FOLDER_NAME.fullmatch(name):  # a path would miss the claim, which is filed under the real one
        return False, [f'worktree-guard: {name!r} is not a worktree folder name (see `worktree list`)']
    meta = read_meta(main, name)
    if meta is None:
        return False, [f'worktree-guard: no linked worktree named {name} in {main}']
    linked = main / LINKED / name
    branch = branch_of(main, name, meta)
    if not linked.is_dir() and not branch_exists(main, branch):
        # A stale record: both the worktree and its branch are already gone. Nothing to archive
        # or refuse; just drop the leftover files. --force is not needed.
        meta_file(main, name).unlink(missing_ok=True)
        claim_file(linked).unlink(missing_ok=True)
        return True, [f'worktree-guard: removed {name}: worktree and branch {branch} already gone (stale record)']
    unreadable = linked.is_dir() and not readable(linked)
    if unreadable and not force:
        return False, [f"worktree-guard: git can't read {name} (its .git is gone): only a person can remove it, "
                       f'with `agent-flow worktree rm {name} --force`']
    notes = []
    if unreadable:  # its commits are read through its record, and tagged first unless a ref already holds them
        ref = record_head(linked)
        if ref is None:
            notes.append(f'could not read the HEAD of {name}: nothing archived')
        elif git(main, 'rev-list', '--count', ref, '--not', '--branches', '--tags', '--remotes', check=False) == '0':
            ref = None  # every commit is on a ref already
    else:
        ref = ref_of(main, name, branch)
    was_merged = merged(main, ref, meta)
    problems = []
    claim = owner_of(linked) if linked.is_dir() else None
    if claim:
        problems.append(f'{who(claim)} still works there')
    count = changes_in(linked) if linked.is_dir() else 0
    if count:
        problems.append(f'{count} uncommitted change(s)')
    if ref and not was_merged and not pushed(main, ref, branch):  # no ref: git cannot read its commits
        problems.append(f"{branch or meta.get('work')} is neither merged into {target_of(main, meta)} nor pushed")
    if problems and not force:
        return False, [] if quiet_refusal else [f"worktree-guard: kept {name}: {'; '.join(problems)}. {FORCE_NOTE}"]
    tag = archive(main, name, meta, branch, ref, was_merged)
    if linked.is_dir():
        try:
            git(main, 'worktree', 'remove', *(['--force'] if force else []), str(linked))
        except RuntimeError:
            if linked.resolve() in live_worktrees(main):
                raise
            shutil.rmtree(linked)  # git lists it as prunable: its record is broken, nothing of git's to keep
            git(main, 'worktree', 'prune', check=False)
    if branch:
        git(main, 'branch', '-D', branch, check=False)
    meta_file(main, name).unlink(missing_ok=True)
    claim_file(linked).unlink(missing_ok=True)
    lines = [f"worktree-guard: removed {name}{f' and branch {branch}' if branch else ''}"
             + (f'; archived as {tag}' if tag else '' if notes else '; no commits of its own, no tag')] + notes
    if tag and git(main, 'remote', 'get-url', 'origin', check=False):
        try:
            lines.append(archive_tag.push_tag(tag, cwd=main).replace(' pushed', ' pushed to origin', 1))
        except git_run.Stop as error:
            lines.append(f'could not push {tag}: {error}; run: git push origin {tag}')
    return True, lines


def unpushed(main, ref, base=None):
    """How many of the work's commits no remote-tracking ref has (given a `base` commit, not
    counting it or its ancestors); one when git cannot tell."""
    if not ref:
        return 0
    count = git(main, 'rev-list', '--count', ref, '--not', '--remotes', *([base] if base else []), check=False)
    return int(count) if count and count.isdigit() else 1


def at_risk(main, name, meta):
    """What a linked worktree's removal would lose: {'uncommitted': files, 'unpushed': commits},
    the non-zero ones only."""
    branch = branch_of(main, name, meta)
    found = {'uncommitted': changes_in(main / LINKED / name), 'unpushed': unpushed(main, ref_of(main, name, branch))}
    return {key: count for key, count in found.items() if count}


def sweep(main, gone=False):
    """Remove the linked worktrees whose owner is gone and that have nothing to lose: no
    uncommitted or untracked files, every commit on a remote-tracking ref. A worktree nobody has
    claimed is left alone while it is young, unless `gone` (a session just ended and released
    its own). Returns what was removed, as lines; never raises."""
    os.environ.setdefault('GIT_TERMINAL_PROMPT', '0')  # a hook must not wait for a password
    lines = []
    try:
        found = linked_worktrees(main)
    except OSError:
        return lines
    for name, meta in found.items():
        linked = main / LINKED / name
        try:
            if not linked.is_dir() or owner_of(linked):
                continue
            young = time.time() - meta.get('created', 0) < UNCLAIMED_SECONDS
            if not gone and young and not claim_file(linked).exists():
                continue
            if not readable(linked):
                lines.append(f'worktree-guard: kept {name}: git cannot read it (its .git is gone); only a person removes it')
                continue
            if at_risk(main, name, meta):
                continue
            done, out = remove(main, name, quiet_refusal=True)
        except (OSError, RuntimeError, git_run.Stop):
            continue
        if done:
            lines += out
    return lines


def counted(n, noun, what):
    """`2 commits not pushed`; '' for none."""
    return f"{n} {noun}{'' if n == 1 else 's'} {what}" if n else ''


def held_work(risk):
    """`2 commits not pushed, 1 file uncommitted`, from what at_risk found."""
    return ', '.join(filter(None, (counted(risk.get('unpushed', 0), 'commit', 'not pushed'),
                                   counted(risk.get('uncommitted', 0), 'file', 'uncommitted'))))


def left_behind(risk):
    """`owner gone, 2 commits not pushed, 1 file uncommitted`: what an owner-less worktree holds."""
    return ', '.join(filter(None, ('owner gone', held_work(risk))))


def shipped(main, name):
    """Delete a worktree whose work is shipped (ship-pr has pushed it and opened the PR): (done, lines
    to print). Refused while it has uncommitted changes or a commit on no remote. The owner's
    claim goes, and the session's `moved` with it, so its next first edit starts a new task. No
    archive tag: the branch is on origin, and approve tags it at the PR's head."""
    meta = read_meta(main, name)
    if meta is None:
        return False, [f'worktree-guard: no linked worktree named {name} in {main}']
    linked = main / LINKED / name
    if linked.is_dir():
        count = changes_in(linked)
        if count:
            return False, [f'worktree-guard: kept {name}: {count} uncommitted change(s)']
        head = git(linked, 'rev-parse', '-q', '--verify', 'HEAD', check=False)
        if head and not pushed(main, head, None):
            return False, [f'worktree-guard: kept {name}: a commit of it is on no remote']
    claim = read_claim(claim_file(linked)) or {}
    if linked.is_dir():
        try:
            git(main, 'worktree', 'remove', str(linked))
        except RuntimeError as error:
            return False, [f'worktree-guard: kept {name}: {error}']
    for session in {str(s) for s in (claim.get('session'), meta.get('session')) if s}:
        state = SESSIONS.load(session)
        if (state.get('moved') or {}).get('linked') == str(linked):
            state.pop('moved')
            SESSIONS.save(session, state)
    meta_file(main, name).unlink(missing_ok=True)
    claim_file(linked).unlink(missing_ok=True)
    return True, [f"worktree-guard: removed {name} ({meta.get('work') or 'no work name'}); "
                  f'its session is back in {main}']


def landed(worktree, dry=False):
    """Delete the linked worktree an approve run is in, once its work is merged and archive-tagged:
    (done, lines to print). The deletion is `shipped`'s, so its record, owner and the session's
    binding go with it and no second tag is made. Kept, with why, in a repo whose flow is off, when
    the guard did not make it, while another live session owns it, and, as `shipped` keeps it, while
    it holds uncommitted changes or a commit on no remote (a dry run checks all but these two)."""
    worktree = Path(worktree).resolve()
    main, name = main_of(worktree), worktree.name
    linked = main / LINKED / name
    claim = owner_of(linked) if worktree == linked else None
    why = ''
    if not flow_on(main):
        why = f'the worktree flow is off in {main}'
    elif worktree != linked or read_meta(main, name) is None:
        why = 'worktree-guard did not make it'
    elif claim and claim.get('pid') not in {os.getpid(), *lineage(process_table(), os.getpid())}:
        why = f'{who(claim)} still works there'
    if why:
        return False, [f'worktree-guard: kept {name}: {why}']
    if dry:
        return True, [f'worktree-guard: would remove {name} unless it holds uncommitted changes or a commit on no remote']
    return shipped(main, name)


def listing(main, name, meta):
    """The line `list` shows for one linked worktree."""
    linked = main / LINKED / name
    branch = branch_of(main, name, meta)
    ref = ref_of(main, name, branch)
    claim = owner_of(linked) if linked.is_dir() else None
    state = ('no commits yet' if not span(main, meta.get('base', ''), ref) else
             'merged' if merged(main, ref, meta) else 'not merged')
    count = changes_in(linked) if linked.is_dir() else 0
    risk = at_risk(main, name, meta) if linked.is_dir() and not claim else {}
    left = f'  LEFT BEHIND: {left_behind(risk)}' if risk else ''
    onto = f"  base: {meta['onto']}" if meta.get('onto') else ''
    return (f"{name}  {label_of(meta, branch)}  from {meta.get('from')}{onto}  {state}"
            f"{f', {count} uncommitted' if count else ''}  owner: {who(claim) if claim else 'none'}{left}"
            f"{'  - ' + meta['description'] if meta.get('description') else ''}")


def unshipped(main, name, meta):
    """Why a linked worktree is not shipped, or '' when it is: nothing uncommitted, and its work on
    a remote. A new worktree has pushed nothing; one `worktree pr` made starts on a pushed branch."""
    risk = at_risk(main, name, meta)
    head = git(main / LINKED / name, 'rev-parse', '-q', '--verify', 'HEAD', check=False)
    nothing = not risk.get('unpushed') and head == meta.get('base') and not meta.get('pr')
    return ', '.join(filter(None, ('nothing pushed yet' if nothing else '', held_work(risk))))


def cap():
    """The limit in LIMITS, or None, said in one line, when it gives none: a failure never blocks."""
    try:
        limit = json.loads(LIMITS.read_text())['unshipped_worktrees']
        if type(limit) is not int:  # a bool is an int to isinstance
            raise ValueError(f'unshipped_worktrees is {limit!r}, not a whole number')
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f'worktree-guard: the limit on unshipped worktrees is not checked: cannot read it from {LIMITS} '
              f'({type(error).__name__}: {error})', file=sys.stderr)
        return None
    return limit


def advice(main, name, meta, session):
    """What the session refused may do about one counted worktree. `rm` is named only where it
    loses nothing: not on another live session's, nor on one holding work."""
    claim = owner_of(main / LINKED / name)
    if not claim:
        risk = at_risk(main, name, meta)
        if risk:
            return (f'no session owns it, but it holds work ({held_work(risk)}): take it over and ship it; '
                    'remove it only after that, or ask the user to remove it')
        return ('no session owns it: take it over (enter it and finish it) or remove it '
                f'(agent-flow worktree rm {name})')
    if claim.get('session') == session:
        return 'yours: ship it (ship-pr)'
    return 'another session works there: leave it alone; ship your own work or ask the user'


def full(main, session=None, passing=f': {OVER_CAP}.'):
    """Why the repo takes no new worktree, or '': it holds the limit of ones not shipped. Only a
    repo that is on has a limit. `session` is who asks (None: no session known) and `passing`
    how the person gets past, as that caller can. Callers sweep first, so a leftover about to go
    does not count."""
    limit = cap() if flow_on(main) else None
    if limit is None:
        return ''
    held = [(name, meta, why) for name, meta in linked_worktrees(main).items()
            if (main / LINKED / name).is_dir() and (why := unshipped(main, name, meta))]
    if len(held) < limit:
        return ''
    rows = ''.join(f'\n  {listing(main, name, meta)}\n    counts: {why}\n    advice: {advice(main, name, meta, session)}'
                   for name, meta, why in held)
    return (f'{len(held)} worktrees here are not shipped (the limit is {limit}):{rows}\n'
            f'Free a slot as the advice says. Only the person can pass the limit, once{passing}')


def cmd_list(args):
    main = repo_main(args.repo)
    found = linked_worktrees(main)
    print(f"worktree-guard: flow: {'on' if flow_on(main) else 'off'} in {main}")
    if not found:
        print(f'worktree-guard: no linked worktrees in {main}')
    for name, meta in found.items():
        print(listing(main, name, meta))
    return 0


def cmd_done(args):
    worktree = worktree_of(Path(args.path or os.getcwd()).resolve())
    main = main_of(worktree) if worktree else None
    if not worktree or worktree.parent != main / LINKED or read_meta(main, worktree.name) is None:
        print('worktree-guard: run this inside a linked worktree that worktree-guard made', file=sys.stderr)
        return 1
    meta = read_meta(main, worktree.name)
    meta['description'] = ' '.join(args.description.split())
    write_meta(main, worktree.name, meta)
    print(f'worktree-guard: noted for {worktree.name}: {meta["description"]}')
    return 0


def cmd_rm(args):
    done, lines = remove(repo_main(args.repo), args.name, args.force)
    print('\n'.join(lines), file=sys.stdout if done else sys.stderr)
    return 0 if done else 1


def cmd_prune(args):
    main = repo_main(args.repo)
    removed = 0
    for name in linked_worktrees(main):
        done, lines = remove(main, name, quiet_refusal=True)
        removed += done
        if lines:
            print('\n'.join(lines))
    if not removed:
        print('worktree-guard: nothing to prune (every linked worktree is owned, changed or unmerged)')
    return 0


def fetch(main, seconds=FETCH_SECONDS):
    """(fetched, why not): `git fetch origin`, never asking for a password."""
    try:
        run = subprocess.run(['git', '-C', str(main), 'fetch', '--prune', '--quiet', 'origin'], capture_output=True,
                             text=True, timeout=seconds, env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    except subprocess.TimeoutExpired:
        return False, 'timed out'
    return run.returncode == 0, run.stderr.strip().splitlines()[-1] if run.stderr.strip() else 'failed'


def start_point(main, seconds=FETCH_SECONDS):
    """(ref, notes): where new work starts: origin's default branch after a fetch, else the last
    one known here, else the local default branch; None when the repo has no default at all."""
    notes = []
    if git(main, 'remote', 'get-url', 'origin', check=False):
        fetched, why = fetch(main, seconds)
        if not fetched:
            notes.append(f'could not fetch origin ({why}); starting from the last origin state known here')
        head = git(main, 'symbolic-ref', '-q', '--short', 'refs/remotes/origin/HEAD', check=False)
        for ref in (head, 'origin/main', 'origin/master'):
            if ref and git(main, 'rev-parse', '-q', '--verify', f'refs/remotes/{ref}', check=False):
                return ref, notes
    ref = default_ref(main)
    if ref:
        notes.append(f'no origin default branch here; starting from the local {ref}')
    return ref, notes


def taken(main, name, folder):
    """Why `name` cannot be used, or ''. Run after the fetch: origin's branches are then current."""
    if (main / LINKED / folder).exists() or meta_file(main, folder).exists():
        return f'{LINKED.as_posix()}/{folder} is taken'
    if git(main, 'rev-parse', '-q', '--verify', f'refs/heads/{name}', check=False):
        return 'a local branch of that name exists'
    if git(main, 'rev-parse', '-q', '--verify', f'refs/remotes/origin/{name}', check=False):
        return 'origin already has a branch of that name'
    return ''


def cmd_new(args):
    name = args.name
    if not WORK_NAME.fullmatch(name):
        print(f'worktree-guard: a work name looks like <type>/<slug> (lowercase letters, digits and hyphens), '
              f'for example fix/prune-worktrees; got {name!r}', file=sys.stderr)
        return 1
    onto = args.on
    if onto and not WORK_NAME.fullmatch(onto):
        print(f"worktree-guard: --on takes another work's <type>/<slug>, its branch on origin; got {onto!r}",
              file=sys.stderr)
        return 1
    main, folder = repo_main(args.repo), name.replace('/', '-')
    for line in sweep(main):
        print(line)
    note, me = naming_for(name)
    why = '' if args.over_cap else full(main, me and me['session'])
    if why:
        print(f'worktree-guard: cannot start {name}: {why}', file=sys.stderr)
        return 1
    ref, notes = start_point(main)  # fetches, so origin's branches are current below
    why = taken(main, name, folder) if ref else 'the repo has no default branch to start from'
    if why:
        print(f'worktree-guard: cannot start {name}: {why}.' + ('' if not ref else ' Pick another name.'),
              file=sys.stderr)
        return 1
    default = ref
    if onto:
        ref = f'origin/{onto}'
        if not git(main, 'rev-parse', '-q', '--verify', f'refs/remotes/{ref}', check=False):
            print(f'worktree-guard: cannot start {name} on {onto}: origin has no branch {onto}. It was never pushed '
                  '(ship that work first, with ship-pr), or it has landed (start without --on).', file=sys.stderr)
            return 1
    base = git(main, 'rev-parse', f'{ref}^{{commit}}')
    try:
        linked = make_worktree(main, folder, base, None, source=main, owner=me, table=process_table() if me else None,
                               sweep_first=False, meta={'work': name, 'from': ref, 'busy': str(main),
                                     **({'onto': onto} if onto else {}),
                                     **({'cli': me['cli'], 'session': me['session']} if me else {})})
    except RuntimeError as error:
        print(f'worktree-guard: cannot start {name}: {error}', file=sys.stderr)
        return 1
    for line in notes:
        print(f'worktree-guard: {line}')
    print(bind(main, linked, folder, name, ref, base, default, me, note,
               f'{name} starts in {linked} (from {ref} at {base[:7]}, no branch).'))
    return 0


def bind(main, linked, folder, work, ref, base, default, me, note, head):
    """The session that ran the command (`me`, from the hook's `note`) is recorded as moved into
    the new worktree `linked`; the text to print: `head`, then what the session does next."""
    head = f'worktree-guard: {head}'
    if not me:
        return (f'{head} Make every change there. Claude Code: call EnterWorktree with path "{linked}"; other '
                f'CLIs: name files by their paths under {linked}.')
    moved = {'busy': str(main), 'linked': str(linked), 'name': folder, 'work': work, 'branch': None,
             'from': ref, 'base': base, 'default': default, 'owner': None}
    state = SESSIONS.load(me['session'])
    SESSIONS.save(me['session'], {**state, 'moved': moved})
    note.unlink(missing_ok=True)
    enters = adapters.get(me['cli']).enters_worktree
    how = (f'Call EnterWorktree with path "{linked}", then make every change there.' if enters else
           f'Your tool calls that name files in {main} are moved there automatically; name files by their paths '
           'there.')
    return f'{head} This session owns it. {how}'


def pr_info(main, number):
    """gh's view of PR `number`: {state, headRefName, isCrossRepository, ...}; RuntimeError when gh cannot say."""
    try:
        run = subprocess.run(['gh', 'pr', 'view', str(number), '--json', 'number,state,headRefName,isCrossRepository'],
                             cwd=main, capture_output=True, text=True, timeout=FETCH_SECONDS)
        info = json.loads(run.stdout) if run.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        raise RuntimeError(f'gh pr view {number}: {error}') from error
    if not isinstance(info, dict):
        raise RuntimeError(f'gh pr view {number}: ' + (run.stderr.strip().splitlines() or ['no answer'])[-1])
    return info


def cmd_pr(args):
    """A detached worktree on the remote branch of open PR <n>, named after the branch, for the
    session that ran this to fix it. Ship pushes it back to that branch (D4)."""
    main, number = repo_main(args.repo), args.number

    def refuse(why):
        print(f'worktree-guard: cannot fix PR #{number}: {why}.', file=sys.stderr)
        return 1
    try:
        info = pr_info(main, number)
    except RuntimeError as error:
        return refuse(error)
    branch, state = str(info.get('headRefName') or ''), str(info.get('state') or '').lower()
    folder = branch.replace('/', '-')
    if state != 'open':
        return refuse(f'it is {state}')
    if info.get('isCrossRepository'):
        return refuse('its branch is in a fork, which this repo cannot push to')
    if not FOLDER_NAME.fullmatch(folder):
        return refuse(f'its branch {branch!r} does not make a folder name')
    if (main / LINKED / folder).exists() or meta_file(main, folder).exists():
        return refuse(f'{LINKED.as_posix()}/{folder} is taken; see agent-flow worktree list')
    fetched, why = fetch(main)
    base = git(main, 'rev-parse', '-q', '--verify', f'refs/remotes/origin/{branch}^{{commit}}', check=False)
    if not fetched or not base:
        return refuse(f'origin has no current {branch}' + (f' ({why})' if not fetched else ''))
    for line in sweep(main):
        print(line)
    note, me = naming_for(f'#{number}')
    why = '' if args.over_cap else full(main, me and me['session'])
    if why:
        print(f'worktree-guard: cannot fix PR #{number}: {why}', file=sys.stderr)
        return 1
    try:
        linked = make_worktree(main, folder, base, None, source=main, owner=me, table=process_table() if me else None,
                               sweep_first=False,
                               meta={'work': branch, 'pr': number, 'from': f'origin/{branch}', 'busy': str(main),
                                     **({'cli': me['cli'], 'session': me['session']} if me else {})})
    except RuntimeError as error:
        return refuse(error)
    print(bind(main, linked, folder, branch, f'origin/{branch}', base, default_ref(main) or base, me, note,
               f'PR #{number} is fixed in {linked} (origin/{branch} at {base[:7]}, no branch); ship-pr pushes it back '
               'to the PR.'))
    return 0


def cmd_shipped(args):
    done, lines = shipped(repo_main(args.repo), args.name)
    print('\n'.join(lines), file=sys.stdout if done else sys.stderr)
    return 0 if done else 1


# --- Claude's own worktrees: the WorktreeCreate and WorktreeRemove hooks ---------------------

def folder_of(name):
    """The folder Claude's worktree `name` becomes under .claude/worktrees/, or '' when it is not
    a plain name (nothing that climbs out of the folder or reads as an option)."""
    folder = name.replace('/', '-')
    return folder if FOLDER_NAME.fullmatch(folder) and '..' not in folder else ''


def registered(main, folder):
    """Whether `folder` is a worktree of the repo."""
    listed = git(main, 'worktree', 'list', '--porcelain', check=False) or ''
    return any(line.startswith('worktree ') and Path(line[9:]).resolve() == folder.resolve()
               for line in listed.splitlines())


def native_create(event):
    """The path of the worktree Claude asked for. In a repo whose flow is on, our shape: no branch,
    from freshly fetched origin's default branch, claimed for the session. In any other repo,
    Claude's own default, so the hook changes nothing there: a new branch worktree-<name> from the
    session's HEAD. Both under .claude/worktrees/, with `.worktreeinclude` copied in."""
    folder = folder_of(event.name)
    if not folder:
        raise ValueError(f'{event.name!r} is not a name to make a worktree folder from')
    where = worktree_of(event.folder or os.getcwd())
    if not where:
        raise ValueError(f'{event.folder or os.getcwd()} is not in a git repository')
    main = main_of(where)
    linked = main / LINKED / folder
    if linked.exists():
        if registered(main, linked):
            return linked  # asked for again: the same worktree, as it is
        raise ValueError(f'{LINKED.as_posix()}/{folder} is taken')
    if not flow_on(main):
        base = git(where, 'rev-parse', '-q', '--verify', 'HEAD', check=False)
        if not base:
            raise ValueError(f'{where} has no commit to start a worktree from')
        git(main, 'worktree', 'add', '-q', '-b', CLAUDE_BRANCH + folder, str(linked), base)
        copy_included(main, linked)
        return linked
    sweep(main)
    why = full(main, str(event.session),  # the hook takes no option: name the command that does
               f', from a terminal: agent-flow worktree new <type>/<slug> {OVER_CAP}')
    if why:
        raise ValueError(f'cannot start {event.name}: {why}')
    ref, notes = start_point(main, HOOK_FETCH_SECONDS)
    why = taken(main, folder, folder) if ref else 'the repo has no default branch to start from'
    if why:
        raise ValueError(f'cannot start {event.name}: {why}')
    for line in notes:
        print(f'worktree-guard: {line}', file=sys.stderr)
    table = process_table() if event.session else None
    return make_worktree(main, folder, git(main, 'rev-parse', f'{ref}^{{commit}}'), None, source=main,
                         owner=owner(event, table) if table else None, table=table, sweep_first=False,
                         meta={'work': event.name, 'from': ref, 'busy': str(main), 'cli': event.cli,
                               'session': str(event.session)})


def native_remove(event):
    """Delete the worktree Claude is removing: ours with its record and claim (commits it made are
    kept under an archive tag), else one of Claude's default shape with its worktree-<name> branch.
    Claude has asked or checked already, so uncommitted changes go. Anything else is left alone."""
    path = Path(event.path) if event.path else None
    where = worktree_of(path) if path and path.is_dir() else None
    if not where or where != path.resolve():
        return  # gone already, or not a worktree's top folder
    main = main_of(where)
    if where == main:
        raise ValueError(f'{where} is the main checkout, not a worktree to remove')
    if where.parent != main / LINKED:
        return  # some other hook made it
    if read_meta(main, where.name) is not None:
        done, lines = remove(main, where.name, force=True)
        if not done:
            raise RuntimeError('\n'.join(lines))
        return
    branch = head_of(where)[0]
    git(main, 'worktree', 'remove', '--force', str(where))
    if branch == CLAUDE_BRANCH + where.name:
        git(main, 'branch', '-D', branch, check=False)


def cmd_release(args):
    worktree = worktree_of(Path(args.path or os.getcwd()).resolve())
    path = claim_file(worktree) if worktree else None
    with locked(path) if path else contextlib.nullcontext():
        claim = read_claim(path) if path else None
        if not claim:
            print(f'worktree-guard: nobody owns {worktree or args.path}')
            return 0
        path.unlink(missing_ok=True)
    print(f'worktree-guard: released {worktree} from {who(claim)}')
    return 0


def cmd_share(args):
    worktree = worktree_of(Path(args.path or os.getcwd()).resolve())
    path = claim_file(worktree) if worktree else None
    with locked(path) if path else contextlib.nullcontext():
        claim = read_claim(path) if path else None
        if not claim:
            print(f'worktree-guard: nobody owns {worktree or args.path}; nothing to share')
            return 0
        write_claim(path, {**claim, 'shared': True})
    print(f'worktree-guard: any session may edit {worktree} until {who(claim)} ends')
    return 0


# --- the command -------------------------------------------------------------------------

def parser():
    top = argparse.ArgumentParser(prog='worktree-guard', description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest='command', required=True)
    for name, run, help_text in (('list', cmd_list, 'linked worktrees: owner, branch, merged, left behind'),
                                 ('prune', cmd_prune, 'rm every merged, clean, unowned linked worktree')):
        command = sub.add_parser(name, help=help_text)
        command.add_argument('--repo', help='a folder in the repository (default: here)')
        command.set_defaults(run=run)
    done = sub.add_parser('done', help="note a linked worktree's one-line description, for its archive tag")
    done.add_argument('description')
    done.add_argument('--path', help='a folder in the linked worktree (default: here)')
    done.set_defaults(run=cmd_done)
    rm = sub.add_parser('rm', help='archive tag, then remove a linked worktree and its branch',
                        allow_abbrev=False)  # the hook reads --force and --repo only in full
    rm.add_argument('name')
    rm.add_argument('--force', action='store_true',
                    help='also when owned, changed or unmerged (for people when another live session '
                         'owns it or it holds uncommitted files)')
    rm.add_argument('--repo', help='a folder in the repository (default: here)')
    rm.set_defaults(run=cmd_rm)
    new = sub.add_parser('new', help='start work in its own worktree, from origin\'s default branch, with no branch',
                         allow_abbrev=False)  # the hook reads --over-cap only in full
    new.add_argument('name', help='<type>/<slug>, for example fix/prune-worktrees')
    new.add_argument('--on', metavar='<type>/<slug>',
                     help="stack on another work's branch, already pushed to origin; ship-pr opens the PR against it")
    new.add_argument('--repo', help='a folder in the repository (default: here)')
    new.set_defaults(run=cmd_new)
    fix = sub.add_parser('pr', help="fix an open PR: a worktree on its remote branch, named after it (ship-pr updates the PR)",
                         allow_abbrev=False)
    fix.add_argument('number', type=int, help='the PR number')
    fix.add_argument('--repo', help='a folder in the repository (default: here)')
    fix.set_defaults(run=cmd_pr)
    for command in (new, fix):
        command.add_argument(OVER_CAP, action='store_true',
                             help='make it although the limit of unshipped worktrees is reached (for people)')
    done_ = sub.add_parser('shipped', help='delete a worktree whose work is pushed and has its PR (what ship-pr runs)')
    done_.add_argument('name', help="the worktree's folder name, e.g. fix-prune-worktrees")
    done_.add_argument('--repo', help='a folder in the repository (default: here)')
    done_.set_defaults(run=cmd_shipped)
    for name, run, help_text in (('release', cmd_release, "clear a worktree's owner (for people)"),
                                 ('share', cmd_share, 'let any session edit a worktree until its owner ends')):
        command = sub.add_parser(name, help=help_text)
        command.add_argument('path', nargs='?', help='a folder in the worktree (default: here)')
        command.set_defaults(run=run)
    return top


def main(argv=None):
    try:
        args = parser().parse_args(sys.argv[1:] if argv is None else list(argv))
    except SystemExit as error:
        return int(error.code or 0)
    return args.run(args)


if __name__ == '__main__':
    sys.exit(main())
