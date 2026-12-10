"""approve: the six git step skills in order, as one resumable run; git and gh faked as in test_git_skills.

Run: python3 -m unittest discover -s scripts/tests -p 'test_approve.py' -v
"""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

from support import ROOT
from test_git_skills import FAIL, OK, OLD, PR, TIP, finishing, land, prune_branch  # also loads the step skills

SCRIPT = ROOT / 'features/git/approve/scripts/approve.py'
SPEC = importlib.util.spec_from_file_location('approve', SCRIPT)
assert SPEC is not None and SPEC.loader is not None
ap = importlib.util.module_from_spec(SPEC)
sys.modules['approve'] = ap
SPEC.loader.exec_module(ap)


def run(argv=(), **answers):
    return land(argv, ap.main, **answers)


class RunTest(unittest.TestCase):
    def test_lands_the_branch_in_order(self):
        code, output, _, fake = run()
        self.assertEqual(code, 0, output)
        steps = [line.split()[0] for line in output.splitlines()[:-1]]
        self.assertEqual(steps, ['preflight', 'reviewer', 'push', 'pr', 'review', 'tag', 'merge', 'prune'])
        self.assertIn('landed https://github.com/o/r/pull/7', output)
        order = [c for c, _ in fake.calls if c.startswith(('git push', 'gh pr review', 'git tag', 'gh pr merge', 'git branch -q -D'))]
        self.assertEqual([o.split()[1] for o in order], ['push', 'pr', 'tag', 'push', 'pr', 'branch', 'push'])
        review = next(token for c, token in fake.calls if c.startswith('gh pr review'))
        self.assertEqual(review, 'tok-second', 'the approval runs as the reviewer')
        self.assertIn('git tag -a archive/x ' + TIP, fake.ran('git tag')[0])
        self.assertIn('(Nov 2 to Nov 3, 2026; feat(x): the thing), kept before the branch was merged and deleted.'
                      '\n\nPR: https://github.com/o/r/pull/7', fake.ran('git tag')[0])
        self.assertTrue(fake.ran('gh pr merge 7 --merge'))
        self.assertTrue(fake.ran('git push -q origin --delete feat/x'))

    def test_a_stop_names_the_step_whose_command_failed(self):
        """git push runs in push, tag and prune; gh pr in review and merge: the command alone names none."""
        for step, answer in (('push', {'git push -q -u': FAIL}), ('tag', {'git push -q origin refs/tags': FAIL}),
                             ('prune', {'git push -q origin --delete': FAIL})):
            with self.subTest(step):
                code, _, err, _ = run(**answer)
                self.assertEqual(code, 1)
                self.assertIn(f'approve stopped at {step}: git push: no', err)
        code, _, err, _ = run(**{'gh pr merge': (1, '', 'not mergeable')})
        self.assertIn('approve stopped at merge: gh pr: not mergeable', err)
        code, _, err, _ = run(**{'gh pr list': '[]'})
        self.assertIn('approve stopped at pr: no ', err)   # a step's own stop is not named twice
        self.assertNotIn('pr: pr:', err)

    def test_dry_run_changes_nothing(self):
        code, output, _, fake = run(['--dry-run'])
        self.assertEqual(code, 0, output)
        self.assertEqual([c for c, _ in fake.calls if c.startswith(('git push', 'gh pr review', 'git tag', 'gh pr merge',
                                                                     'git branch -q', 'git checkout'))], [])
        self.assertIn('would  gh pr merge 7 --merge', output)
        self.assertIn('would land', output)

    def test_skips_what_is_done_already(self):
        merged = dict(PR, state='MERGED')
        code, output, _, fake = run(**{
            'git ls-remote --heads origin refs/heads/feat/x': TIP + '\trefs/heads/feat/x',
            'gh pr list': json.dumps([merged]),
            'git rev-list -n 1 archive/x': TIP,
            'git ls-remote --exit-code --tags origin archive/x': OK,
            'git branch --show-current': 'main',
            'git rev-parse --verify -q refs/heads/feat/x': FAIL,
            'git ls-remote --exit-code --heads origin feat/x': FAIL,
        })
        self.assertEqual(code, 1, output)  # on main: preflight refuses
        code, output, _, fake = run(**{
            'git ls-remote --heads origin refs/heads/feat/x': TIP + '\trefs/heads/feat/x',
            'gh pr list': json.dumps([merged]),
            'git rev-list -n 1 archive/x': TIP,
            'git ls-remote --exit-code --tags origin archive/x': OK,
        })
        self.assertEqual(code, 0, output)
        for line in ('push       already pushed', 'pr         #7 exists (merged)', 'review     merged already',
                     'tag        archive/x pushed already', 'merge      merged already'):
            self.assertIn(line, output)
        self.assertEqual(fake.ran('gh pr review') + fake.ran('gh pr merge') + fake.ran('git tag') + fake.ran('git push -q -u'), [])

    def test_opens_the_pr_from_title_and_body(self):
        with tempfile.NamedTemporaryFile('w', suffix='.md') as body:
            body.write('## Summary\n')
            body.flush()
            answers = {'gh pr list': (0, '[]', ''), 'gh pr create': 'https://github.com/o/r/pull/8',
                       'gh pr view 8': 'CLEAN', 'gh pr view 8 --json reviews': ''}
            code, output, err, fake = run(['--title', 'feat(x): the thing', '--body-file', body.name], **answers)
            self.assertEqual(code, 0, output + err)
            self.assertIn('pr         #8 opened', output)
            self.assertTrue(fake.ran('gh pr create --base main --head feat/x --title feat(x): the thing --body-file ' + body.name))
            self.assertTrue(fake.ran('gh pr merge 8'))
        code, _, err, _ = run(**{'gh pr list': (0, '[]', '')})
        self.assertEqual(code, 1)
        self.assertIn('pr: no open PR for this branch; pass --title and --body-file', err)


