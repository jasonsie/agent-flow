"""adapters: what differs between the CLIs on the hook side and the install side, one adapter per CLI (lib/adapters).

Run: python3 -m unittest discover -s scripts/tests -p 'test_adapters.py' -v
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import unittest.mock

from support import ROOT

sys.path.insert(0, str(ROOT / 'lib'))
sys.path.insert(0, str(ROOT / 'scripts'))
import adapters  # noqa: E402
import agent_hooks  # noqa: E402
import agent_sessions  # noqa: E402
from adapters.base import Extension  # noqa: E402

PATCH = '*** Begin Patch\n*** Update File: a/b.py\n@@\n-x\n+y\n*** Add File: c.py\n+z\n*** Move to: d.py\n*** End Patch'


class RegistryTest(unittest.TestCase):
    def test_one_adapter_per_cli_in_the_config_and_no_other(self):
        listed = set(json.loads((ROOT / 'config/ai-clis.json').read_text())['clis'])
        self.assertEqual(set(adapters.CLIS), listed)
        for cli in adapters.CLIS:
            self.assertEqual(adapters.get(cli).cli, cli)

    def test_an_unknown_cli_gets_an_adapter_with_no_tools_and_the_plain_command_field(self):
        stranger = adapters.get('nova')
        self.assertEqual((stranger.action_of('Bash'), stranger.command({'command': 'ls'}), stranger.files({}, 'edit')),
                         ('other', 'ls', ()))


class ToolsTest(unittest.TestCase):
    def test_each_cli_names_its_tools_by_what_they_do(self):
        for cli, tool, action in (('claude', 'Write', 'edit'), ('claude', 'Bash', 'shell'), ('claude', 'Grep', 'read'),
                                  ('claude', 'ExitPlanMode', 'ask'), ('codex', 'apply_patch', 'edit'),
                                  ('codex', 'Bash', 'shell'), ('agy', 'run_command', 'shell'),
                                  ('agy', 'view_file', 'read'), ('pi', 'bash', 'shell'), ('pi', 'write', 'edit'),
                                  ('pi', 'Bash', 'other'), ('claude', 'bash', 'other')):
            self.assertEqual(adapters.get(cli).action_of(tool), action, (cli, tool))


class CommandTest(unittest.TestCase):
    def test_the_command_and_its_folder_sit_where_the_cli_puts_them(self):
        self.assertEqual(adapters.get('claude').command({'command': 'git status'}), 'git status')
        self.assertEqual(adapters.get('agy').command({'CommandLine': 'git status', 'Cwd': '/w'}), 'git status')
        self.assertEqual(adapters.get('agy').folder({'CommandLine': 'ls', 'Cwd': '/w'}), '/w')
        self.assertEqual(adapters.get('claude').folder({'command': 'ls', 'Cwd': '/w'}), '')
        self.assertEqual(adapters.get('pi').command({'command': 7}), '')

    def test_a_new_folder_goes_into_the_input_or_in_front_of_the_command(self):
        self.assertEqual(adapters.get('agy').with_command({'CommandLine': 'ls', 'Other': 1}, 'ls -a', '/n'),
                         {'CommandLine': 'ls -a', 'Cwd': '/n', 'Other': 1})
        self.assertEqual(adapters.get('claude').with_command({'command': 'ls', 'description': 'd'}, 'ls -a', '/n x'),
                         {'command': "cd '/n x' && ls -a", 'description': 'd'})
        self.assertEqual(adapters.get('pi').with_command({'command': 'ls'}, 'ls -a'), {'command': 'ls -a'})
        self.assertTrue(adapters.get('agy').takes_folder)
        self.assertFalse(adapters.get('codex').takes_folder)


class FilesTest(unittest.TestCase):
    def test_a_call_names_its_files_in_the_cli_s_fields(self):
        self.assertEqual(adapters.get('claude').files({'file_path': '/a.py'}, 'edit'), ('/a.py',))
        self.assertEqual(adapters.get('claude').files({'notebook_path': '/a.ipynb'}, 'edit'), ('/a.ipynb',))
        self.assertEqual(adapters.get('pi').files({'path': 'a.py', 'content': 'x'}, 'edit'), ('a.py',))
        self.assertEqual(adapters.get('agy').files({'TargetFile': '/t', 'SearchPath': '/s'}, 'read'), ('/t', '/s'))
        self.assertEqual(adapters.get('claude').files({'file_path': 7}, 'edit'), ())

    def test_codex_names_them_in_the_headers_of_its_patch(self):
        self.assertEqual(adapters.get('codex').files({'command': PATCH}, 'edit'), ('a/b.py', 'c.py', 'd.py'))
        self.assertEqual(adapters.get('codex').files({'command': PATCH}, 'shell'), ())

    def test_a_move_rewrites_the_names_a_call_holds(self):
        def move(path):
            return '/new' + path if path.startswith('/old') else None
        self.assertEqual(adapters.get('claude').retarget({'file_path': '/old/a', 'x': 1}, 'edit', '/old', move),
                         {'file_path': '/new/old/a', 'x': 1})
        self.assertEqual(adapters.get('claude').retarget({'file_path': '/else/a'}, 'edit', '/old', move), None)

    def test_a_moved_patch_header_is_relative_to_the_folder(self):
        def move(path):
            return path.replace('/old', '/new') if path.startswith('/old') else None
        patch = '*** Update File: a.py\n*** Add File: /elsewhere/b.py'
        out = adapters.get('codex').retarget({'command': patch}, 'edit', '/old', move)
        self.assertEqual(out, {'command': '*** Update File: ../new/a.py\n*** Add File: /elsewhere/b.py'})


def call(cli, tool, args, folder='/w'):
    """The Event of a 'pre' hook call in `cli`'s own input shape."""
    if cli == 'agy':
        data = {'conversationId': 's', 'workspacePaths': [folder], 'toolCall': {'name': tool, 'args': args}}
    else:
        data = {'session_id': 's', 'cwd': folder, 'tool_name': tool, 'tool_input': args}
    return agent_hooks.read(cli, 'pre', data)


