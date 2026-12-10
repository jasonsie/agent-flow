"""lib/hook_entries.py: the door's entries merged into a CLI's parsed hook file, and taken out again."""
import copy
import json
from pathlib import Path
import shlex
import subprocess
import sys
import unittest

from support import ROOT

sys.path.insert(0, str(ROOT / 'lib'))
import features  # noqa: E402
import hook_entries  # noqa: E402
import agent_hooks  # noqa: E402  (on the path once hook_entries is loaded)

OTHERS = {'type': 'command', 'command': 'echo mine'}  # a handler the installer did not write
THEIRS = {'hooks': [OTHERS]}  # and a group holding only it
AGY_PRE = 'ai-dotfiles-hook-pre'
OLD_GUARD, OLD_COMMITS = 'ai-dotfiles-worktree-guard-pre', 'ai-dotfiles-small-commits-pre'  # per feature, before the door
OLD_TOOL, OLD_STOP = 'ai-dotfiles-daily-log-tool', 'ai-dotfiles-daily-log-stop'  # the retired Stop nudge
OLD_MARK = 'skills/daily-log/scripts/daily_log.py'
GUARD, COMMITS, TITLE = (f'skills/{name}/scripts/{name.replace("-", "_")}.py'
                         for name in ('worktree-guard', 'small-commits', 'herdr-title'))
CLAUDE_EVENTS = ['Elicitation', 'PermissionRequest', 'PreToolUse', 'SessionEnd', 'SessionStart', 'Stop', 'StopFailure',
                 'UserPromptSubmit', 'WorktreeCreate', 'WorktreeRemove']  # every event the features use


def old_handler(cli, mode, script=OLD_MARK, timeout=10):
    """A handler as an earlier installer wrote it: python3 and a script in the checkout."""
    command = shlex.join(['python3', f'/elsewhere/repo/{script}', 'hook', mode, '--cli', cli]) + ' || true'
    return {'type': 'command', 'command': command, 'timeout': timeout}


def door(kind, cli='claude', timeout=10):
    return {'type': 'command', 'command': f'~/.local/bin/ai-dotfiles hook {kind} --cli {cli} || true', 'timeout': timeout}


