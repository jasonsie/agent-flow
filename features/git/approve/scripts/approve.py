#!/usr/bin/env python3
"""approve: land a reviewed branch: the six git step skills, in order, as one resumable run.

  ai-dotfiles approve [--title T --body-file F] [--reviewer LOGIN] [--dry-run]   the branch checked out here
  ai-dotfiles approve <n> [--reviewer LOGIN] [--dry-run]                         PR #n, from any session

The user has reviewed the branch and said "approve"; the commits and the PR body are already
written. Each step is its own skill, with its own command, and is skipped when already done,
so a run that stopped can be rerun:

  preflight   a branch other than the base, no tracked changes        (git_run)
  reviewer    this repo's reviewer, verified and cached               (approve-pr)
  push        the branch to origin                                    (push-branch, git push)
  pr          the open PR, or a new one from --title and --body-file  (open-pr, git pr)
  review      an approval as the reviewer                             (approve-pr, git review)
  tag         archive/<name> at the branch tip, pushed                (archive-tag, git tag)
  merge       a merge commit                                          (merge-pr, git merge)
  prune       base checked out and pulled; branch deleted everywhere  (prune-branch, git prune)
  main        run in a linked worktree: the main checkout fast-forwarded, as below
  worktree    run in a linked worktree: it is deleted, last, so only the archive tag is left;
              kept, with why, unless worktree-guard made it in a repo whose flow is on, no other
              live session owns it and it holds nothing origin lacks (prune-branch, worktree-guard)

With a PR number nothing is local: no branch, no worktree, no preflight. The PR is read from
GitHub, then, each step skipped when done:

  reviewer    as above, checked against the PR's author               (approve-pr)
  review      an approval as the reviewer                             (approve-pr)
  tag         archive/<name> at the PR's head, pushed                 (archive-tag)
  merge       a merge commit                                          (merge-pr)
  branch      the branch deleted on origin                            (prune-branch)
  main        the main checkout fast-forwarded to origin/<base>, only when git can without
              touching uncommitted files (never a stash or reset); otherwise skipped, with why

Run in the linked worktree that holds PR <n>'s work (its branch checked out there, or the guard's
record naming the branch or the PR), that worktree ends as in the one-run form: prune before main,
worktree after it. Any other worktree is left alone, and so is that one while it holds uncommitted
files or commits the PR's head lacks: then its branch and folder stay (a skipped: worktree line).

An open PR whose base is not the default branch, such as a stacked one (`worktree new --on`), is
refused in both forms at `base`: the base's PR is open, closed or missing, or it has landed and
this PR still points at it. Land the base first; GitHub then points the stacked PR at the default
branch, and it lands like any other. After a merge, the open PRs based on the merged branch are
pointed at its base (retarget) before the branch is deleted.

With --dry-run nothing is fetched (a fetch writes refs): the plan reads what the last fetch left.
When the run's worktree is deleted, the last line says where the session is: the main checkout.

Nothing is undone on failure: the run stops, names the step, and exits 1. Exit 3 means no
reviewer is known for this repo: ask the user which login reviews here and rerun with
--reviewer. Python 3.11+, stdlib only; needs git and an authenticated gh.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
import git_run  # noqa: E402  (the bundle's runner, in features/git/scripts)
from git_run import Stop  # noqa: E402

git_run.use('push-branch', 'open-pr', 'approve-pr', 'archive-tag', 'merge-pr', 'prune-branch')
import approve_pr  # noqa: E402
import archive_tag  # noqa: E402
import merge_pr  # noqa: E402
import open_pr  # noqa: E402
import prune_branch  # noqa: E402
import push_branch  # noqa: E402

NO_REVIEWER = approve_pr.NO_REVIEWER


def at(name, work, *args, **kwargs):
    """work(...), with a command that failed inside it reported under the step's name: a Stop from
    the runner starts with the command (`git push: ...`), which three steps share."""
    try:
        return work(*args, **kwargs)
    except Stop as stop:
        if ' ' not in str(stop).split(':', 1)[0]:   # one word: a step named it already
            raise
        raise Stop(f'{name}: {stop}', stop.code) from None


def tag(repo, pr, dry, ref=None):
    if dry and ref and git_run.sh(['git', 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}'])[0] != 0:
        return f'would tag {archive_tag.stem(repo.branch)} at {ref[:7]} and push it (the head is not fetched in a dry run)'
    name = archive_tag.archive(repo.branch, pr.get('title') or repo.branch, True, f'origin/{repo.base}',
                               extra=(f'PR: {pr["url"]}',), dry=dry, ref=ref)
    if not name:
        return 'no commits of its own; no tag'
    return archive_tag.push_tag(name, dry=dry)


def refuse_stacked(number, base):
    """Stop unless PR #number's base is the default branch: a merge into any other puts the work
    there, not on the default one, even when that branch was abandoned. The base's own PR only
    picks the message."""
    default = git_run.default_branch()
    if not base or base == default:
        return
    text = git_run.out(['gh', 'pr', 'list', '--head', base, '--state', 'all', '--limit', '5',
                        '--json', 'number,url,state'], what='gh pr list')
    states = {pr['state']: pr['number'] for pr in json.loads(text or '[]')}
    point = f'gh pr edit {number} --base {default}'
    if 'OPEN' in states:
        raise Stop(f'base: PR #{number} is stacked on {base}, whose PR #{states["OPEN"]} is still open; land that '
                   f'first (approve {states["OPEN"]}), then rerun')
    if 'MERGED' in states:
        raise Stop(f'base: {base} has landed but PR #{number} still points at it; point it at {default} '
                   f'({point}), then rerun')
    if 'CLOSED' in states:
        raise Stop(f'base: PR #{number} is based on {base}, whose PR #{states["CLOSED"]} was closed, not merged; '
                   f'reopen and land that first, or point this one at {default} ({point}) and check its diff, '
                   'then rerun')
    raise Stop(f'base: PR #{number} is based on {base}, which is not {default} and has no PR, so it has not '
               f'landed; land it first, or point this PR at {default} ({point}) and check its diff, then rerun')


def retarget(repo, base, dry):
    """Point the open PRs stacked on the branch just merged at `base`, the merged PR's own, before
    the branch goes.
    GitHub's auto-delete does this itself, but deleting the branch by push first closes them."""
    text = git_run.out(['gh', 'pr', 'list', '--base', repo.branch, '--state', 'open', '--json', 'number'],
                       what='gh pr list')
    for above in json.loads(text or '[]'):
        git_run.act(['gh', 'api', '-X', 'PATCH', f'repos/{repo.slug}/pulls/{above["number"]}', '-f',
                     f'base={base}', '--silent'], dry)
        git_run.step('retarget', f'#{above["number"]} -> {base}')