class EventTest(unittest.TestCase):
    def test_a_shell_event_gives_the_command_and_the_folder_it_runs_in(self):
        agy = call('agy', 'run_command', {'CommandLine': 'git status', 'Cwd': '/w/x'})
        self.assertEqual((agy.command, agy.command_folder, agy.files), ('git status', '/w/x', ()))
        claude = call('claude', 'Bash', {'command': 'git status'})
        self.assertEqual((claude.command, claude.command_folder), ('git status', '/w'))

    def test_an_edit_event_gives_the_files_the_call_names(self):
        self.assertEqual(call('claude', 'Write', {'file_path': '/w/a.py'}).files, ('/w/a.py',))
        self.assertEqual(call('codex', 'apply_patch', {'command': PATCH}).files, ('a/b.py', 'c.py', 'd.py'))
        self.assertEqual(call('pi', 'edit', {'path': 'a.py'}).command, '')

    def test_the_properties_follow_a_rewritten_input(self):
        from dataclasses import replace
        event = replace(call('agy', 'run_command', {'CommandLine': 'ls'}), tool_input={'CommandLine': 'pwd', 'Cwd': '/n'})
        self.assertEqual((event.command, event.command_folder), ('pwd', '/n'))
        self.assertIs(event.adapter, adapters.get('agy'))


