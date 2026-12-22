#!/usr/bin/env python3
"""land: put approved, uncommitted files of the main checkout on origin's base branch. For the scripts of
tools that work in place, where the person reads the files before anything is committed.

  agent-flow land plan   [--own SHA]... [--pr <type>/<slug>] [PATH...]
        what a landing would meet: the base branch, commits ahead and behind, the branch it would push,
        and `problems`, the reasons it would stop. Changes nothing but what a fetch does
  agent-flow land sync   [--own SHA]...
        the base branch fast-forwarded to origin's, for a tool that edits files at landing time
  agent-flow land commit [--own SHA]... -F FILE [--allow-large REASON] PATH...
        one commit of exactly these files (a deleted one is named too), after the small-commits check
  agent-flow land push   --direct [--check COMMAND] SHA...
        these commits onto origin's base branch: no branch, no pull request, no tag
  agent-flow land push   --pr <type>/<slug> --title T --body-file F [--reviewer LOGIN] [--check COMMAND] SHA...
        these commits pushed as a new branch, a pull request opened, and `approve` run on it: review,
        archive tag, merge commit, branch deleted, base fast-forwarded

Every step takes --repo DIR (default: the current folder), prints one JSON object on stdout and its progress
on stderr. Exit 0; 1 stopped, with `error` and whatever exists by then (`commit`, `commits`, `branch`, `pr`);
3 no reviewer is known (ask the person, pass --reviewer). Nothing is undone after a commit: rerun `push`
with the same commits and it goes on from where it stopped.

The rules, whatever the caller:
  approval    `commit` and `push` run only after the person approved the files; until `push`, nothing
              leaves this machine
  place       the main checkout, on origin's default branch, with nothing in progress
  files       only named files, and in a repo whose worktree flow is on only its in-place paths, which
              the person sets with /worktree-flow --in-place. Other uncommitted files stay as they are
  commits     only the landing's own reach origin: a commit there that is not named (--own, or push's SHAs)
              stops the step
  moved base  when origin's base moved, `push` puts the commits on top of it once, before the check, and
              `commits` holds their new ids. Commits already pushed for a pull request are left alone; when
              it can no longer merge, close it and delete its branch, and `push` starts again from the
              moved base
  --check     run on the commits about to be pushed; it must read HEAD, since the working tree also holds
              files that are not landing
  one at a time   a lock in the repo's git folder

Python 3.11+, stdlib only; needs git, and an authenticated gh for --pr.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import time

BUNDLE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BUNDLE / 'scripts'))
import git_run  # noqa: E402  (the bundle's runner, in features/git/scripts)
from git_run import Stop, act, out, sh  # noqa: E402

git_run.use('open-pr', 'approve-pr', 'archive-tag', 'prune-branch', 'ship-pr', 'approve')
import approve  # noqa: E402
import approve_pr  # noqa: E402
import archive_tag  # noqa: E402
import open_pr  # noqa: E402
import prune_branch  # noqa: E402
import ship_pr  # noqa: E402

for feature in ('worktree-guard', 'small-commits'):
    sys.path.insert(0, str(BUNDLE.parent / feature / 'scripts'))
import small_commits  # noqa: E402  (the rule its hook applies, which never sees a script's commit)
import worktree_guard as guard  # noqa: E402  (the flow switch and the in-place paths)

LOCK = 'agent-flow-land.lock'
STAY = 'The commits stay here, not pushed'


# --- the place ---------------------------------------------------------------------------------------

def main_checkout(folder):
    """The repo's main checkout, made the current folder: the git steps and gh work where they are run."""
    code, top, _ = sh(['git', '-C', folder, 'rev-parse', '--show-toplevel'])
    if code != 0:
        raise Stop(f'repo: {folder} is not in a git repository')
    top = Path(top).resolve()
    main = guard.main_of(top)
    if top != main:
        raise Stop(f'repo: {top} is a linked worktree, whose work ships with ship-pr; land works in {main}')
    os.chdir(top)
    return top


@contextmanager
def landing_lock():
    with open(Path(out(['git', 'rev-parse', '--absolute-git-dir']), LOCK), 'w') as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop('lock: another landing is running in this repo; try again when it ends') from None
        yield