def pull_request(number, dry=False):
    """(Repo, pr) from GitHub's view of PR #number; the PR's head is fetched so it can be tagged
    (a dry run fetches nothing: a fetch writes refs)."""
    fields = 'number,url,state,title,headRefName,baseRefName,headRefOid,author'
    pr = json.loads(git_run.out(['gh', 'pr', 'view', str(number), '--json', fields], what='gh pr view'))
    if pr['state'] == 'CLOSED':
        raise Stop(f'pr: PR #{number} is closed, not merged; reopen it or open another')
    base = pr['baseRefName']
    git_run.act(['git', 'fetch', '-q', 'origin', base, f'refs/pull/{number}/head'], dry)
    slug, _ = git_run.github()
    return git_run.Repo(base, pr['headRefName'], pr['headRefOid'], slug, pr['author']['login']), pr


def run_number(args):
    if args.title or args.body_file:
        raise Stop('approve: --title and --body-file belong to the one-run form (no PR number)')
    dry = args.dry_run
    step = git_run.step
    repo, pr = at('pr', pull_request, args.pr, dry)
    step('pr', f'#{pr["number"]} {pr["state"].lower()}: {repo.branch} -> {repo.base} in {repo.slug}, by {repo.author}')
    if pr['state'] == 'OPEN':
        at('base', refuse_stacked, pr['number'], repo.base)
    login, token = at('reviewer', approve_pr.reviewer, repo, args.reviewer, dry)
    step('reviewer', login)
    step('review', at('review', approve_pr.review, pr, login, token, dry))
    step('tag', at('tag', tag, repo, pr, dry, ref=repo.tip))
    step('merge', at('merge', merge_pr.merge, pr, dry))
    at('retarget', retarget, repo, repo.base, dry)
    step('branch', 'deleted on origin' if at('branch', prune_branch.delete_remote, repo.branch, dry) else 'gone already')
    back = at('prune', prune_branch.finish, repo, dry, number=pr['number'])
    print(('would land ' if dry else 'landed ') + pr['url'])
    if back:
        print(back)


def run(args):
    if args.pr:
        return run_number(args)
    dry = args.dry_run
    step = git_run.step
    repo = at('preflight', git_run.preflight)
    step('preflight', f'{repo.branch} -> {repo.base} in {repo.slug}, as {repo.author}')
    login, token = at('reviewer', approve_pr.reviewer, repo, args.reviewer, dry)
    step('reviewer', login)
    step('push', at('push', push_branch.push, repo, dry))
    pr, said = at('pr', open_pr.pull_request, repo, args.title, args.body_file, dry)
    step('pr', said)
    if pr['state'] == 'OPEN':
        at('base', refuse_stacked, pr['number'], pr.get('baseRefName'))
    step('review', at('review', approve_pr.review, pr, login, token, dry))
    step('tag', at('tag', tag, repo, pr, dry))
    step('merge', at('merge', merge_pr.merge, pr, dry))
    at('retarget', retarget, repo, pr.get('baseRefName') or repo.base, dry)  # repo.base is the default
    back = at('prune', prune_branch.finish, repo, dry)
    print(('would land ' if dry else 'landed ') + pr['url'])
    if back:
        print(back)


def configure(parser):
    parser.prog = 'ai-dotfiles approve'
    parser.add_argument('pr', nargs='?', type=int, help='land this PR number, from any session; without it, the branch checked out here')
    parser.add_argument('--title', help='the PR title, when no PR is open for the branch')
    parser.add_argument('--body-file', help='the PR body (pr skill), when no PR is open for the branch')
    parser.add_argument('--reviewer', metavar='LOGIN', help='the GitHub login that approves; verified, then cached')


def main(argv=None):
    return git_run.cli('approve', __doc__, run, configure, argv)


if __name__ == '__main__':
    sys.exit(main())