class HookFileTest(unittest.TestCase):
    """What the installer writes into each CLI's hook file: a change here is a new Codex /hooks approval."""

    def test_the_matchers_the_kinds_and_the_times_are_the_ones_the_hook_files_hold(self):
        self.assertEqual(agent_hooks.MATCHERS, {
            'claude': {'edit': 'Edit|Write|NotebookEdit', 'shell': 'Bash', 'read': 'Read|Glob|Grep',
                       'ask': 'AskUserQuestion|ExitPlanMode'},
            'codex': {'edit': 'Edit|Write', 'shell': 'Bash'},
            'agy': {'edit': 'write_to_file|replace_file_content|multi_replace_file_content', 'shell': 'run_command',
                    'read': 'view_file|list_dir|find_by_name|grep_search'}})
        self.assertEqual(agent_hooks.KINDS, {
            'claude': ('pre', 'tool', 'stop', 'end', 'prompt', 'error', 'permission', 'form', 'start', 'create',
                       'remove'),
            'codex': ('pre', 'tool', 'stop', 'end', 'prompt', 'permission', 'interrupt'),
            'agy': ('pre', 'tool', 'stop'), 'pi': ('pre', 'stop', 'end', 'prompt', 'start')})
        self.assertEqual(agent_hooks.TIMEOUTS, {
            'claude': {'pre': 60, 'end': 60, 'create': 60, 'remove': 60}, 'codex': {'pre': 60, 'end': 3, 'interrupt': 3},
            'agy': {'pre': 60}, 'pi': {'pre': 60, 'end': 60}})
        self.assertEqual((agent_hooks.CLIS, agent_hooks.HOOK_FILE_CLIS, agent_hooks.UNFLAGGED_CONTINUATION),
                         (('claude', 'codex', 'agy', 'pi'), ('claude', 'codex', 'agy'), ('agy', 'pi')))

    def test_each_adapter_holds_its_own(self):
        codex = adapters.get('codex')
        self.assertEqual((codex.kinds, codex.timeouts['end'], codex.matchers['edit'], codex.hook_file),
                         (agent_hooks.KINDS['codex'], 3, 'Edit|Write', True))
        self.assertEqual((adapters.get('pi').hook_file, adapters.get('pi').matchers, adapters.get('pi').continuation_unflagged),
                         (False, {}, True))
        self.assertFalse(adapters.get('claude').continuation_unflagged)


class CapabilityTest(unittest.TestCase):
    def test_what_a_cli_can_do_is_named_not_looked_up_by_its_id(self):
        self.assertEqual({cli: adapters.get(cli).enters_worktree for cli in adapters.CLIS},
                         {'claude': True, 'codex': False, 'agy': False, 'pi': False})
        self.assertEqual({cli: adapters.get(cli).shows_worktree_move for cli in adapters.CLIS},
                         {'claude': True, 'codex': False, 'agy': True, 'pi': False})

    def test_a_session_ends_for_good_unless_the_cli_says_it_goes_on(self):
        self.assertTrue(adapters.get('pi').session_survives_end('reload'))
        self.assertFalse(adapters.get('pi').session_survives_end('quit'))
        for cli in ('claude', 'codex', 'agy'):
            self.assertFalse(adapters.get(cli).session_survives_end('reload'), cli)

    def test_a_headless_run_is_told_by_the_environment_the_cli_sets(self):
        self.assertTrue(adapters.get('claude').is_headless({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}))
        self.assertFalse(adapters.get('claude').is_headless({'CLAUDE_CODE_ENTRYPOINT': 'cli'}))
        self.assertFalse(adapters.get('claude').is_headless({}))
        self.assertFalse(adapters.get('codex').is_headless({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}))

    def test_only_codex_opens_a_typed_prompt_undecided(self):
        self.assertEqual({cli: adapters.get(cli).prompt_starts_open for cli in adapters.CLIS},
                         {'claude': False, 'codex': True, 'agy': False, 'pi': False})