class StopTest(unittest.TestCase):
    def test_refuses_main_dirty_tree_and_nothing_ahead(self):
        for answers, text in (({'git branch --show-current': 'main'}, 'on main'),
                              ({'git status --porcelain': ' M a.py'}, 'not committed'),
                              ({'git rev-list origin/main..HEAD': '', 'gh pr list': '[]'}, 'nothing to land')):
            code, _, err, fake = run(**answers)
            self.assertEqual(code, 1)
            self.assertIn(text, err)
            self.assertEqual(fake.ran('git push'), [])

    def test_an_unmergeable_pr_stops_with_its_state(self):
        code, _, err, fake = run(**{'gh pr view 7 --json mergeStateStatus': 'DIRTY'})
        self.assertEqual(code, 1)
        self.assertIn('merge: PR #7 is dirty', err)
        self.assertEqual(fake.ran('gh pr merge'), [])
        self.assertTrue(fake.ran('git push -q origin refs/tags/archive/x'), 'the tag is kept: evidence of the attempt')


MAIN = '/main checkout'   # the first worktree listed; a space on purpose
ON_MAIN = {'git worktree list --porcelain': f'worktree {MAIN}\nHEAD {OLD}\nbranch refs/heads/main\n\n'
                                            f'worktree /elsewhere\nHEAD {TIP}\nbranch refs/heads/feat/x'}
BEHIND = {**ON_MAIN,   # the main checkout lags origin/main by one commit that adds b.txt, and is clean
          f'git -C {MAIN} rev-parse HEAD': OLD,
          f'git -C {MAIN} rev-parse origin/main': TIP,
          f'git -C {MAIN} merge-base --is-ancestor {OLD} {TIP}': OK,
          f'git -C {MAIN} diff --name-only -z --no-renames {OLD} {TIP}': 'b.txt',
          f'git -C {MAIN} diff --name-only -z --no-renames': '',
          f'git -C {MAIN} diff --name-only -z --no-renames --cached': '',
          f'git -C {MAIN} ls-files -z --others --exclude-standard': '',
          f'git -C {MAIN} merge --ff-only origin/main': OK}
