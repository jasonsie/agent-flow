"""scripts/write_hooks.py: each CLI's hook file, written from what the features want."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from support import ROOT

sys.path.insert(0, str(ROOT / 'scripts'))
import write_hooks  # noqa: E402
import features  # noqa: E402  (on the path once write_hooks is loaded)

DOORS = {'claude': '"${CLAUDE_PLUGIN_ROOT}/bin/agent-flow"', 'codex': '~/.local/bin/agent-flow',
         'agy': 'bash ./bin/agent-flow'}


def door(kind, cli='claude', timeout=10):
    return {'type': 'command', 'command': f'{DOORS[cli]} hook {kind} --cli {cli} || true', 'timeout': timeout}


class HooksTest(unittest.TestCase):
    def setUp(self):
        self.features = features.find()

    def test_one_entry_per_event_holds_the_union_of_the_features_tools(self):
        def at(kind, cli='claude', timeout=10):
            return [{'hooks': [door(kind, cli, timeout)]}]

        self.assertEqual(write_hooks.hooks('claude', self.features), {'hooks': {
            'PreToolUse': [{'matcher': 'Edit|Write|NotebookEdit|Bash|AskUserQuestion|ExitPlanMode',
                            'hooks': [door('pre', timeout=60)]}],
            'SessionEnd': at('end', timeout=60), 'UserPromptSubmit': at('prompt'), 'Stop': at('stop'),
            'StopFailure': at('error'), 'PermissionRequest': at('permission'), 'Elicitation': at('form'),
            'SessionStart': at('start'), 'WorktreeCreate': at('create', timeout=60),
            'WorktreeRemove': at('remove', timeout=60),
        }})
        self.assertEqual(write_hooks.hooks('codex', self.features), {'hooks': {
            'PreToolUse': [{'matcher': 'Edit|Write|Bash', 'hooks': [door('pre', 'codex', 60)]}],
            'SessionEnd': at('end', 'codex', 3), 'Interrupt': at('interrupt', 'codex', 3),  # Codex allows 1 to 3 s
            'UserPromptSubmit': at('prompt', 'codex'), 'Stop': at('stop', 'codex'),
            'PermissionRequest': at('permission', 'codex'),
        }})

    def test_antigravity_gets_one_named_entry_with_a_matcher_group(self):
        data = write_hooks.hooks('agy', self.features)
        self.assertEqual({name: list(events) for name, events in data.items()}, {'agent-flow': ['PreToolUse']})
        (pre,) = data['agent-flow']['PreToolUse']
        for tool in ('write_file', 'edit_file', 'run_command', 'read_file'):
            self.assertIn(tool, pre['matcher'])
        self.assertEqual(pre['hooks'], [door('pre', 'agy', 60)])

    def test_tools_a_cli_lacks_give_no_entry_never_one_for_every_tool(self):
        asks = features.Feature('asks', Path('/f'), False, Path('/f/x.py'), 1, {'pre': 1},
                                {cli: {'pre': frozenset({'ask'})} for cli in DOORS})
        self.assertEqual(write_hooks.entries('claude', [asks]), (('PreToolUse', 'pre', 'AskUserQuestion|ExitPlanMode', 60),))
        for cli in ('codex', 'agy'):  # no dialog tools there
            self.assertEqual(write_hooks.entries(cli, [asks]), (), cli)

    def test_a_feature_that_moves_or_changes_its_budget_changes_no_entry(self):
        """Codex trusts a hook by the hash of its entry: an unchanged entry needs no new approval."""
        before = write_hooks.files(self.features)
        moved = [features.Feature(f.name, Path('/moved') / f.name, f.cloud, Path('/moved/x.py'), f.order,
                                  {kind: seconds + 7 for kind, seconds in f.budget.items()}, f.wants)
                 for f in self.features]
        self.assertEqual(write_hooks.files(moved), before)

    def test_every_command_exits_zero_when_the_door_is_missing(self):
        for cli in DOORS:
            command = door('pre', cli)['command']
            run = subprocess.run(['sh', '-c', command], input='{}', capture_output=True, text=True, cwd='/',
                                 env={'HOME': '/nonexistent', 'PATH': '/usr/bin:/bin', 'CLAUDE_PLUGIN_ROOT': '/nonexistent'})
            self.assertEqual(run.returncode, 0, cli)


class FilesTest(unittest.TestCase):
    def test_the_files_in_the_repo_are_up_to_date(self):
        for name, text in write_hooks.files(features.find()).items():
            self.assertEqual((ROOT / name).read_text(), text, f'{name}: run scripts/write_hooks.py')

    def test_codex_finds_no_hooks_in_the_plugin(self):
        self.assertFalse((ROOT / 'hooks/hooks.json').exists(), 'Codex would run every hook twice')

    def test_check_names_a_stale_file_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / 'features', root / 'features', ignore=shutil.ignore_patterns('__pycache__', 'tests'))

            def run(*argv):
                out = io.StringIO()
                with redirect_stdout(out):
                    return write_hooks.main(argv, root), out.getvalue()

            status, said = run('--check')
            self.assertEqual((status, (root / 'hooks.json').exists()), (1, False))
            self.assertIn('hooks/claude.json: out of date', said)
            self.assertEqual(run()[0], 0)
            self.assertEqual(run('--check'), (0, ''))
            (root / 'hooks/codex.json').write_text(json.dumps({}))
            self.assertEqual(run('--check')[0], 1)


if __name__ == '__main__':
    unittest.main()