class InstallSideTest(unittest.TestCase):
    SERVER = {'name': 'docs', 'command': 'npx', 'args': ['-y', 'docs-mcp']}

    def test_only_codex_keeps_its_settings_and_servers_in_toml_under_its_own_key(self):
        self.assertEqual({cli: (adapters.get(cli).settings_format, adapters.get(cli).mcp_key) for cli in adapters.CLIS},
                         {'claude': ('json', 'mcpServers'), 'codex': ('toml', 'mcp_servers'),
                          'agy': ('json', 'mcpServers'), 'pi': ('json', 'mcpServers')})

    def test_a_cli_adds_a_server_through_its_own_mcp_add_or_has_its_file_edited(self):
        self.assertEqual(adapters.get('claude').mcp_add(self.SERVER),
                         ['claude', 'mcp', 'add', '-s', 'user', 'docs', '--', 'npx', '-y', 'docs-mcp'])
        self.assertEqual(adapters.get('codex').mcp_add(self.SERVER),
                         ['codex', 'mcp', 'add', 'docs', '--', 'npx', '-y', 'docs-mcp'])
        self.assertIsNone(adapters.get('agy').mcp_add(self.SERVER))
        self.assertIsNone(adapters.get('nobody').mcp_add(self.SERVER))

    def test_pi_passes_the_description_when_the_server_has_one(self):
        pi = adapters.get('pi')
        self.assertEqual(pi.mcp_add({'name': 'docs', 'command': 'npx'}), ['pi', 'mcp', 'add', 'docs', '--', 'npx'])
        self.assertEqual(pi.mcp_add({**self.SERVER, 'description': 'Docs'}),
                         ['pi', 'mcp', 'add', 'docs', '--description', 'Docs', '--', 'npx', '-y', 'docs-mcp'])

    def test_only_antigravity_has_no_mcp_list(self):
        self.assertEqual({cli: adapters.get(cli).mcp_lists for cli in adapters.CLIS},
                         {'claude': True, 'codex': True, 'agy': False, 'pi': True})

    def test_codex_and_pi_read_an_override_file_that_would_shadow_the_shared_instructions(self):
        self.assertEqual({cli: adapters.get(cli).instructions_override for cli in adapters.CLIS},
                         {'claude': None, 'codex': 'AGENTS.override.md', 'agy': None, 'pi': 'AGENTS.override.md'})

    def test_only_pi_loads_extension_files_from_a_folder(self):
        self.assertEqual({cli: adapters.get(cli).extensions for cli in adapters.CLIS},
                         {'claude': (), 'codex': (), 'agy': (),
                          'pi': (Extension('ai-dotfiles-hooks.ts', 'scripts/agent_hooks.ts',
                                           ('ai-dotfiles-daily-log.ts',)),
                                 Extension('ai-dotfiles-statusline.ts', 'scripts/statusline.ts'))})

    def test_only_antigravity_keeps_its_hooks_as_named_entries(self):
        self.assertEqual({cli: adapters.get(cli).hook_shape for cli in adapters.CLIS},
                         {'claude': 'events', 'codex': 'events', 'agy': 'named', 'pi': 'events'})

    def test_antigravity_names_an_entry_by_prefix_and_kind_and_retires_the_names_before_the_door(self):
        agy = adapters.get('agy')
        self.assertEqual(agy.hook_entry_prefix, 'ai-dotfiles-hook-')
        self.assertEqual(agy.retired_hook_entries,
                         ('ai-dotfiles-daily-log-tool', 'ai-dotfiles-daily-log-stop',
                          'ai-dotfiles-worktree-guard-pre', 'ai-dotfiles-small-commits-pre'))

    def test_only_codex_says_its_hooks_wait_for_approval(self):
        self.assertEqual({cli: adapters.get(cli).hooks_approval for cli in adapters.CLIS},
                         {'claude': None, 'codex': 'Codex: approve the new hooks once with /hooks; '
                                                   'Codex runs no unreviewed hook.', 'agy': None, 'pi': None})

    def test_pi_refuses_a_default_model_its_enabled_models_would_hide(self):
        pi = adapters.get('pi')
        keys = {'defaultProvider': 'p', 'defaultModel': 'm'}
        with self.assertRaisesRegex(ValueError, 'p/m is not in enabledModels'):
            pi.check_settings({'enabledModels': ['q/*'], **keys}, keys)
        pi.check_settings({'enabledModels': ['p/*'], **keys}, keys)
        pi.check_settings({'enabledModels': ['q/*']}, {'theme': 'x'})  # no model key managed: nothing to check
        adapters.get('claude').check_settings({'enabledModels': ['q/*'], **keys}, keys)