def base_branch():
    """origin's default branch. Asked of origin when this clone does not know it, and kept: a guess
    would send --direct to the wrong branch."""
    code, head, _ = sh(['git', 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD'])
    if code == 0 and '/' in head:
        return head.split('/', 1)[1]
    listing = out(['git', 'ls-remote', '--symref', 'origin', 'HEAD'], what='base: git ls-remote')
    named = re.search(r'^ref: refs/heads/(\S+)\tHEAD$', listing, re.M)
    if not named:
        raise Stop("base: origin's default branch is unknown; run git remote set-head origin <branch>")
    fetch(named[1])
    act(['git', 'remote', 'set-head', 'origin', named[1]], False)
    return named[1]


def refuse_off_base(base):
    on = out(['git', 'branch', '--show-current'])
    if on != base:
        raise Stop(f'base: the main checkout is on {on or "a detached HEAD"}, not {base}; a landing starts from {base}')
    if small_commits.in_progress('.'):
        raise Stop('base: a merge, cherry-pick, revert or rebase is in progress; finish it first')


# --- commits -----------------------------------------------------------------------------------------

def fetch(base):
    out(['git', 'fetch', '-q', 'origin', base], what='git fetch')


def commit_ids(names):
    found = []
    for name in names or ():
        code, sha, _ = sh(['git', 'rev-parse', '--verify', '-q', f'{name}^{{commit}}'])
        if code != 0:
            raise Stop(f'commits: this repo has no commit {name}')
        found.append(sha)
    return found


def ahead_of(base):
    """The commits origin's base lacks, oldest first."""
    return out(['git', 'rev-list', '--reverse', f'origin/{base}..HEAD']).split()


def behind(base):
    return int(out(['git', 'rev-list', '--count', f'HEAD..origin/{base}']))


def on_base(commits, base):
    """Whether origin's base holds every commit."""
    return all(sh(['git', 'merge-base', '--is-ancestor', commit, f'origin/{base}'])[0] == 0 for commit in commits)


def refuse_foreign(base, own, found):
    foreign = [commit for commit in ahead_of(base) if commit not in own]
    if foreign:
        found['foreign'] = foreign
        raise Stop(f'base: {base} holds {len(foreign)} commit(s) origin lacks that are not this landing\'s '
                   f'({", ".join(commit[:7] for commit in foreign[:3])}); push or drop them first')


def refuse_misnamed(base, commits):
    """Stop unless the commits are those this branch adds to origin's base, in that order, or landed."""
    ahead = ahead_of(base)
    for commit in commits:
        if commit not in ahead and not on_base([commit], base):
            raise Stop(f'commits: {commit[:7]} is not on {base}')
    if [commit for commit in commits if commit in ahead] != ahead:
        raise Stop('commits: name them once each, oldest first')


# --- files -------------------------------------------------------------------------------------------

def listed(*args):
    """The paths a `git ... -z` command lists."""
    return {path for path in out(['git', *args]).split('\0') if path}


def staged():
    return listed('diff', '--cached', '--name-only', '-z', '--no-renames')


def refuse_staged():
    already = sorted(staged())
    if already:
        raise Stop(f'files: already staged: {", ".join(already[:3])}; unstage first, or the commit would carry them')


def named_files(top, names):
    """`names` as paths in the repo. Each is one file, there or deleted: a folder would take in files
    nobody approved."""
    files = []
    for name in names:
        path = Path(os.path.normpath(top / name))
        path = Path(os.path.realpath(path.parent), path.name)
        if not path.is_relative_to(top):
            raise Stop(f'files: {name} is outside {top}')
        file = path.relative_to(top).as_posix()
        if file.split('/')[0] == '.git':
            raise Stop(f"files: {file} is git's own")
        if path.is_dir() and not path.is_symlink():
            raise Stop(f'files: {file} is a folder; name its files')
        if not os.path.lexists(path) and not listed('--literal-pathspecs', 'ls-files', '-z', '--', file):
            raise Stop(f'files: no file {file}, here or in git')
        files.append(file)
    return files


def refuse_not_in_place(top, files, found):
    if not guard.flow_on(top):
        return
    barred = [file for file in files if not guard.in_place(top / file)]
    if barred:
        found['not_in_place'] = barred
        raise Stop(f'files: not in this repo\'s in-place paths: {", ".join(barred[:3])}'
                   f'{f" and {len(barred) - 3} more" if len(barred) > 3 else ""}. The person adds them with '
                   f'/worktree-flow --in-place')


# --- the commit --------------------------------------------------------------------------------------

def check_size_and_message(message_file, large):
    """Stop when small-commits would refuse what is staged. `large`, the person's reason, also stands for
    the retry its hook allows over the first limit: only a session has one."""
    commit = small_commits.Commit(file=message_file)
    size = small_commits.measure(commit, '.')
    warned = {small_commits.WARNED: [size.fingerprint]} if large else {}
    verdict = small_commits.judge(commit, '.', bool(large), warned)
    if verdict.denied:
        go = '' if large or size.lines <= small_commits.WARN else "\nWith the person's go: --allow-large REASON."
        raise Stop('small-commits: ' + ' Also, '.join(verdict.denied) + go)


def unstage():
    act(['git', '--literal-pathspecs', 'restore', '--staged', '--', *sorted(staged())], False)


def cmd_commit(args, found):
    top = main_checkout(args.repo)
    with landing_lock():
        base = base_branch()
        refuse_off_base(base)
        refuse_foreign(base, commit_ids(args.own), found)
        refuse_staged()
        files = named_files(top, args.paths)
        refuse_not_in_place(top, files, found)
        if not os.path.isfile(args.message_file):
            raise Stop(f'message: no message file at {args.message_file}')
        try:
            act(['git', '--literal-pathspecs', 'add', '--', *files], False)
            ours = staged()
            if not ours:
                raise Stop(f'files: nothing to commit: {", ".join(files[:3])} as HEAD has it')
            check_size_and_message(args.message_file, args.allow_large)
            code, stdout, stderr = sh(['git', 'commit', '-q', '-F', args.message_file])
            if code != 0:
                raise Stop(f'commit: git refused it: {stderr or stdout or f"exit {code}"}')
        except BaseException:
            if staged():
                unstage()
            raise
        sha = found['commit'] = out(['git', 'rev-parse', 'HEAD'])
        held = listed('diff-tree', '--no-commit-id', '--name-only', '-r', '-z', '--no-renames', sha)
        found.update(files=sorted(ours & held), by_hooks=sorted(held - ours))
        if ours - held:
            raise Stop(f'commit: {sha[:7]} lacks {", ".join(sorted(ours - held)[:3])}; look at it before it is pushed')


# --- the push ----------------------------------------------------------------------------------------

def rebase(base, found):
    """Put the landing's commits on top of origin's base. Not started when that would touch a file with
    uncommitted changes; undone on a conflict."""
    before = ahead_of(base)
    incoming = listed('diff', '--name-only', '-z', '--no-renames', f'HEAD...origin/{base}')
    clash = sorted(incoming & (listed('diff', '--name-only', '-z', '--no-renames', 'HEAD')
                               | listed('ls-files', '-z', '--others', '--exclude-standard')))
    if clash:
        raise Stop(f'rebase: origin/{base} moved and changes {", ".join(clash[:3])}, which has uncommitted changes '
                   f'here; save or restore it, then rerun. {STAY}')
    stash = sh(['git', 'rev-parse', '-q', '--verify', 'refs/stash'])[1]
    code, stdout, stderr = sh(['git', 'rebase', '-q', '--autostash', '--reapply-cherry-picks', '--empty=keep', f'origin/{base}'])
    if code != 0:
        sh(['git', 'rebase', '--abort'])
        raise Stop(f'rebase: origin/{base} moved and conflicts with the commits. {STAY}\n{stderr or stdout}')
    after = ahead_of(base)
    if len(after) != len(before):   # a merge commit among them, which a rebase leaves out
        raise Stop(f'rebase: {len(before)} commit(s) became {len(after)} on the moved {base}; look at git log. {STAY}')
    moved = dict(zip(before, after))
    found.update(commits=[moved.get(commit, commit) for commit in found['commits']], rebased=True)
    if sh(['git', 'rev-parse', '-q', '--verify', 'refs/stash'])[1] != stash:   # after the ids: a rerun needs them
        raise Stop(f'rebase: uncommitted changes did not go back onto the moved {base}; they are safe in `git stash '
                   f'list`: put them back, then rerun. {STAY}')


def run_check(command):
    if command:
        code, stdout, stderr = sh(['bash', '-c', command])
        if code != 0:
            raise ship_pr.failed(command, code, stdout, stderr)


def send(ref, base, check, found):
    """Push the commits to `ref` on origin, on top of its base and checked. Origin can move again between
    the fetch and a push to the base, so a refused push looks once more."""
    for _ in range(2):
        if behind(base):
            rebase(base, found)
        run_check(check)
        code, stdout, stderr = sh(['git', 'push', '-q', 'origin', f'HEAD:refs/heads/{ref}'])
        if code == 0:
            return
        fetch(base)
        if not behind(base):
            break
    raise Stop(f'push: origin refused {ref}: {stderr or stdout}\n{STAY}')


def branch_for(work, tip):
    """The branch to push `tip` as: `work`, or dated when origin has that name for something else, as a
    branch or as the archive tag an earlier landing left."""
    day = time.strftime('%Y%m%d')
    for name in (work, f'{work}-{day}', f'{work}-{day}-{time.strftime("%H%M%S")}'):
        tag = f'refs/tags/{archive_tag.stem(name)}'
        listing = out(['git', 'ls-remote', 'origin', f'refs/heads/{name}', tag, f'{tag}^{{}}'], what='git ls-remote')
        held = [line.split()[0] for line in listing.splitlines()]
        if not held or tip in held:
            return name
    raise Stop(f'branch: origin has {work} and its dated names; delete the stale branch or tag')


def through_pull_request(args, base, found):
    """The commits on origin's base through a pull request that `approve` lands."""
    slug, author = git_run.github()

    def state():
        tip = found['commits'][-1]
        return git_run.Repo(base, branch_for(args.pr, tip), tip, slug, author, len(ahead_of(base)))

    repo = state()
    pushed = git_run.on_origin(repo.branch) == repo.tip
    if on_base(found['commits'], base) and not pushed:
        found.update(branch=repo.branch, pr=(open_pr.find_pr(repo) or {}).get('url'))
        return
    if not pushed:   # what would stop it after the push stops it here, with nothing on origin
        if not args.title or not args.body_file or not os.path.isfile(args.body_file):
            raise Stop('pr: --title and --body-file are needed to open the pull request (matt-pr skill)')
        approve_pr.reviewer(repo, args.reviewer, False)
        send(repo.branch, base, args.check, found)
        repo = state()
    found['branch'] = repo.branch
    pr, said = open_pr.pull_request(repo, args.title, args.body_file, False)
    git_run.step('pr', said)
    found['pr'] = pr['url']
    approve.run(argparse.Namespace(pr=pr['number'], reviewer=args.reviewer, dry_run=False))


def cmd_push(args, found):
    if args.pr and not guard.WORK_NAME.fullmatch(args.pr):
        raise Stop(f'push: --pr {args.pr} is not <type>/<slug> (lowercase letters, digits and hyphens)')
    main_checkout(args.repo)
    with landing_lock():
        base = base_branch()
        found.update(base=base, commits=commit_ids(args.commits), branch=None, pr=None, rebased=False)
        refuse_off_base(base)
        fetch(base)
        refuse_foreign(base, found['commits'], found)
        refuse_misnamed(base, found['commits'])
        if args.pr:
            through_pull_request(args, base, found)
        elif not on_base(found['commits'], base):
            send(base, base, args.check, found)
        fetch(base)
        if not on_base(found['commits'], base):
            raise Stop(f'push: origin/{base} does not hold the commits yet; rerun')
        git_run.step('main', prune_branch.fast_forward(base, False))
        found['level'] = out(['git', 'rev-parse', 'HEAD']) == out(['git', 'rev-parse', f'origin/{base}'])


# --- before the commit -------------------------------------------------------------------------------

def cmd_plan(args, found):
    top = main_checkout(args.repo)
    base, own = base_branch(), commit_ids(args.own)
    fetched = sh(['git', 'fetch', '-q', 'origin', base])[0] == 0
    found.update(base=base, on=out(['git', 'branch', '--show-current']), ahead=len(ahead_of(base)), behind=behind(base),
                 fetched=fetched, branch=None, problems=[])

    def name_branch():
        if args.pr:
            found['branch'] = branch_for(args.pr, own[-1] if own else '')

    for check in (lambda: refuse_off_base(base), lambda: refuse_foreign(base, own, found), refuse_staged,
                  lambda: refuse_not_in_place(top, named_files(top, args.paths), found), name_branch):
        try:
            check()
        except Stop as stop:
            found['problems'].append(str(stop))


def cmd_sync(args, found):
    main_checkout(args.repo)
    with landing_lock():
        base = base_branch()
        refuse_off_base(base)
        fetch(base)
        refuse_foreign(base, commit_ids(args.own), found)
        if behind(base):
            if ahead_of(base):
                raise Stop(f"sync: origin/{base} moved after this landing's commits were made; finish them first: "
                           f'agent-flow land push puts them on top')
            said = prune_branch.fast_forward(base, False)
            if said.startswith('skipped: '):
                raise Stop(f'sync: {base} stays behind origin/{base}: {said.removeprefix("skipped: ")}')
        found.update(base=base, head=out(['git', 'rev-parse', 'HEAD']))


# --- the command line --------------------------------------------------------------------------------

def file_path(value):
    return str(Path(value).resolve())   # before the main checkout becomes the current folder


def parser():
    top = argparse.ArgumentParser(prog='agent-flow land', description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = top.add_subparsers(dest='step', required=True)

    def step(name, run, own=True):
        command = steps.add_parser(name)
        command.set_defaults(run=run)
        command.add_argument('--repo', default='.', type=file_path, metavar='DIR', help='the main checkout')
        if own:
            command.add_argument('--own', action='append', metavar='SHA',
                                 help='a commit this landing made earlier; repeatable')
        return command

    plan = step('plan', cmd_plan)
    plan.add_argument('--pr', metavar='<type>/<slug>', help='the branch a pull request would come from')
    plan.add_argument('paths', nargs='*', metavar='PATH', help='files the commit would hold')
    step('sync', cmd_sync)
    commit = step('commit', cmd_commit)
    commit.add_argument('-F', dest='message_file', required=True, type=file_path, metavar='FILE', help='the commit message')
    commit.add_argument('--allow-large', metavar='REASON', help="the person's go for a commit over the size limit")
    commit.add_argument('paths', nargs='+', metavar='PATH', help='a file, from the repo\'s top or absolute')
    push = step('push', cmd_push, own=False)
    ending = push.add_mutually_exclusive_group(required=True)
    ending.add_argument('--direct', action='store_true', help='straight to the base branch')
    ending.add_argument('--pr', metavar='<type>/<slug>', help='through a pull request from this new branch')
    push.add_argument('--title', help="the pull request's title")
    push.add_argument('--body-file', type=file_path, metavar='FILE', help="the pull request's body (matt-pr skill)")
    push.add_argument('--reviewer', metavar='LOGIN', help='the GitHub login that approves; verified, then cached')
    push.add_argument('--check', metavar='COMMAND', help='a shell command that must pass on HEAD before the push')
    push.add_argument('commits', nargs='+', metavar='SHA', help="the landing's commits, oldest first")
    return top


def main(argv=None):
    args = parser().parse_args(argv)
    found, code = {}, 0
    with redirect_stdout(sys.stderr):   # the git steps say what they do; stdout is the result alone
        try:
            args.run(args, found)
        except (Stop, RuntimeError, OSError) as error:   # RuntimeError: git, from the guard or small-commits
            found['error'], code = str(error), getattr(error, 'code', 1)
            print(f'land {args.step} stopped at {error}')
    print(json.dumps(found))
    return code


if __name__ == '__main__':
    sys.exit(main())