NOT_LOCAL = ('git branch --show-current', 'git rev-list origin/main..HEAD', 'git status', 'git checkout', 'git pull',
             'git rev-parse HEAD', 'git branch -q -D', 'git push -q -u')


class ByNumberTest(unittest.TestCase):
    """`approve 7`: no local branch, no worktree, no preflight."""

    def test_lands_pr_7_from_anywhere(self):
        code, output, err, fake = run(['7'], **BEHIND)
        self.assertEqual(code, 0, output + err)
        steps = [line.split()[0] for line in output.splitlines()[:-1]]
        self.assertEqual(steps, ['pr', 'reviewer', 'review', 'tag', 'merge', 'branch', 'main'])
        self.assertIn('landed https://github.com/o/r/pull/7', output)
        for prefix in NOT_LOCAL:
            self.assertEqual(fake.ran(prefix), [], prefix)
        review = next(token for c, token in fake.calls if c.startswith('gh pr review'))
        self.assertEqual(review, 'tok-second', 'the approval runs as the reviewer')
        self.assertIn(f'git tag -a archive/x {TIP}', fake.ran('git tag')[0])
        self.assertIn('Archive of branch feat/x (Nov 2 to Nov 3, 2026; feat(x): the thing), kept before the branch was '
                      'merged and deleted.\n\nPR: https://github.com/o/r/pull/7', fake.ran('git tag')[0])
        self.assertTrue(fake.ran('git fetch -q origin main refs/pull/7/head'), 'the PR head comes from GitHub, not a branch')
        order = [c.split()[0:3] for c, _ in fake.calls
                 if c.startswith(('gh pr review', 'git push -q origin refs/tags', 'gh pr merge', 'git push -q origin --delete',
                                  f'git -C {MAIN} merge --ff-only'))]
        self.assertEqual([' '.join(o) for o in order], ['gh pr review', 'git push -q', 'gh pr merge', 'git push -q', 'git -C /main'])
        self.assertTrue(fake.ran('git push -q origin --delete feat/x'))
        self.assertTrue(fake.ran(f'git -C {MAIN} merge --ff-only origin/main'))
        self.assertIn('main       fast-forwarded', output)

    def test_a_branch_the_host_deletes_after_the_merge_is_gone_already(self):
        """GitHub's auto-delete can remove the branch between the check and the push."""
        code, output, err, fake = run(['7'], **BEHIND, **{
            'git ls-remote --exit-code --heads origin feat/x': [TIP + '\trefs/heads/feat/x', FAIL],
            'git push -q origin --delete': (1, '', "error: unable to delete 'feat/x': remote ref does not exist")})
        self.assertEqual(code, 0, output + err)
        self.assertIn('branch     gone already', output)
        self.assertIn('landed https://github.com/o/r/pull/7', output)

    def test_a_delete_origin_refuses_while_the_branch_is_there_still_stops(self):
        code, _, err, _ = run(['7'], **BEHIND, **{'git push -q origin --delete': (1, '', 'protected branch')})
        self.assertEqual(code, 1)
        self.assertIn('approve stopped at branch: git push: protected branch', err)

    def test_dry_run_changes_nothing(self):
        code, output, _, fake = run(['7', '--dry-run'], **BEHIND)
        self.assertEqual(code, 0, output)
        self.assertEqual([c for c, _ in fake.calls if c.startswith(('git push', 'gh pr review', 'git tag', 'gh pr merge', 'git -C'))
                          and ' merge-base ' not in c and ' rev-parse ' not in c and ' diff ' not in c and ' ls-files ' not in c], [])
        self.assertIn('would  gh pr merge 7 --merge', output)
        self.assertIn('would land', output)
        self.assertEqual(fake.ran('git fetch'), [], 'a dry run writes no refs, and a fetch does')
        self.assertIn('would  git fetch', output)

    def test_a_dry_run_whose_pr_head_is_not_fetched_says_so_instead_of_skipping_the_tag(self):
        code, output, _, fake = run(['7', '--dry-run'], **{**BEHIND, 'git rev-parse --verify -q ' + TIP + '^{commit}': FAIL})
        self.assertEqual(code, 0, output)
        self.assertIn('would tag archive/x at aaaaaaa', output)
        self.assertEqual(fake.ran('git tag') + fake.ran('git fetch'), [])

    def test_every_step_is_skipped_when_done(self):
        code, output, err, fake = run(['7'], **{
            'gh pr view 7 --json number': json.dumps(dict(PR, state='MERGED', headRefName='feat/x', baseRefName='main',
                                                          headRefOid=TIP, author={'login': 'owner'})),
            'git rev-list -n 1 archive/x': TIP,
            'git ls-remote --exit-code --tags origin archive/x': OK,
            'git ls-remote --exit-code --heads origin feat/x': FAIL,
            **ON_MAIN, f'git -C {MAIN} rev-parse HEAD': TIP, f'git -C {MAIN} rev-parse origin/main': TIP})
        self.assertEqual(code, 0, output + err)
        for line in ('review     merged already', 'tag        archive/x pushed already', 'merge      merged already',
                     'branch     gone already', 'main       up to date already'):
            self.assertIn(line, output)
        self.assertEqual(fake.ran('gh pr review') + fake.ran('gh pr merge') + fake.ran('git tag') + fake.ran('git push')
                         + fake.ran(f'git -C {MAIN} merge --ff-only'), [])

    def test_the_reviewer_must_not_be_the_prs_author(self):
        code, _, err, fake = run(['7'], **{'gh pr view 7 --json number': json.dumps(dict(PR, headRefName='feat/x', baseRefName='main',
                                                                                          headRefOid=TIP, author={'login': 'second'}))})
        self.assertEqual(code, 1)
        self.assertIn('self-approval', err)
        self.assertEqual(fake.ran('gh pr review'), [])

    def test_no_cached_reviewer_exits_3(self):
        code, _, err, fake = run(['7'], **{'git config --local approve.reviewer': (1, '', '')})
        self.assertEqual(code, 3)
        self.assertEqual(fake.ran('gh pr review'), [])

    def test_a_closed_pr_is_not_landed(self):
        code, _, err, fake = run(['7'], **{'gh pr view 7 --json number': json.dumps(dict(PR, state='CLOSED', headRefName='feat/x',
                                                                                          baseRefName='main', headRefOid=TIP,
                                                                                          author={'login': 'owner'}))})
        self.assertEqual(code, 1)
        self.assertIn('PR #7 is closed', err)
        self.assertEqual(fake.ran('gh pr review') + fake.ran('git tag') + fake.ran('gh pr merge'), [])

    def test_the_one_run_flags_do_not_mix_with_a_number(self):
        code, _, err, _ = run(['7', '--title', 'x'])
        self.assertEqual(code, 1)
        self.assertIn('--title and --body-file', err)


