"""ship-pr: checks, push as <type>/<slug>, PR, worktree deleted; git, gh and the checks faked as in test_git_skills.

The worktree-side cleanup (`worktree shipped`) is tested for real in test_worktree_guard.py.
Run: python3 -m unittest discover -s scripts/tests -p 'test_ship_pr.py' -v
"""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from support import ROOT
from test_git_skills import FAIL, OK, OLD, PR, TIP, land  # also loads the step skills

SCRIPT = ROOT / 'skills/git/ship-pr/scripts/ship_pr.py'
SPEC = importlib.util.spec_from_file_location('ship_pr', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
ship = importlib.util.module_from_spec(SPEC)
sys.modules['ship_pr'] = ship
SPEC.loader.exec_module(ship)

VERIFY = '''# Notes

## Verify

```bash
python3 -m unittest discover -s scripts/tests      # Python 3.11+
shellcheck scripts/*.sh scripts/ai-dotfiles
# a comment line
bash scripts/healthcheck.sh
```

## Next
```bash
echo not a check
```
'''
CHECKS = ['python3 -m unittest discover -s scripts/tests', 'shellcheck scripts/*.sh scripts/ai-dotfiles',
          'bash scripts/healthcheck.sh']
NEW_PR = 'https://github.com/o/r/pull/8'


class ChecksTest(unittest.TestCase):
    def test_the_commands_of_the_verify_block_without_comments(self):
        self.assertEqual(ship.checks_of(VERIFY), CHECKS)

    def test_no_verify_section_means_no_checks(self):
        self.assertEqual(ship.checks_of('# Repo\n\n```bash\nrm -rf /\n```\n'), [])

    def test_a_fence_of_another_language_before_the_verify_block_is_skipped_whole(self):
        before = '# Repo\n\n```yaml\nDate: 2026-11-01\n## Verify\n```\n\n```text\nnot a check\n```\n\n'
        self.assertEqual(ship.checks_of(before + VERIFY), CHECKS)

    def test_a_fence_of_another_language_inside_the_verify_block_runs_nothing(self):
        self.assertEqual(ship.checks_of('## Verify\n\n```yaml\nkey: value\n```\n\n```bash\nmake test\n```\n'),
                         ['make test'])


class ShipTest(unittest.TestCase):
    """A worktree `worktree new` made: <main>/.claude/worktrees/fix-x, detached, work fix/x."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ship 空間 ')
        self.addCleanup(self.temp.cleanup)
        self.main = Path(self.temp.name).resolve() / 'repo'
        self.linked = self.main / '.claude/worktrees/fix-x'
        self.linked.mkdir(parents=True)
        (self.linked / 'AGENTS.md').write_text(VERIFY)
        (self.main / '.claude/worktrees/fix-x.json').write_text(json.dumps({'name': 'fix-x', 'work': 'fix/x'}))
        self.body = self.main / 'body.md'
        self.body.write_text('## Summary\n')
        self.shipped = Mock(return_value=(True, ['worktree-guard: removed fix-x (fix/x); its session is back in ' + str(self.main)]))
        self.answers = {
            'git rev-parse --show-toplevel': str(self.linked),
            'git branch --show-current': '',   # detached
            'git ls-remote --heads origin refs/heads/fix/x': '',
            'gh pr list': '[]',
            'gh pr create': NEW_PR,
            'bash -c': OK,
        }

    def ship(self, argv=None, **answers):
        argv = ['--title', 'fix(x): the thing', '--body-file', str(self.body)] if argv is None else argv
        with patch.object(ship.guard, 'main_of', return_value=self.main), patch.object(ship.guard, 'shipped', self.shipped):
            return land(argv, ship.main, **{**self.answers, **answers})

    def test_runs_the_checks_pushes_opens_the_pr_then_deletes_the_worktree(self):
        code, output, err, fake = self.ship()
        self.assertEqual(code, 0, output + err)
        steps = [line.split()[0] for line in output.splitlines() if line.startswith(('preflight', 'checks', 'push', 'pr', 'worktree'))]
        self.assertEqual(steps, ['preflight', 'checks', 'push', 'pr', 'worktree'])
        self.assertEqual([c for c in fake.ran('bash -c')], ['bash -c ' + c for c in CHECKS])
        self.assertTrue(fake.ran(f'git push -q origin HEAD:refs/heads/fix/x'))
        self.assertTrue(fake.ran(f'gh pr create --base main --head fix/x --title fix(x): the thing --body-file {self.body}'))
        calls = [c for c, _ in fake.calls]
        order = [next(i for i, c in enumerate(calls) if c.startswith(p)) for p in ('bash -c', 'git push', 'gh pr create')]
        self.assertEqual(order, sorted(order), 'checks, push, then the PR')
        self.assertLess(output.index('pr '), output.index('worktree '), 'the worktree goes after the PR')
        self.assertIn(f'shipped {NEW_PR}', output)
        self.shipped.assert_called_once_with(self.main, 'fix-x')
        self.assertIn('ExitWorktree', output.splitlines()[-1])
        self.assertIn(str(self.main), output.splitlines()[-1])

    def test_the_checks_run_in_the_worktree(self):
        _, _, _, fake = self.ship()
        self.assertEqual({cwd for call, cwd in fake.dirs if call.startswith('bash -c')}, {str(self.linked)})
        self.shipped.assert_called_once_with(self.main, 'fix-x')  # the main checkout, not the folder it deletes

    def test_a_failing_check_stops_before_the_push_naming_the_command(self):
        code, output, err, fake = self.ship(**{'bash -c shellcheck': (2, 'SC1000', 'bad quoting')})
        self.assertEqual(code, 1)
        self.assertIn('checks: `shellcheck scripts/*.sh scripts/ai-dotfiles` failed (exit 2)', err)
        self.assertIn('bad quoting', err)
        self.assertEqual(fake.ran('bash -c'), ['bash -c ' + c for c in CHECKS[:2]], 'later checks do not run')
        for mutating in ('git push', 'gh pr create'):
            self.assertEqual(fake.ran(mutating), [], mutating)
        self.shipped.assert_not_called()

    def test_a_branch_already_on_origin_elsewhere_is_refused(self):
        code, _, err, fake = self.ship(**{'git ls-remote --heads origin refs/heads/fix/x': f'{OLD}\trefs/heads/fix/x'})
        self.assertEqual(code, 1)
        self.assertIn('push: origin already has fix/x at bbbbbbb', err)
        self.assertEqual(fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_not_called()

    def test_a_rerun_after_the_push_skips_it_and_a_known_pr_is_reused(self):
        code, output, err, fake = self.ship([], **{
            'git ls-remote --heads origin refs/heads/fix/x': f'{TIP}\trefs/heads/fix/x',
            'gh pr list': json.dumps([PR])})
        self.assertEqual(code, 0, err)
        self.assertIn('push       already pushed', output)
        self.assertIn('pr         #7 exists (open)', output)
        self.assertEqual(fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_called_once()  # the worktree still goes

    def test_an_existing_pr_needs_no_title_or_body(self):
        code, output, err, fake = self.ship([], **{'gh pr list': json.dumps([PR])})
        self.assertEqual(code, 0, err)
        self.assertIn('shipped https://github.com/o/r/pull/7', output)

    def test_no_pr_and_no_title_or_body_stops_before_the_checks(self):
        code, _, err, fake = self.ship([])
        self.assertEqual(code, 1)
        self.assertIn('ship-pr: no PR for fix/x yet; pass --title and --body-file', err)
        self.assertEqual(fake.ran('bash -c'), [])
        code, _, err, fake = self.ship(['--title', 't', '--body-file', str(self.main / 'missing.md')])
        self.assertEqual(code, 1)
        self.assertIn('body file not found', err)
        self.assertEqual(fake.ran('bash -c'), [])

    def test_a_pr_that_fails_to_open_keeps_the_worktree(self):
        code, _, err, fake = self.ship(**{'gh pr create': (1, '', 'boom')})
        self.assertEqual(code, 1)
        self.assertIn('gh pr create', err)
        self.assertTrue(fake.ran('git push'))
        self.shipped.assert_not_called()

    def test_a_worktree_that_refuses_to_go_is_reported_after_the_pr_exists(self):
        self.shipped.return_value = (False, ['worktree-guard: kept fix-x: 1 uncommitted change(s)'])
        code, output, err, fake = self.ship()
        self.assertEqual(code, 1)
        self.assertIn(f'shipped {NEW_PR}', output)
        self.assertIn('worktree: kept fix-x: 1 uncommitted change(s)', err)

    def test_nothing_ahead_of_the_base_has_nothing_to_ship(self):
        code, _, err, fake = self.ship(**{'git rev-list origin/main..HEAD': ''})
        self.assertEqual(code, 1)
        self.assertIn('nothing to ship', err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push'), [])

    def test_tracked_changes_stop_it(self):
        code, _, err, fake = self.ship(**{'git status --porcelain': ' M a.py'})
        self.assertEqual(code, 1)
        self.assertIn('not committed', err)

    def test_a_folder_that_worktree_new_did_not_make_is_refused(self):
        (self.main / '.claude/worktrees/fix-x.json').unlink()
        code, _, err, fake = self.ship()
        self.assertEqual(code, 1)
        self.assertIn('ship-pr: fix-x was not made by `ai-dotfiles worktree new`', err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push'), [])

    def name_it(self, work):
        """The record a worktree made by `claude -w foo` or a subagent has: Claude's own name as the work."""
        (self.main / '.claude/worktrees/fix-x.json').write_text(json.dumps({'name': 'fix-x', 'work': work}))

    def test_a_work_name_that_is_not_type_slash_slug_needs_work_and_never_becomes_a_branch(self):
        self.name_it('foo')
        code, _, err, fake = self.ship()
        self.assertEqual(code, 1)
        self.assertIn("ship-pr: the work name 'foo' is not <type>/<slug>; pass --work <type>/<slug>", err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_not_called()

    def test_work_names_the_branch_when_the_recorded_name_is_not_one(self):
        self.name_it('foo')
        code, output, err, fake = self.ship(['--work', 'fix/y', '--title', 't', '--body-file', str(self.body)],
                                            **{'git ls-remote --heads origin refs/heads/fix/y': ''})
        self.assertEqual(code, 0, output + err)
        self.assertEqual(fake.ran('git push'), ['git push -q origin HEAD:refs/heads/fix/y'])
        self.assertTrue(fake.ran('gh pr create --base main --head fix/y'))

    def test_work_must_be_type_slash_slug_and_cannot_rename_a_good_name(self):
        self.name_it('foo')
        code, _, err, fake = self.ship(['--work', 'Bar', '--title', 't', '--body-file', str(self.body)])
        self.assertEqual(code, 1)
        self.assertIn("ship-pr: --work 'Bar' is not <type>/<slug>", err)
        self.assertEqual(fake.ran('git push'), [])
        self.name_it('fix/x')
        code, _, err, fake = self.ship(['--work', 'fix/y', '--title', 't', '--body-file', str(self.body)])
        self.assertEqual(code, 1)
        self.assertIn("ship-pr: this worktree's work is already fix/x; --work is only for a name that is not <type>/<slug>", err)
        self.assertEqual(fake.ran('git push'), [])

    def test_dry_run_changes_nothing(self):
        code, output, err, fake = self.ship(['--dry-run', '--title', 't', '--body-file', str(self.body)])
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_not_called()
        for line in ("would  bash -c 'shellcheck", 'would  git push -q origin HEAD:refs/heads/fix/x', 'would  gh pr create',
                     'would  delete the worktree fix-x'):
            self.assertIn(line, output)
        self.assertIn('would ship', output)

    def test_a_repo_without_a_verify_block_stops_before_the_push_unless_no_checks_is_passed(self):
        (self.linked / 'AGENTS.md').write_text('# Repo\n')
        code, _, err, fake = self.ship()
        self.assertEqual(code, 1)
        self.assertIn('checks: AGENTS.md has no Verify block; add one, or pass --no-checks to ship without checks', err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_not_called()
        (self.linked / 'AGENTS.md').unlink()  # no AGENTS.md at all is the same
        self.assertEqual(self.ship()[0], 1)
        code, output, err, fake = self.ship(['--no-checks', '--title', 't', '--body-file', str(self.body)])
        self.assertEqual(code, 0, err)
        self.assertIn('checks     skipped (--no-checks)', output)
        self.assertEqual(fake.ran('bash -c'), [])
        self.assertTrue(fake.ran('git push'))

    def test_no_checks_skips_a_verify_block_that_is_there(self):
        code, output, err, fake = self.ship(['--no-checks', '--title', 't', '--body-file', str(self.body)])
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.ran('bash -c'), [])


RUN_TESTS = '''..F.E
======================================================================
ERROR: test_slow (test_a.Case.test_slow)
----------------------------------------------------------------------
Traceback (most recent call last):
OSError: Directory not empty
======================================================================
FAIL: test_order (test_b.Case.test_order)
----------------------------------------------------------------------
AssertionError: Lists differ
----------------------------------------------------------------------
Ran 5 tests in 0.1s

FAILED (failures=1, errors=1)'''
HEALTHCHECK = '''-- pending changes (install.sh --dry-run)
  ok    no pending changes
-- tests
  FAIL  unit tests (run: python3 scripts/run_tests.py)
          FAIL: test_order (test_b.Case.test_order)
-- command
  ok    on PATH

1 check(s) failed'''
SHELLCHECK = '''
In scripts/x.sh line 3:
echo $1
     ^-- SC2086 (info): Double quote to prevent globbing and word splitting.'''
INSTALL = 'Traceback (most recent call last):\nValueError: bad ai-clis.json'


class FailedCheckTest(unittest.TestCase):
    """What a failed check says: its command, the lines that name the failure, the full output's file."""

    def failure(self, command, stdout='', stderr=''):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'AGENTS.md').write_text(f'## Verify\n\n```bash\n{command}\n```\n')
            with patch.object(ship.git_run, 'sh', Mock(return_value=(1, stdout, stderr))), \
                    self.assertRaises(ship.Stop) as caught:
                ship.checks(folder, dry=False)
        said = str(caught.exception)
        log = Path(said.split('full output: ')[1].splitlines()[0])
        self.addCleanup(log.unlink, missing_ok=True)
        self.assertIn(f'checks: `{command}` failed (exit 1)', said)
        full = log.read_text()
        for text in (stdout, stderr):
            self.assertIn(text, full)
        return [line.strip() for line in said.splitlines()[1:]]

    def test_the_test_suite_names_the_failing_tests(self):
        self.assertEqual(self.failure('python3 scripts/run_tests.py', stderr=RUN_TESTS),
                         ['ERROR: test_slow (test_a.Case.test_slow)', 'FAIL: test_order (test_b.Case.test_order)',
                          'FAILED (failures=1, errors=1)'])

    def test_the_healthcheck_gives_its_fail_lines_and_their_detail(self):
        self.assertEqual(self.failure('bash scripts/healthcheck.sh', stdout=HEALTHCHECK),
                         ['FAIL  unit tests (run: python3 scripts/run_tests.py)',
                          'FAIL: test_order (test_b.Case.test_order)'])

    def test_shellcheck_gives_the_end_of_its_output(self):
        said = self.failure('shellcheck scripts/*.sh', stdout=SHELLCHECK)
        self.assertIn('In scripts/x.sh line 3:', said)
        self.assertTrue(said[-1].startswith('^-- SC2086'))

    def test_a_dry_run_install_gives_the_end_of_its_output(self):
        self.assertEqual(self.failure('bash scripts/install.sh --dry-run', stderr=INSTALL), INSTALL.splitlines())

    def test_a_long_output_is_cut_to_its_end_and_kept_whole_in_the_file(self):
        output = '\n'.join(f'line {n}' for n in range(200))
        said = self.failure('shellcheck x', stdout=output)
        self.assertEqual((said[0], said[-1], len(said)), ('line 180', 'line 199', 20))

    def test_a_check_that_says_nothing_still_names_itself(self):
        self.assertEqual(self.failure('false'), [])


class HealthcheckTestsTest(unittest.TestCase):
    """The healthcheck runs the tests quietly: when they fail it still names them."""

    def test_failing_tests_are_named_under_the_fail_line(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'python'
            fake.write_text('#!/bin/sh\ncase "$*" in\n*run_tests.py) echo "FAIL: test_order (test_b.Case.test_order)" >&2\n'
                            '  echo "AssertionError" >&2; exit 1 ;;\n*) echo x ;;\nesac\n')
            fake.chmod(0o755)
            run = subprocess.run(['bash', str(ROOT / 'scripts/healthcheck.sh')], capture_output=True, text=True,
                                 timeout=60, env={'PATH': '/usr/bin:/bin', 'HOME': folder, 'PYTHON': str(fake)})
        lines = run.stdout.splitlines()
        found = next(n for n, line in enumerate(lines) if line.startswith('  FAIL  unit tests'))
        self.assertEqual(lines[found + 1], '          FAIL: test_order (test_b.Case.test_order)')
        self.assertNotIn('AssertionError', run.stdout)


class StackedShipTest(unittest.TestCase):
    """A worktree `worktree new fix/x --on feat/a` made: its record holds the base."""

    made = ShipTest.setUp
    ship = ShipTest.ship

    def setUp(self):
        self.made()
        (self.main / '.claude/worktrees/fix-x.json').write_text(
            json.dumps({'name': 'fix-x', 'work': 'fix/x', 'onto': 'feat/a', 'base': OLD}))
        self.answers.update({'git ls-remote --heads origin refs/heads/feat/a': f'{OLD}\trefs/heads/feat/a',
                             'git rev-list origin/feat/a..HEAD': 'c1'})

    def test_the_pr_opens_against_the_recorded_base(self):
        code, output, err, fake = self.ship()
        self.assertEqual(code, 0, output + err)
        self.assertIn('preflight  fix/x -> feat/a', output)
        self.assertTrue(fake.ran('git fetch -q origin feat/a'))
        self.assertTrue(fake.ran('gh pr create --base feat/a --head fix/x'))
        self.assertEqual(fake.ran('git rev-list origin/main..HEAD'), [])

    def test_the_bases_commits_are_not_counted_as_this_works(self):
        code, _, err, fake = self.ship(**{'git rev-list origin/feat/a..HEAD': ''})  # main would count the base's
        self.assertEqual(code, 1)
        self.assertIn('nothing to ship: no commits ahead of origin/feat/a', err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push'), [])

    def test_a_base_that_landed_and_is_gone_ships_against_the_default_branch(self):
        code, output, err, fake = self.ship(**{'git ls-remote --heads origin refs/heads/feat/a': '',
                                               f'git merge-base --is-ancestor {OLD} origin/main': OK})
        self.assertEqual(code, 0, output + err)
        self.assertIn('feat/a has landed', output)
        self.assertTrue(fake.ran('gh pr create --base main --head fix/x'))

    def test_a_base_gone_without_landing_stops_before_anything(self):
        code, _, err, fake = self.ship(**{'git ls-remote --heads origin refs/heads/feat/a': '',
                                          f'git merge-base --is-ancestor {OLD} origin/main': FAIL})
        self.assertEqual(code, 1)
        self.assertIn('preflight: the base feat/a is gone from origin and has not landed', err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_not_called()


class FixShipTest(unittest.TestCase):
    """A worktree `worktree pr 7` made: detached on origin/feat/thing, which was at OLD when it was made."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ship 空間 ')
        self.addCleanup(self.temp.cleanup)
        self.main = Path(self.temp.name).resolve() / 'repo'
        self.linked = self.main / '.claude/worktrees/feat-thing'
        self.linked.mkdir(parents=True)
        (self.linked / 'AGENTS.md').write_text(VERIFY)
        self.meta = self.main / '.claude/worktrees/feat-thing.json'
        self.set_meta(base=OLD)
        self.shipped = Mock(return_value=(True, ['worktree-guard: removed feat-thing (feat/thing); its session is back in ' + str(self.main)]))
        self.remote = 'git ls-remote --heads origin refs/heads/feat/thing'
        self.answers = {
            'git rev-parse --show-toplevel': str(self.linked),
            'git branch --show-current': '',
            self.remote: f'{OLD}\trefs/heads/feat/thing',
            'git merge-base --is-ancestor': OK,
            'gh pr list': json.dumps([PR]),
            'bash -c': OK,
        }

    def set_meta(self, **fields):
        self.meta.write_text(json.dumps({'name': 'feat-thing', 'work': 'feat/thing', **fields}))

    def ship(self, argv=(), **answers):
        with patch.object(ship.guard, 'main_of', return_value=self.main), patch.object(ship.guard, 'shipped', self.shipped):
            return land(list(argv), ship.main, **{**self.answers, **answers})

    def test_it_pushes_to_the_prs_branch_updates_the_pr_and_deletes_the_worktree(self):
        self.set_meta(pr=7, base=OLD)
        code, output, err, fake = self.ship()
        self.assertEqual(code, 0, output + err)
        self.assertIn('push       feat/thing updated', output)
        self.assertIn('pr         #7 updated', output)
        self.assertEqual(fake.ran('git push'), ['git push -q origin HEAD:refs/heads/feat/thing'])
        self.assertEqual(fake.ran('gh pr create'), [], 'no new PR')
        self.assertTrue(fake.ran('git fetch -q origin feat/thing'), 'the branch is fetched to compare')
        self.assertIn('shipped https://github.com/o/r/pull/7', output)
        self.shipped.assert_called_once_with(self.main, 'feat-thing')
        calls = [c for c, _ in fake.calls]
        order = [next(i for i, c in enumerate(calls) if c.startswith(p)) for p in ('bash -c', 'git push')]
        self.assertEqual(order, sorted(order), 'checks, then the push')

    def test_a_branch_that_moved_on_origin_stops_before_the_push_and_deletes_nothing(self):
        self.set_meta(pr=7, base=OLD)
        code, _, err, fake = self.ship(**{self.remote: f'{"c" * 40}\trefs/heads/feat/thing',
                                          'git merge-base --is-ancestor': FAIL})
        self.assertEqual(code, 1)
        self.assertIn('push: origin has feat/thing at ccccccc, which this worktree does not contain', err)
        self.assertEqual(fake.ran('git push'), [])
        self.shipped.assert_not_called()

    def test_a_push_origin_refuses_stops_with_its_message_and_deletes_nothing(self):
        self.set_meta(pr=7, base=OLD)
        code, output, err, fake = self.ship(**{'git push': (1, '', 'remote: protected branch')})
        self.assertEqual(code, 1)
        self.assertIn('git push: remote: protected branch', err)
        self.assertNotIn('shipped', output)
        self.shipped.assert_not_called()

    def test_a_pr_that_is_no_longer_open_stops_before_the_checks(self):
        self.set_meta(pr=7, base=OLD)
        for listing in ('[]', json.dumps([dict(PR, state='MERGED')]), json.dumps([dict(PR, number=9)])):
            code, _, err, fake = self.ship(**{'gh pr list': listing})
            self.assertEqual(code, 1, listing)
            self.assertIn('ship-pr: PR #7 is not open', err)
            self.assertEqual(fake.ran('bash -c') + fake.ran('git push'), [])

    def test_nothing_on_top_of_the_branch_has_nothing_to_ship(self):
        self.set_meta(pr=7, base=TIP)
        code, _, err, fake = self.ship()
        self.assertEqual(code, 1)
        self.assertIn('nothing to ship: no commit on top of origin/feat/thing', err)
        self.assertEqual(fake.ran('bash -c') + fake.ran('git push'), [])

    def test_a_rerun_after_the_push_skips_it_and_still_deletes_the_worktree(self):
        self.set_meta(pr=7, base=OLD)
        code, output, err, fake = self.ship(**{self.remote: f'{TIP}\trefs/heads/feat/thing'})
        self.assertEqual(code, 0, err)
        self.assertIn('push       already pushed', output)
        self.assertEqual(fake.ran('git push'), [])
        self.shipped.assert_called_once()

    def test_a_failing_check_stops_before_the_push(self):
        self.set_meta(pr=7, base=OLD)
        code, _, err, fake = self.ship(**{'bash -c shellcheck': (2, '', 'bad')})
        self.assertEqual(code, 1)
        self.assertEqual(fake.ran('git push'), [])
        self.shipped.assert_not_called()

    def test_a_branch_gone_from_origin_is_not_recreated(self):
        self.set_meta(pr=7, base=OLD)
        code, _, err, fake = self.ship(**{self.remote: ''})
        self.assertEqual(code, 1)
        self.assertIn('push: origin no longer has feat/thing', err)
        self.assertEqual(fake.ran('git push'), [])

    def test_dry_run_changes_nothing(self):
        self.set_meta(pr=7, base=OLD)
        code, output, err, fake = self.ship(['--dry-run'])
        self.assertEqual(code, 0, err)
        self.assertEqual(fake.ran('git push') + fake.ran('gh pr create'), [])
        self.shipped.assert_not_called()
        self.assertIn('would  git push -q origin HEAD:refs/heads/feat/thing', output)

    def test_work_that_is_not_a_pr_fix_still_cannot_take_an_existing_branch(self):
        code, _, err, fake = self.ship(['--title', 't', '--body-file', __file__], **{'gh pr list': '[]'})
        self.assertEqual(code, 1)
        self.assertIn('push: origin already has feat/thing at bbbbbbb', err)
        self.assertEqual(fake.ran('git push'), [])
