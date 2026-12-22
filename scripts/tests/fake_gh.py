#!/usr/bin/env python3
"""A stand-in for `gh` that keeps its pull requests in $FAKE_GH/prs.json and merges them for real on the
bare repository $FAKE_GH/origin.git, so a test of a landing can read the outcome from git.

It answers only the calls the git steps make and fails on any other. $FAKE_GH/calls.log lists them.
A file $FAKE_GH/fail-<call> (fail-review, fail-merge) makes that call fail; no $FAKE_GH/token file
means the reviewer account is not signed in.
"""
import json
import os
from pathlib import Path
import subprocess
import sys

HOME = Path(os.environ['FAKE_GH'])
AUTHOR, REVIEWER, TOKEN = 'owner', 'second', 'tok-second'
PRS = HOME / 'prs.json'


def git(*args):
    done = subprocess.run(['git', '--git-dir', str(HOME / 'origin.git'), '-c', 'user.name=GitHub',
                           '-c', 'user.email=noreply@example.invalid', *args], capture_output=True, text=True)
    return done.returncode, done.stdout.strip()


def option(args, name):
    return args[args.index(name) + 1]


def merged_tree(pr):
    """The tree GitHub's merge would make, or None on a conflict."""
    code, text = git('merge-tree', '--write-tree', pr['baseRefName'], pr['headRefOid'])
    return text.splitlines()[0] if code == 0 else None


def answer(args, prs):
    """What gh prints; None fails the call."""
    call = ' '.join(args[:2])
    if call == 'repo view':
        return 'o/r'
    if call == 'api user':
        return REVIEWER if os.environ.get('GH_TOKEN') == TOKEN else AUTHOR
    if call == 'auth token':
        return TOKEN if (HOME / 'token').exists() else None
    if call == 'api repos/o/r':
        return '1'
    if call == 'pr list':
        if '--base' in args:
            return '[]'
        return json.dumps([pr for pr in reversed(prs) if pr['headRefName'] == option(args, '--head')])
    if call == 'pr create':
        head = git('rev-parse', '--verify', option(args, '--head'))[1]
        number = len(prs) + 7
        git('update-ref', f'refs/pull/{number}/head', head)
        prs.append({'number': number, 'url': f'https://github.com/o/r/pull/{number}', 'state': 'OPEN',
                    'title': option(args, '--title'), 'headRefName': option(args, '--head'),
                    'baseRefName': option(args, '--base'), 'headRefOid': head, 'author': {'login': AUTHOR},
                    'body': Path(option(args, '--body-file')).read_text(), 'approved': []})
        return prs[-1]['url']
    pr = next(pr for pr in prs if str(pr['number']) == args[2])
    if (HOME / f'fail-{args[1]}').exists():
        return None
    if call == 'pr view':
        fields = option(args, '--json')
        if fields == 'reviews':
            return ' '.join(pr['approved'])
        if fields == 'mergeStateStatus':
            return 'CLEAN' if merged_tree(pr) else 'DIRTY'
        return json.dumps(pr)
    if call == 'pr review':
        pr['approved'].append(REVIEWER if os.environ.get('GH_TOKEN') == TOKEN else AUTHOR)
        return ''
    if call == 'pr merge':
        commit = git('commit-tree', merged_tree(pr), '-p', pr['baseRefName'], '-p', pr['headRefOid'], '-m', 'merge')[1]
        git('update-ref', f'refs/heads/{pr["baseRefName"]}', commit)
        pr['state'] = 'MERGED'
        return ''
    return None


def main():
    args = sys.argv[1:]
    with open(HOME / 'calls.log', 'a') as log:
        log.write(' '.join(args) + '\n')
    prs = json.loads(PRS.read_text()) if PRS.exists() else []
    said = answer(args, prs)
    PRS.write_text(json.dumps(prs))
    if said is None:
        print(f'fake gh: no to {" ".join(args)}', file=sys.stderr)
        return 1
    print(said)
    return 0


if __name__ == '__main__':
    sys.exit(main())