ON_A = {'gh pr view 7 --json number': json.dumps(dict(PR, headRefName='feat/x', baseRefName='feat/a', headRefOid=TIP,
                                                     author={'login': 'owner'}))}
BASE_PR = {'number': 5, 'url': 'https://github.com/o/r/pull/5', 'state': 'OPEN', 'title': 'feat(a): below'}
UNTOUCHED = ('gh pr review', 'git tag', 'gh pr merge', 'git push')


class StackedTest(unittest.TestCase):
    """A PR whose base is another work's branch (`worktree new --on`)."""

    def test_it_is_refused_while_the_base_pr_is_open(self):
        code, _, err, fake = run(['7'], **BEHIND, **ON_A, **{'gh pr list --head feat/a': json.dumps([BASE_PR])})
        self.assertEqual(code, 1)
        self.assertIn('approve stopped at base: PR #7 is stacked on feat/a, whose PR #5 is still open', err)
        self.assertIn('approve 5', err)
        for prefix in UNTOUCHED:
            self.assertEqual(fake.ran(prefix), [], prefix)

    def test_the_one_run_form_is_refused_the_same_way(self):
        code, _, err, fake = run(**{'gh pr list': json.dumps([dict(PR, baseRefName='feat/a')]),
                                    'gh pr list --head feat/a': json.dumps([BASE_PR])})
        self.assertEqual(code, 1)
        self.assertIn('approve stopped at base: PR #7 is stacked on feat/a', err)
        for prefix in ('gh pr review', 'git tag', 'gh pr merge'):
            self.assertEqual(fake.ran(prefix), [], prefix)

    def test_a_pr_still_pointing_at_a_landed_base_is_not_merged_into_it(self):
        landed = dict(BASE_PR, state='MERGED')
        code, _, err, fake = run(['7'], **BEHIND, **ON_A, **{'gh pr list --head feat/a': json.dumps([landed])})
        self.assertEqual(code, 1)
        self.assertIn('feat/a has landed but PR #7 still points at it', err)
        self.assertIn('gh pr edit 7 --base main', err)
        for prefix in UNTOUCHED:
            self.assertEqual(fake.ran(prefix), [], prefix)

    def test_a_base_whose_pr_was_closed_is_not_merged_into(self):
        closed = dict(BASE_PR, state='CLOSED')
        code, _, err, fake = run(['7'], **BEHIND, **ON_A, **{'gh pr list --head feat/a': json.dumps([closed])})
        self.assertEqual(code, 1)
        self.assertIn("approve stopped at base: PR #7 is based on feat/a, whose PR #5 was closed, not merged", err)
        self.assertIn('gh pr edit 7 --base main', err)
        for prefix in UNTOUCHED:
            self.assertEqual(fake.ran(prefix), [], prefix)

    def test_a_base_with_no_pr_is_not_merged_into_whatever_its_name(self):
        for base in ('feat/a', 'release/v2', 'develop'):
            on = dict(PR, headRefName='feat/x', baseRefName=base, headRefOid=TIP, author={'login': 'owner'})
            code, _, err, fake = run(['7'], **BEHIND, **{'gh pr view 7 --json number': json.dumps(on),
                                                        f'gh pr list --head {base}': '[]'})
            self.assertEqual(code, 1, base)
            self.assertIn(f'approve stopped at base: PR #7 is based on {base}, which is not main and has no PR', err)
            self.assertIn('gh pr edit 7 --base main', err)
            for prefix in UNTOUCHED:
                self.assertEqual(fake.ran(prefix), [], prefix)

    def test_landing_a_base_points_the_prs_above_it_at_main_before_its_branch_goes(self):
        for argv, answers in ((['7'], BEHIND), ([], {})):
            code, output, err, fake = run(argv, **answers, **{
                'gh pr list --base feat/x': json.dumps([{'number': 9}]), 'gh api -X PATCH': OK})
            self.assertEqual(code, 0, output + err)
            self.assertIn('retarget   #9 -> main', output)
            calls = [c for c, _ in fake.calls]
            order = [next(i for i, c in enumerate(calls) if c.startswith(p))
                     for p in ('gh pr merge', 'gh api -X PATCH repos/o/r/pulls/9 -f base=main', 'git push -q origin --delete')]
            self.assertEqual(order, sorted(order), argv)

    def test_the_one_run_form_moves_the_prs_above_to_the_merged_prs_own_base(self):
        """A rerun after PR #7 merged into feat/a: preflight's base is main, the PR's is not."""
        merged = dict(PR, state='MERGED', baseRefName='feat/a')
        code, output, err, fake = run(**{'gh pr list': json.dumps([merged]),
                                         'gh pr list --base feat/x': json.dumps([{'number': 9}]), 'gh api -X PATCH': OK})
        self.assertEqual(code, 0, output + err)
        self.assertIn('retarget   #9 -> feat/a', output)
        self.assertTrue(fake.ran('gh api -X PATCH repos/o/r/pulls/9 -f base=feat/a'))