class HookEntriesTest(unittest.TestCase):
    def setUp(self):
        self.chosen = features.find()

    def place(self, cli, data=None):
        """`data` with the chosen features' entries for `cli` merged into a copy of it."""
        data = copy.deepcopy(data or {})
        hook_entries.place(data, cli, hook_entries.entries(cli, self.chosen))
        return data

    def removed(self, cli, data):
        data = copy.deepcopy(data)
        hook_entries.retire(data, cli)
        return data

    def test_one_entry_per_event_holds_the_union_of_the_features_tools(self):
        def at(kind, cli='claude', timeout=10):
            return [{'hooks': [door(kind, cli, timeout)]}]

        claude = self.place('claude')['hooks']
        self.assertEqual(claude, {
            'PreToolUse': [{'matcher': 'Edit|Write|NotebookEdit|Bash|AskUserQuestion|ExitPlanMode',
                            'hooks': [door('pre', timeout=60)]}],
            'SessionEnd': at('end', timeout=60), 'UserPromptSubmit': at('prompt'), 'Stop': at('stop'),
            'StopFailure': at('error'), 'PermissionRequest': at('permission'), 'Elicitation': at('form'),
            'SessionStart': at('start'), 'WorktreeCreate': at('create', timeout=60),
            'WorktreeRemove': at('remove', timeout=60),
        })
        self.assertEqual(self.place('codex')['hooks'], {  # worktree, error, form and start events are Claude's alone
            'PreToolUse': [{'matcher': 'Edit|Write|Bash', 'hooks': [door('pre', 'codex', 60)]}],
            'SessionEnd': at('end', 'codex', 3), 'Interrupt': at('interrupt', 'codex', 3),  # Codex allows 1 to 3 s
            'UserPromptSubmit': at('prompt', 'codex'), 'Stop': at('stop', 'codex'),
            'PermissionRequest': at('permission', 'codex'),
        })

    def test_merging_twice_changes_nothing_and_names_no_file_in_the_repo(self):
        for cli in agent_hooks.HOOK_FILE_CLIS:
            with self.subTest(cli):
                once = self.place(cli)
                self.assertEqual(self.place(cli, once), once)
                text = json.dumps(once)
                self.assertNotIn(str(ROOT), text)
                self.assertNotIn('skills/', text)

    def test_antigravity_gets_one_named_entry_with_a_matcher_group(self):
        data = self.place('agy')
        self.assertEqual(list(data), [AGY_PRE])  # no prompt or session-end event there
        (pre,) = data[AGY_PRE]['PreToolUse']
        for tool in ('write_to_file', 'run_command', 'view_file'):
            self.assertIn(tool, pre['matcher'])
        self.assertEqual(pre['hooks'], [door('pre', 'agy', 60)])

    def test_tools_a_cli_lacks_give_no_entry_never_one_for_every_tool(self):
        asks = features.Feature('asks', Path('/f'), False, Path('/f/x.py'), 1, {'pre': 1},
                                {cli: {'pre': frozenset({'ask'})} for cli in ('claude', 'codex', 'agy')})
        self.assertEqual(hook_entries.entries('claude', [asks]), (('PreToolUse', 'pre', 'AskUserQuestion|ExitPlanMode', 60),))
        for cli in ('codex', 'agy', 'pi'):  # no dialog tools there; Pi has no hook file
            self.assertEqual(hook_entries.entries(cli, [asks]), (), cli)

    def test_a_feature_that_moves_or_changes_its_budget_changes_no_entry(self):
        """Codex trusts a hook by the hash of its entry: an unchanged entry needs no new approval."""
        before = {cli: self.place(cli) for cli in agent_hooks.HOOK_FILE_CLIS}
        self.chosen = [features.Feature(f.name, Path('/moved') / f.name, f.cloud, Path('/moved/x.py'), f.order,
                                        {kind: seconds + 7 for kind, seconds in f.budget.items()}, f.wants)
                       for f in self.chosen]
        for cli, data in before.items():
            self.assertEqual(self.place(cli, data), data)

    def test_an_event_no_feature_wants_any_more_loses_its_entry(self):
        claude, codex = self.place('claude'), self.place('codex')
        self.chosen = [f for f in self.chosen if f.name != 'herdr-title']
        claude, codex = self.place('claude', claude), self.place('codex', codex)
        self.assertEqual(sorted(claude['hooks']), ['PreToolUse', 'SessionEnd', 'WorktreeCreate', 'WorktreeRemove'])
        self.assertEqual(claude['hooks']['PreToolUse'][0]['matcher'], 'Edit|Write|NotebookEdit|Bash')
        self.assertEqual(sorted(codex['hooks']), ['PreToolUse', 'SessionEnd'])

    def test_keeps_other_hooks_and_settings(self):
        bash = {'matcher': 'Bash', 'hooks': [OTHERS]}
        seed = {'model': 'opus', 'hooks': {'SessionEnd': [THEIRS], 'PreToolUse': [bash], 'Stop': [THEIRS]}}
        data = self.place('claude', seed)
        self.assertEqual(data['model'], 'opus')
        for event in ('Stop', 'SessionEnd', 'PreToolUse'):  # theirs first, ours appended
            self.assertEqual(data['hooks'][event][0], seed['hooks'][event][0], event)
            self.assertEqual(len(data['hooks'][event]), 2, event)
        self.assertEqual(self.place('agy', {'lint': {'Stop': [OTHERS]}})['lint'], {'Stop': [OTHERS]})
        self.assertEqual(self.removed('claude', data), seed)

    def test_a_foreign_handler_in_our_group_survives_and_stays_put(self):
        data = self.place('claude')
        data['hooks']['SessionEnd'][0]['hooks'].append(OTHERS)  # added by hand beside ours
        data['hooks']['PreToolUse'].insert(0, THEIRS)
        data['hooks']['SessionEnd'][0]['hooks'][0]['timeout'] = 5  # and ours changed by hand
        events = self.place('claude', data)['hooks']
        self.assertEqual(events['SessionEnd'], [{'hooks': [door('end', timeout=60)]}, THEIRS])  # ours where it stood
        self.assertEqual(events['PreToolUse'][0], THEIRS)
        self.assertEqual(events['PreToolUse'][1]['hooks'], [door('pre', timeout=60)])

    def test_a_repeated_group_of_ours_collapses_to_one(self):
        data = self.place('codex')
        ours = data['hooks']['SessionEnd'][0]
        data['hooks']['SessionEnd'] = [copy.deepcopy(ours), THEIRS, ours]
        end = self.place('codex', data)['hooks']['SessionEnd']
        self.assertEqual([hook_entries.holds_ours(group) for group in end], [True, False])
        self.assertEqual(end[1], THEIRS)

    def test_refuses_a_named_entry_it_did_not_create(self):
        ours = hook_entries.handler('agy', 'pre', 60)
        refused = {
            'bare handler in our entry': {AGY_PRE: {'PreToolUse': [OTHERS]}},
            'matcher group with theirs': {AGY_PRE: {'PreToolUse': [{'matcher': 'x', 'hooks': [OTHERS]}]}},
            'ours and theirs together': {AGY_PRE: {'PreToolUse': [ours, OTHERS]}},
            'theirs inside a group of ours': {AGY_PRE: {'PreToolUse': [{'hooks': [ours, OTHERS]}]}},
            'an empty entry': {AGY_PRE: {}},
            'a list where an entry belongs': {AGY_PRE: [ours]},
        }
        for what, seed in refused.items():
            with self.subTest(what), self.assertRaisesRegex(ValueError, 'refusing'):
                self.place('agy', seed)

    def test_recognises_its_own_named_entry_in_either_shape(self):
        ours = hook_entries.handler('agy', 'pre', 60)
        for entry in ({'PreToolUse': [ours]}, {'PreToolUse': [{'matcher': 'x', 'hooks': [ours]}]},
                      {'enabled': False, 'PreToolUse': [{'hooks': [ours]}]}):
            hook_entries.check_named_entry({AGY_PRE: entry}, AGY_PRE)
        hook_entries.check_named_entry({}, AGY_PRE)  # nothing there yet

    def test_antigravity_keeps_the_enabled_switch_on_its_entry(self):
        data = self.place('agy')
        data[AGY_PRE] = {'enabled': False, **data[AGY_PRE]}
        self.assertEqual(self.place('agy', data), data)
        self.assertEqual(self.removed('agy', data), {})

    def test_refuses_hooks_that_are_not_an_object_of_lists(self):
        for data in ({'hooks': []}, {'hooks': {'PreToolUse': {}}}):
            with self.subTest(data), self.assertRaises(ValueError):
                self.place('claude', data)

    def test_the_command_exits_zero_without_a_door_and_is_recognised(self):
        for kind in ('pre', 'end'):
            command = hook_entries.handler('claude', kind, 60)['command']
            run = subprocess.run(['sh', '-c', command], input='{}', capture_output=True, text=True,
                                 env={'HOME': '/nonexistent', 'PATH': '/usr/bin:/bin'})
            self.assertEqual(run.returncode, 0)
            self.assertTrue(hook_entries.is_ours({'command': command}))

    def test_removing_every_entry_leaves_no_empty_event_or_hooks_key(self):
        for cli in agent_hooks.HOOK_FILE_CLIS:
            with self.subTest(cli):
                self.assertEqual(self.removed(cli, self.place(cli)), {})

    def test_the_retired_daily_log_nudge_goes_and_foreign_handlers_stay(self):
        claude = {'model': 'opus', 'hooks': {
            'PostToolUse': [{'matcher': 'Edit|Write|NotebookEdit', 'hooks': [old_handler('claude', 'tool')]}],
            'Stop': [{'hooks': [old_handler('claude', 'stop')]}, THEIRS]}}
        placed = self.place('claude', claude)
        self.assertEqual(sorted(placed['hooks']), CLAUDE_EVENTS)
        self.assertEqual(placed['hooks']['Stop'], [{'hooks': [door('stop')]}, THEIRS])  # the door where the nudge stood
        codex = self.place('codex', {'hooks': {
            'PostToolUse': [{'matcher': 'Edit|Write', 'hooks': [old_handler('codex', 'tool'), OTHERS]}]}})
        self.assertEqual(codex['hooks']['PostToolUse'], [{'matcher': 'Edit|Write', 'hooks': [OTHERS]}])
        agy = self.place('agy', {
            OLD_TOOL: {'PostToolUse': [{'matcher': 'write_to_file', 'hooks': [old_handler('agy', 'tool')]}]},
            OLD_STOP: {'Stop': [OTHERS]}})  # a hand-made entry under a retired name stays
        self.assertEqual(sorted(agy), [OLD_STOP, AGY_PRE])

    def test_the_door_takes_the_place_of_each_features_own_entries(self):
        def old(cli, kind, script):
            return old_handler(cli, kind, script=script)
        claude = self.place('claude', {'hooks': {
            'PreToolUse': [{'matcher': 'Edit|Write|NotebookEdit|Bash', 'hooks': [old('claude', 'pre', GUARD)]},
                           {'matcher': 'Bash', 'hooks': [old('claude', 'pre', COMMITS)]}, THEIRS,
                           {'matcher': 'AskUserQuestion|ExitPlanMode', 'hooks': [old('claude', 'pre', TITLE)]}],
            'SessionEnd': [THEIRS, {'hooks': [old('claude', 'end', GUARD)]}]}})['hooks']
        self.assertEqual(claude['PreToolUse'], [{'matcher': 'Edit|Write|NotebookEdit|Bash|AskUserQuestion|ExitPlanMode',
                                                 'hooks': [door('pre', timeout=60)]}, THEIRS])  # where the first stood
        self.assertEqual(claude['SessionEnd'], [THEIRS, {'hooks': [door('end', timeout=60)]}])
        agy = self.place('agy', {
            OLD_COMMITS: {'PreToolUse': [{'matcher': 'run_command', 'hooks': [old('agy', 'pre', COMMITS)]}]},
            OLD_GUARD: {'PreToolUse': [{'matcher': 'x', 'hooks': [old('agy', 'pre', GUARD)]}]},
            'lint': {'Stop': [OTHERS]}})
        self.assertEqual(sorted(agy), [AGY_PRE, 'lint'])


if __name__ == '__main__':
    unittest.main()
