"""`agent-flow land` through its command line, against real repositories: a main checkout with a space and
CJK in its path and other people's uncommitted files in it, a local bare origin, and fake_gh.py for GitHub.
Its base branch tracks a remote that does not exist, so a step that forgets to name origin fails.
Run: python3 scripts/run_tests.py -p test_land.py -v"""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import ROOT

COMMANDS = ROOT / 'lib/commands.py'
BASE = 'trunk'   # not `main`: a guessed base would show
TRAILERS = '\n\nWhy: a test\nScope: a note\nVerified: by hand\n'


class LandCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='land 筆記 ')
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name).resolve()
        self.repo, self.origin, self.log = root / 'main co', root / 'origin.git', root / 'calls.log'
        (root / 'bin').mkdir()
        gh = root / 'bin/gh'
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "scripts/tests/fake_gh.py"}" "$@"\n')
        gh.chmod(0o755)
        (root / 'token').touch()
        self.env = {**os.environ, 'PATH': f'{root / "bin"}{os.pathsep}{os.environ["PATH"]}', 'FAKE_GH': str(root),
                    'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null',
                    'WORKTREE_GUARD_STATE': str(root / 'state')}
        self.git(root, 'init', '-q', '--bare', '-b', BASE, str(self.origin))
        self.git(root, 'init', '-q', '-b', BASE, str(self.repo))
        for key, value in (('user.email', 't@example.com'), ('user.name', 'T'), ('approve.reviewer', 'second'),
                           (f'branch.{BASE}.remote', 'upstream'), (f'branch.{BASE}.merge', f'refs/heads/{BASE}')):
            self.git(self.repo, 'config', key, value)
        for name in ('notes/a.md', 'notes/b.md', 'notes/old.md', 'app.json'):
            self.put(name, 'one\n')
        self.git(self.repo, 'add', '.')
        self.git(self.repo, 'commit', '-qm', 'init')
        self.git(self.repo, 'remote', 'add', 'origin', str(self.origin))
        self.git(self.repo, 'push', '-q', 'origin', BASE)
        self.start = self.head()
        self.put('app.json', 'the editor writes here\n')   # never part of a landing
        self.put('draft.md', 'someone else is writing this\n')

    # --- helpers ---

    def git(self, where, *args):
        done = subprocess.run(['git', '-C', str(where), *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(done.returncode, 0, f'git {args}: {done.stderr}')
        return done.stdout.strip()

    def put(self, name, text, root=None):
        path = (root or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def message(self, subject='docs(notes): change a note', body=TRAILERS):
        path = self.root / 'message.txt'
        path.write_text(subject + body)
        return str(path)

    def land(self, step, *args, repo=None):
        """(exit code, the JSON object on stdout, stderr). Anything else on stdout fails the test."""
        done = subprocess.run([sys.executable, str(COMMANDS), 'land', step, '--repo', str(repo or self.repo), *args],
                              capture_output=True, text=True, env=self.env, cwd=self.root)
        self.assertTrue(done.stdout, done.stderr)
        return done.returncode, json.loads(done.stdout), done.stderr

    def ok(self, step, *args, **kwargs):
        code, result, err = self.land(step, *args, **kwargs)
        self.assertEqual(code, 0, (result, err))
        self.assertNotIn('error', result)
        return result

    def refused(self, step, *args, why, code=1, **kwargs):
        got, result, err = self.land(step, *args, **kwargs)
        self.assertEqual(got, code, (result, err))
        self.assertRegex(result['error'], why)
        self.assertIn(f'land {step} stopped at {result["error"].splitlines()[0]}', err)
        return result

    def commit(self, name='notes/a.md', text='two\n', *args):
        self.put(name, text)
        return self.ok('commit', '-F', self.message(), *args, name)['commit']

    def head(self, ref='HEAD', where=None):
        return self.git(where or self.repo, 'rev-parse', ref)

    def origin_base(self):
        return self.head(BASE, self.origin)

    def dirty(self):
        return self.git(self.repo, 'status', '--porcelain', '-uall').splitlines()

    def staged(self):
        return self.git(self.repo, 'diff', '--cached', '--name-only')

    def calls(self, prefix=''):
        return [c for c in self.log.read_text().splitlines() if c.startswith(prefix)] if self.log.exists() else []

    def origin_moves(self, name='elsewhere.md', text='from another machine\n'):
        other = self.root / 'other'
        if not other.exists():
            self.git(self.root, 'clone', '-q', str(self.origin), str(other))
            self.git(other, 'config', 'user.email', 'o@example.com')
            self.git(other, 'config', 'user.name', 'O')
        self.put(name, text, other)
        self.git(other, 'add', '.')
        self.git(other, 'commit', '-qm', 'from another machine')
        self.git(other, 'push', '-q', 'origin', BASE)

    def hook(self, name, body, where=None):
        path = (where or self.repo / '.git') / 'hooks' / name
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o755)
        return path

    OTHERS = ['M app.json', '?? draft.md']   # what setUp leaves uncommitted, and every landing must too


class CommitTest(LandCase):
    def test_the_commit_holds_the_named_files_and_no_others(self):
        self.put('notes/a.md', 'two\n')
        self.put('notes/b.md', 'changed, not named\n')
        self.put('notes/new [1].md', 'new\n')
        self.put('notes/new 1.md', 'a pattern would match this\n')
        (self.repo / 'notes/old.md').unlink()
        done = self.ok('commit', '-F', self.message(), 'notes/a.md', str(self.repo / 'notes/new [1].md'), 'notes/old.md')
        self.assertEqual(done['commit'], self.head())
        self.assertEqual(done['files'], ['notes/a.md', 'notes/new [1].md', 'notes/old.md'])
        self.assertEqual(done['by_hooks'], [])
        self.assertEqual(self.git(self.repo, 'show', '--name-status', '--format=', 'HEAD').split('\n'),
                         ['M\tnotes/a.md', 'A\tnotes/new [1].md', 'D\tnotes/old.md'])
        self.assertEqual(self.dirty(), ['M app.json', ' M notes/b.md', '?? draft.md', '?? "notes/new 1.md"'])
        self.assertEqual(self.origin_base(), self.start, 'a commit reaches no one else')

    def test_what_a_hook_adds_is_reported_apart(self):
        self.hook('pre-commit', 'echo list > catalog.md && git add catalog.md\n')
        self.put('notes/a.md', 'two\n')
        done = self.ok('commit', '-F', self.message(), 'notes/a.md')
        self.assertEqual((done['files'], done['by_hooks']), (['notes/a.md'], ['catalog.md']))

    def test_a_refused_commit_leaves_the_index_and_the_files_as_they_were(self):
        self.put('notes/a.md', 'two\n')
        before = self.dirty()
        result = self.refused('commit', '-F', self.message('changed it', '\n'), 'notes/a.md', why='^small-commits: ')
        self.assertIn('Why:', result['error'])
        self.hook('pre-commit', 'echo list > app.json && git add app.json\necho "broken link in a.md" >&2\nexit 1\n')
        result = self.refused('commit', '-F', self.message(), 'notes/a.md', why='^commit: git refused')
        self.assertIn('broken link in a.md', result['error'])
        self.assertEqual((self.head(), self.staged(), self.dirty()), (self.start, '', before))

    def test_a_large_commit_needs_the_users_go(self):
        self.put('notes/a.md', 'line\n' * 310)
        self.refused('commit', '-F', self.message(), 'notes/a.md', why='over 300')
        self.ok('commit', '-F', self.message(), '--allow-large', 'one transcript', 'notes/a.md')
        self.put('notes/b.md', 'line\n' * 700)
        own = ('--own', self.head())
        self.refused('commit', *own, '-F', self.message(), 'notes/b.md', why='over 600')
        self.refused('commit', *own, '-F', self.message(), '--allow-large', 'one file', 'notes/b.md', why='Large-commit:')
        large = self.message(body=TRAILERS + 'Large-commit: one file\n')
        self.ok('commit', *own, '-F', large, '--allow-large', 'one file', 'notes/b.md')

    def test_what_it_cannot_commit_exactly_is_refused_before_anything_is_staged(self):
        self.put('notes/a.md', 'two\n')
        for path, why in (('notes', 'is a folder'), ('../message.txt', 'outside'), ('.git/config', "git's own"),
                          ('notes/none.md', 'no file')):
            self.refused('commit', '-F', self.message(), 'notes/a.md', path, why=why)
        self.refused('commit', '-F', str(self.root / 'none.txt'), 'notes/a.md', why='message file')
        self.refused('commit', '-F', self.message(), 'notes/b.md', why='nothing to commit')
        self.assertEqual(self.staged(), '')
        self.git(self.repo, 'add', 'app.json')
        self.refused('commit', '-F', self.message(), 'notes/a.md', why='already staged.*app.json')
        self.assertEqual((self.staged(), self.head()), ('app.json', self.start))

    def test_a_repo_whose_flow_is_on_lands_only_its_in_place_files(self):
        self.git(self.repo, 'config', 'worktree-guard.flow', 'true')
        self.git(self.repo, 'config', '--add', 'worktree-guard.inPlace', 'notes/*')
        self.put('notes/a.md', 'two\n')
        self.put('raw/source.md', 'a source\n')
        (self.repo / 'notes/old.md').unlink()
        result = self.refused('commit', '-F', self.message(), 'notes/a.md', 'raw/source.md', why='in-place')
        self.assertEqual(result['not_in_place'], ['raw/source.md'])
        self.assertIn('/worktree-flow --in-place', result['error'])
        self.assertEqual(self.staged(), '')
        self.ok('commit', '-F', self.message(), 'notes/a.md', 'notes/old.md')

    def test_it_works_only_on_the_base_branch_of_the_main_checkout(self):
        self.put('notes/a.md', 'two\n')
        args = ('-F', self.message(), 'notes/a.md')
        linked = self.root / 'linked'
        self.git(self.repo, 'worktree', 'add', '-q', '--detach', str(linked))
        self.refused('commit', *args, repo=linked, why='linked worktree')
        self.refused('commit', *args, repo=self.root, why='not in a git repository')
        self.git(self.repo, 'switch', '-qc', 'side')
        self.refused('commit', *args, why=f'on side, not {BASE}')
        self.git(self.repo, 'switch', '-q', '--detach', BASE)
        self.refused('commit', *args, why='detached HEAD')
        self.git(self.repo, 'switch', '-q', BASE)
        (self.repo / '.git/MERGE_HEAD').write_text(self.start + '\n')
        self.refused('commit', *args, why='in progress')

    def test_a_commit_that_is_not_the_landings_stops_it(self):
        first = self.commit()
        self.put('notes/b.md', 'two\n')
        result = self.refused('commit', '-F', self.message(), 'notes/b.md', why='1 commit.* origin lacks')
        self.assertEqual(result['foreign'], [first])
        self.ok('commit', '--own', first, '-F', self.message(), 'notes/b.md')

    def test_one_landing_at_a_time(self):
        self.put('notes/a.md', 'two\n')
        with open(self.repo / '.git/agent-flow-land.lock', 'w') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.refused('commit', '-F', self.message(), 'notes/a.md', why='another landing')
        self.ok('commit', '-F', self.message(), 'notes/a.md')


class SyncTest(LandCase):
    def test_a_base_behind_origin_moves_and_uncommitted_files_stay(self):
        self.assertEqual(self.ok('sync'), {'base': BASE, 'head': self.start})
        self.origin_moves()
        self.assertEqual(self.ok('sync')['head'], self.origin_base())
        self.assertEqual((self.head(), self.dirty()), (self.origin_base(), self.OTHERS))

    def test_a_base_that_cannot_move_is_left_alone(self):
        self.origin_moves('draft.md')
        self.refused('sync', why='^sync: .*draft.md')
        self.assertEqual((self.head(), self.dirty()), (self.start, self.OTHERS))

    def test_commits_origin_lacks(self):
        first = self.commit()
        self.assertEqual(self.refused('sync', why='1 commit.* origin lacks')['foreign'], [first])
        self.assertEqual(self.ok('sync', '--own', first)['head'], first)
        self.origin_moves()
        self.refused('sync', '--own', first, why='moved.*land push')


class PushDirectTest(LandCase):
    def test_the_commits_go_straight_to_the_base(self):
        commit = self.commit()
        done = self.ok('push', '--direct', commit)
        self.assertEqual(done, {'base': BASE, 'commits': [commit], 'branch': None, 'pr': None, 'rebased': False, 'level': True})
        self.assertEqual((self.origin_base(), self.head()), (commit, commit))
        self.assertEqual(self.git(self.origin, 'for-each-ref', '--format=%(refname)'), f'refs/heads/{BASE}')
        self.assertEqual((self.calls(), self.dirty()), ([], self.OTHERS))
        self.assertEqual(self.ok('push', '--direct', commit)['commits'], [commit], 'landed already: nothing to do')

    def test_a_refused_push_keeps_the_commit_for_the_next_try(self):
        commit = self.commit()
        hook = self.hook('pre-receive', 'echo "protected branch" >&2\nexit 1\n', self.origin)
        result = self.refused('push', '--direct', commit, why='^push: .*protected branch')
        self.assertEqual((result['commits'], self.head(), self.origin_base()), ([commit], commit, self.start))
        hook.unlink()
        self.ok('push', '--direct', commit)
        self.assertEqual(self.origin_base(), commit)

    def test_only_the_named_commits_go(self):
        first = self.commit()
        self.git(self.repo, 'commit', '-qam', 'made by hand')
        extra = self.head()
        self.assertEqual(self.refused('push', '--direct', first, why='1 commit.* origin lacks')['foreign'], [extra])
        self.refused('push', '--direct', first, extra, '0' * 40, why='0000000')
        unsaid = subprocess.run([sys.executable, str(COMMANDS), 'land', 'push', '--repo', str(self.repo), first],
                                capture_output=True, text=True, env=self.env)
        self.assertEqual((unsaid.returncode, unsaid.stdout), (2, ''), 'the ending is always said')
        self.assertEqual(self.origin_base(), self.start)

    def test_new_ids_are_reported_when_uncommitted_changes_do_not_come_back(self):
        first = self.commit()
        self.origin_moves()
        hook = self.hook('post-rewrite', 'echo "the editor saved again" > app.json\n')   # mid-rebase
        stopped = self.refused('push', '--direct', first, why='git stash')
        hook.unlink()
        moved = self.git(self.repo, 'rev-list', '--reverse', f'origin/{BASE}..HEAD').split()
        self.assertEqual((stopped['commits'], stopped['rebased']), (moved, True))
        self.assertNotEqual(moved, [first])
        self.assertIn('the editor writes here', self.git(self.repo, 'stash', 'show', '-p'))
        self.assertEqual(self.ok('push', '--direct', *moved)['level'], True)

    def test_commits_named_out_of_order_or_from_elsewhere_are_refused(self):
        first = self.commit()
        second = self.commit('notes/b.md', 'two\n', '--own', first)
        self.git(self.repo, 'branch', 'side', first)
        side = self.git(self.repo, 'commit-tree', f'{self.start}^{{tree}}', '-p', self.start, '-m', 'on no branch here')
        self.refused('push', '--direct', second, first, why='oldest first')
        self.refused('push', '--direct', first, second, side, why=f'{side[:7]} is not on {BASE}')
        self.assertEqual(self.origin_base(), self.start)

    def test_when_origin_moved_the_commits_are_put_on_top_and_checked_again(self):
        first = self.commit()
        second = self.commit('notes/b.md', 'two\n', '--own', first)
        self.origin_moves()
        moved, seen = self.origin_base(), self.root / 'checked.log'
        done = self.ok('push', '--direct', '--check', f'git rev-parse HEAD >> "{seen}"', first, second)
        self.assertTrue(done['rebased'])
        self.assertNotIn(first, done['commits'])
        self.assertEqual(self.git(self.repo, 'rev-list', '--reverse', f'{moved}..{BASE}').split(), done['commits'])
        self.assertEqual(self.origin_base(), done['commits'][-1])
        self.assertEqual(seen.read_text().split()[-1], done['commits'][-1], 'what was pushed is what was checked')
        self.assertEqual((self.dirty(), self.git(self.repo, 'stash', 'list')), (self.OTHERS, ''))

    def test_a_rebase_that_cannot_be_clean_is_not_started_or_is_undone(self):
        commit = self.commit()
        self.origin_moves('app.json', 'changed on origin\n')
        self.refused('push', '--direct', commit, why='^rebase: .*app.json')
        self.git(self.repo, 'restore', 'app.json')
        self.origin_moves('notes/a.md', 'changed on origin too\n')
        self.refused('push', '--direct', commit, why='^rebase: .*conflict')
        self.assertEqual((self.head(), self.git(self.repo, 'branch', '--show-current')), (commit, BASE))
        self.assertFalse((self.repo / '.git/rebase-merge').exists())

    def test_a_failed_check_stops_before_the_push(self):
        commit = self.commit()
        result = self.refused('push', '--direct', '--check', 'echo "ERROR: catalog is stale"; exit 3', commit, why='^check')
        self.assertIn('catalog is stale', result['error'])
        self.assertEqual((self.head(), self.origin_base()), (commit, self.start))


class PushPrTest(LandCase):
    def with_text(self, *args):
        body = self.root / 'body.md'
        body.write_text('What changed.\n')
        return ('--title', 'docs(notes): add a note', '--body-file', str(body), *args)

    def prs(self):
        return json.loads((self.root / 'prs.json').read_text())

    def test_it_lands_through_a_reviewed_pull_request_and_leaves_only_the_tag(self):
        commit = self.commit('notes/new.md', 'new\n')
        done = self.ok('push', '--pr', 'docs/note-new', *self.with_text(), commit)
        self.assertEqual(done, {'base': BASE, 'commits': [commit], 'branch': 'docs/note-new',
                                'pr': 'https://github.com/o/r/pull/7', 'rebased': False, 'level': True})
        (pr,) = self.prs()
        self.assertEqual((pr['state'], pr['approved'], pr['title'], pr['body'], pr['headRefOid']),
                         ('MERGED', ['second'], 'docs(notes): add a note', 'What changed.\n', commit))
        self.assertEqual(self.git(self.origin, 'for-each-ref', '--format=%(refname)', 'refs/heads', 'refs/tags').split(),
                         [f'refs/heads/{BASE}', 'refs/tags/archive/note-new'])
        self.assertEqual(self.head('archive/note-new^{commit}', self.origin), commit)
        self.assertEqual(self.git(self.repo, 'rev-list', '--parents', '-1', 'HEAD').split()[1:], [self.start, commit])
        self.assertEqual(self.git(self.repo, 'branch', '--format=%(refname:short)'), BASE)
        self.assertEqual(self.dirty(), self.OTHERS)

    def test_a_stopped_landing_is_finished_by_the_same_command(self):
        commit = self.commit('notes/new.md', 'new\n')
        push = ('push', '--pr', 'docs/note-new', *self.with_text(), commit)
        for stage in ('review', 'merge'):
            (self.root / f'fail-{stage}').touch()
            result = self.refused(*push, why=f'^{stage}: ')
            self.assertEqual((result['branch'], result['pr']), ('docs/note-new', 'https://github.com/o/r/pull/7'))
            (self.root / f'fail-{stage}').unlink()
        self.origin_moves()   # someone else lands meanwhile: the pull request is left as it was reviewed
        done = self.ok(*push)
        self.assertEqual((done['commits'], done['rebased'], done['level']), ([commit], False, True))
        self.assertEqual((len(self.calls('pr create')), self.prs()[0]['approved']), (1, ['second']))

    def test_one_merged_by_hand_is_tidied_up(self):
        commit = self.commit('notes/new.md', 'new\n')
        push = ('push', '--pr', 'docs/note-new', *self.with_text(), commit)
        (self.root / 'fail-review').touch()
        self.refused(*push, why='^review: ')
        subprocess.run([str(self.root / 'bin/gh'), 'pr', 'merge', '7', '--merge'], env=self.env, check=True, capture_output=True)
        self.assertTrue(self.ok(*push)['level'])
        self.assertEqual(self.git(self.origin, 'for-each-ref', '--format=%(refname)', 'refs/heads'), f'refs/heads/{BASE}')
        self.assertTrue(self.ok(*push)['level'], 'and once more finds nothing left to do')

    def test_a_closed_pull_request_is_replaced_by_one_from_the_moved_base(self):
        commit = self.commit('notes/new.md', 'new\n')
        push = ('push', '--pr', 'docs/note-new', *self.with_text(), commit)
        self.origin_moves('notes/list.md', 'old list\n')
        (self.root / 'fail-merge').touch()
        commit = self.refused(*push, why='^merge: ')['commits'][0]
        (self.root / 'fail-merge').unlink()
        self.origin_moves()
        prs = self.prs()
        prs[0]['state'] = 'CLOSED'   # what the person does when the pull request can no longer merge
        (self.root / 'prs.json').write_text(json.dumps(prs))
        self.git(self.origin, 'update-ref', '-d', 'refs/heads/docs/note-new')
        done = self.ok(*push[:-1], commit)
        self.assertEqual((done['rebased'], done['level'], done['pr'][-1]), (True, True, '8'))
        tags = self.git(self.origin, 'for-each-ref', '--format=%(*objectname)', 'refs/tags/archive').split()
        self.assertEqual(sorted(tags), sorted([commit, *done['commits']]), 'the first try keeps its tag')

    def test_a_name_used_before_is_dated(self):
        self.ok('push', '--pr', 'docs/note-new', *self.with_text(), self.commit('notes/new.md', 'new\n'))
        self.git(self.repo, 'tag', '-d', 'archive/note-new')   # another machine made it
        second = self.commit('notes/new.md', 'new again\n')
        self.assertRegex(self.ok('plan', '--own', second, '--pr', 'docs/note-new')['branch'], r'^docs/note-new-\d{8}$')
        done = self.ok('push', '--pr', 'docs/note-new', *self.with_text(), second)
        self.assertRegex(done['branch'], r'^docs/note-new-\d{8}$')
        self.assertEqual((done['pr'], done['level']), ('https://github.com/o/r/pull/8', True))
        self.assertEqual(self.git(self.origin, 'show', f'{BASE}:notes/new.md'), 'new again')

    def test_what_would_stop_it_later_stops_it_before_the_push(self):
        commit = self.commit('notes/new.md', 'new\n')
        self.refused('push', '--pr', 'docs/note-new', commit, why='--title and --body-file')
        self.refused('push', '--pr', 'note new', *self.with_text(), commit, why='<type>/<slug>')
        (self.root / 'token').unlink()
        self.refused('push', '--pr', 'docs/note-new', *self.with_text(), commit, why='^reviewer: no gh token')
        self.git(self.repo, 'config', '--unset', 'approve.reviewer')
        self.refused('push', '--pr', 'docs/note-new', *self.with_text(), commit, why='^reviewer: none cached', code=3)
        self.assertEqual(self.git(self.origin, 'for-each-ref', '--format=%(refname)'), f'refs/heads/{BASE}')
        (self.root / 'token').touch()
        self.ok('push', '--pr', 'docs/note-new', *self.with_text('--reviewer', 'second'), commit)

    def test_when_origin_moved_before_the_push_the_pull_request_starts_from_there(self):
        commit = self.commit('notes/new.md', 'new\n')
        self.origin_moves()
        moved = self.origin_base()
        seen = self.root / 'checked.log'
        done = self.ok('push', '--pr', 'docs/note-new', '--check', f'git rev-parse HEAD > "{seen}"', *self.with_text(), commit)
        self.assertEqual((done['rebased'], done['level'], seen.read_text().split()), (True, True, done['commits']))
        self.assertEqual(self.head(f'{done["commits"][0]}^'), moved)


class PlanTest(LandCase):
    def test_it_says_what_a_landing_would_meet_and_changes_nothing(self):
        clean = {'base': BASE, 'on': BASE, 'ahead': 0, 'behind': 0, 'fetched': True, 'branch': None, 'problems': []}
        self.assertEqual(self.ok('plan', 'notes/a.md'), clean)
        self.git(self.repo, 'config', 'worktree-guard.flow', 'true')
        self.git(self.repo, 'config', '--add', 'worktree-guard.inPlace', 'notes/*')
        first = self.commit()
        self.origin_moves()
        self.put('raw/source.md', 'a source\n')
        self.git(self.repo, 'add', 'draft.md')
        plan = self.ok('plan', '--pr', 'docs/note-new', 'notes/b.md', 'raw/source.md')
        self.assertEqual((plan['ahead'], plan['behind'], plan['branch']), (1, 1, 'docs/note-new'))
        for problem in ('origin lacks', 'already staged', r'in-place.*raw/source\.md'):
            self.assertTrue(any(re.search(problem, p) for p in plan['problems']), (problem, plan['problems']))
        self.assertEqual((self.head(), self.staged()), (first, 'draft.md'))
        self.git(self.repo, 'switch', '-qc', 'side')
        self.assertIn(f'on side, not {BASE}', ' '.join(self.ok('plan')['problems']))

    def test_it_still_answers_offline(self):
        self.git(self.repo, 'remote', 'set-head', 'origin', BASE)
        shutil.move(self.origin, self.root / 'gone.git')
        plan = self.ok('plan')
        self.assertEqual((plan['base'], plan['fetched']), (BASE, False))


if __name__ == '__main__':
    unittest.main()