class FastForwardTest(unittest.TestCase):
    """The main checkout moves only when git can do it without touching uncommitted files."""

    def land(self, **answers):
        code, output, err, fake = run(['7'], **{**BEHIND, **answers})
        self.assertEqual(code, 0, output + err)
        return output, fake

    def merged(self, fake):
        return fake.ran(f'git -C {MAIN} merge --ff-only')

    def test_dirty_files_unrelated_to_the_incoming_change_stay_and_the_checkout_moves(self):
        output, fake = self.land(**{f'git -C {MAIN} diff --name-only -z --no-renames': 'a.txt',
                                    f'git -C {MAIN} ls-files -z --others --exclude-standard': 'notes.md'})
        self.assertEqual(len(self.merged(fake)), 1)
        self.assertIn('main       fast-forwarded', output)

    def test_an_uncommitted_file_the_merge_would_change_stops_the_move(self):
        for name, answer in (('diff --name-only -z --no-renames', 'x\0b.txt'), ('diff --name-only -z --no-renames --cached', 'b.txt'),
                             ('ls-files -z --others --exclude-standard', 'b.txt')):
            output, fake = self.land(**{f'git -C {MAIN} {name}': answer})
            self.assertEqual(self.merged(fake), [], name)
            self.assertIn('main       skipped: uncommitted changes in b.txt', output)
        for word in ('stash', 'reset', 'checkout', 'clean'):
            self.assertEqual(fake.ran(f'git -C {MAIN} {word}') + fake.ran(f'git {word}'), [], word)

    def test_a_main_checkout_on_another_branch_is_left_alone(self):
        output, fake = self.land(**{'git worktree list --porcelain': f'worktree {MAIN}\nHEAD {OLD}\nbranch refs/heads/feat/y'})
        self.assertEqual(self.merged(fake), [])
        self.assertIn('main       skipped: the main checkout is on feat/y, not main', output)
        output, fake = self.land(**{'git worktree list --porcelain': f'worktree {MAIN}\nHEAD {OLD}\ndetached'})
        self.assertIn('main       skipped: the main checkout is on a detached HEAD, not main', output)

    def test_a_local_main_that_is_not_behind_is_left_alone(self):
        output, fake = self.land(**{f'git -C {MAIN} merge-base --is-ancestor {OLD} {TIP}': FAIL})
        self.assertEqual(self.merged(fake), [])
        self.assertIn('main       skipped: main has commits origin/main lacks', output)

    def test_when_git_itself_refuses_the_move_is_skipped_with_its_reason(self):
        output, fake = self.land(**{f'git -C {MAIN} merge --ff-only origin/main': (1, '', 'error: Your local changes would be overwritten')})
        self.assertIn('main       skipped: git refused: error: Your local changes would be overwritten', output)