class SessionStoreTest(unittest.TestCase):
    def test_a_cli_names_where_its_transcripts_sit_under_home(self):
        self.assertEqual(adapters.get('claude').session_store, '.claude/projects')

    def test_claude_keeps_a_file_per_session_in_a_folder_per_project_and_its_subagents_deeper(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            for name in ('proj/a.jsonl', 'proj/a/subagents/agent-1.jsonl', 'other/b.jsonl', 'proj/notes.txt'):
                (store / name).parent.mkdir(parents=True, exist_ok=True)
                (store / name).write_text('')
            found = [path.relative_to(store).as_posix() for path in adapters.get('claude').transcripts(store)]
        self.assertEqual(found, ['other/b.jsonl', 'proj/a.jsonl'])
        self.assertEqual(adapters.get('claude').session_id('abc'), 'abc')

    def test_codex_keeps_a_folder_per_day_and_names_the_session_in_the_file_name(self):
        codex = adapters.get('codex')
        self.assertEqual(codex.session_store, '.codex/sessions')
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            for name in ('2026/11/03/rollout-2026-11-03T10-00-00-abc.jsonl', '2026/11/03/x/rollout-deep.jsonl',
                         'loose.jsonl'):
                (store / name).parent.mkdir(parents=True, exist_ok=True)
                (store / name).write_text('')
            found = [path.relative_to(store).as_posix() for path in codex.transcripts(store)]
        self.assertEqual(found, ['2026/11/03/rollout-2026-11-03T10-00-00-abc.jsonl'])
        self.assertEqual((codex.session_id('rollout-2026-11-03T10-00-00-abc'), codex.session_id('odd')), ('abc', 'odd'))
        self.assertEqual(codex.files_in_patch('*** Update File: a.py\n+*** Add File: quoted.py\n*** Move to: b.py'),
                         ['a.py', 'b.py'])

    def test_pi_keeps_a_file_per_session_named_by_time_and_id(self):
        pi = adapters.get('pi')
        self.assertEqual((pi.session_store, pi.session_id('2026-11-03T10-00-00Z_abc'), pi.session_id('plain')),
                         ('.pi/agent/sessions', 'abc', 'plain'))
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / 'proj').mkdir()
            (store / 'proj/2026_abc.jsonl').write_text('')
            (store / 'proj/deeper').mkdir()
            (store / 'proj/deeper/x.jsonl').write_text('')
            self.assertEqual([path.name for path in pi.transcripts(store)], ['2026_abc.jsonl'])

    def test_every_cli_that_keeps_a_store_reads_it(self):
        self.assertEqual([cli for cli in adapters.CLIS if adapters.get(cli).session_store], ['claude', 'codex', 'pi'])

    def test_a_cli_that_leaves_no_notes_is_not_read_for_them(self):
        self.assertEqual({cli: adapters.get(cli).leaves_notes for cli in adapters.CLIS},
                         {'claude': True, 'codex': False, 'agy': False, 'pi': False})
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(agent_sessions, '_tail') as tail:
            path = Path(tmp, 't.jsonl')
            path.write_text('{}')
            self.assertFalse(agent_sessions.note_since_prompt('codex', path, 'x'))
            tail.assert_not_called()

    def test_a_cli_with_no_store_has_no_transcripts_and_no_notes(self):
        self.assertIsNone(adapters.get('agy').session_store)
        self.assertEqual(adapters.get('agy').transcripts(Path('/nowhere')), [])
        self.assertFalse(adapters.get('agy').note_since_prompt(['{}'], 'x'))

    def test_claude_s_meta_rows_after_the_last_prompt_are_its_notes(self):
        def row(content, **flags):
            return json.dumps({'type': 'user', 'message': {'content': content}, **flags})
        lines = [row('go'), row('[Usage limit reached', isMeta=True)]
        self.assertTrue(adapters.get('claude').note_since_prompt(lines, '[Usage'))
        self.assertFalse(adapters.get('claude').note_since_prompt(lines + [row('again')], '[Usage'))


if __name__ == '__main__':
    unittest.main()