WT = f'{MAIN}/.claude/worktrees/feat-x'
LANDED = {f'git merge-base --is-ancestor HEAD {TIP}': OK}  # the worktree holds nothing the PR's head lacks
IN_WT = {**BEHIND, **LANDED, 'git rev-parse --show-toplevel': WT,   # the run is in WT, on feat/x; main lags
         'git worktree list --porcelain': f'worktree {MAIN}\nHEAD {OLD}\nbranch refs/heads/main\n\n'
                                          f'worktree {WT}\nHEAD {TIP}\nbranch refs/heads/feat/x'}


def steps_of(output):
    return [line.split()[0] for line in output.splitlines()]


class InWorktreeTest(unittest.TestCase):
    """Run in the linked worktree holding the work, the landing ends with it deleted, last: only the
    archive tag is left. worktree-guard's side is tested for real in test_worktree_guard.py."""

    def test_the_one_run_form_deletes_it_after_everything_else(self):
        code, output, err, fake, deletions = finishing([], ap.main, **IN_WT)
        self.assertEqual(code, 0, output + err)
        self.assertEqual(steps_of(output), ['preflight', 'reviewer', 'push', 'pr', 'review', 'tag', 'merge', 'prune', 'main',
                                            'worktree', 'landed', 'Back'])
        self.assertEqual(len(fake.ran('git tag -a')), 1, "approve's archive tag is the only one")
        self.assertTrue(fake.ran(f'git -C {MAIN} merge --ff-only origin/main'), 'the main checkout gets the merge')
        self.assertEqual(deletions, [(Path(WT), False, len(fake.calls))])
        self.assertEqual(output.splitlines()[-1], prune_branch.BACK.format(MAIN))

    def test_by_number_in_the_worktree_its_branch_is_checked_out_in(self):
        code, output, err, fake, deletions = finishing(['7'], ap.main, **IN_WT)
        self.assertEqual(code, 0, output + err)
        self.assertEqual(steps_of(output), ['pr', 'reviewer', 'review', 'tag', 'merge', 'branch', 'prune', 'main', 'worktree',
                                            'landed', 'Back'])
        self.assertTrue(fake.ran('git checkout -q --detach origin/main'))
        self.assertTrue(fake.ran('git branch -q -D feat/x'), 'its local branch goes too')
        self.assertEqual(deletions, [(Path(WT), False, len(fake.calls))])

    def test_by_number_a_worktree_holding_work_the_pr_lacks_keeps_its_branch_and_folder(self):
        for held, answer in (('commits', {f'git merge-base --is-ancestor HEAD {TIP}': FAIL}),
                             ('uncommitted files', {'git status --porcelain': ' M a.txt'})):
            code, output, err, fake, deletions = finishing(['7'], ap.main, **{**IN_WT, **answer})
            self.assertEqual(code, 0, output + err)
            self.assertEqual(steps_of(output), ['pr', 'reviewer', 'review', 'tag', 'merge', 'branch', 'main', 'worktree',
                                                'landed'], held)
            self.assertIn(f'worktree   skipped: feat-x holds {held} that PR #7 does not have; its branch and folder stay',
                          output)
            self.assertEqual(fake.ran('git checkout') + fake.ran('git branch -q -D') + deletions, [], held)

    def by_number(self, folder, state, record=None):
        """`approve 7` run in .claude/worktrees/<folder> (git's `state` line for it: its branch, or
        detached), with worktree-guard's `record` of it; the main checkout is on another branch."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        main = Path(temp.name).resolve()
        wt = main / '.claude/worktrees' / folder
        if record is not None:
            wt.parent.mkdir(parents=True)
            (wt.parent / f'{folder}.json').write_text(json.dumps(record))
        listing = f'worktree {main}\nHEAD {OLD}\nbranch refs/heads/other\n\nworktree {wt}\nHEAD {TIP}\n{state}'
        return wt, finishing(['7'], ap.main, **{'git rev-parse --show-toplevel': str(wt), 'git worktree list --porcelain': listing,
                                                'git branch --show-current': '', 'git rev-parse --verify -q refs/heads/feat/x': FAIL,
                                                **LANDED})

    def test_by_number_a_detached_worktree_the_guard_recorded_for_the_pr(self):
        for folder, record in (('feat-x', {'work': 'feat/x'}), ('review-fix', {'work': 'review/fix', 'pr': 7})):
            wt, (code, output, err, fake, deletions) = self.by_number(folder, 'detached', record)
            self.assertEqual(code, 0, output + err)
            self.assertEqual(steps_of(output)[-5:], ['prune', 'main', 'worktree', 'landed', 'Back'], folder)
            self.assertIn('main       skipped: the main checkout is on other, not main', output)
            self.assertEqual(deletions, [(wt, False, len(fake.calls))], folder)

    def test_by_number_a_worktree_holding_other_work_is_left_alone(self):
        for folder, state, record in (('feat-y', 'detached', {'work': 'feat/y', 'pr': 8}), ('feat-y', 'branch refs/heads/feat/y', None),
                                      ('scratch', 'detached', None)):
            _, (code, output, err, fake, deletions) = self.by_number(folder, state, record)
            self.assertEqual(code, 0, output + err)
            self.assertEqual(steps_of(output), ['pr', 'reviewer', 'review', 'tag', 'merge', 'branch', 'main', 'landed'], folder)
            self.assertEqual(deletions, [], folder)
            for prefix in NOT_LOCAL:
                self.assertEqual(fake.ran(prefix), [], prefix)


if __name__ == '__main__':
    unittest.main()
