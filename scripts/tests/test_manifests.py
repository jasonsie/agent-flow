"""The plugin's manifests: one name and one version, and hooks only where they are wanted."""
import json
import unittest

from support import ROOT

MANIFESTS = ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json', '.antigravity-plugin/plugin.json', 'package.json')


def read(name):
    return json.loads((ROOT / name).read_text())


class ManifestsTest(unittest.TestCase):
    def test_every_manifest_has_the_same_name_version_and_description(self):
        said = {tuple(read(name)[key] for key in ('name', 'version', 'description')) for name in MANIFESTS}
        self.assertEqual(len(said), 1, said)

    def test_the_marketplace_entry_leaves_the_version_to_the_plugin(self):
        (entry,) = read('.claude-plugin/marketplace.json')['plugins']
        self.assertEqual((entry['name'], entry['source'], 'version' in entry), ('agent-flow', './', False))

    def test_claude_is_given_its_hook_file_and_codex_none(self):
        self.assertEqual(read('.claude-plugin/plugin.json')['hooks'], './hooks/claude.json')
        self.assertEqual(read('.codex-plugin/plugin.json')['hooks'], [])  # the reason: scripts/write_hooks.py

    def test_nothing_runs_at_install(self):
        self.assertNotIn('scripts', read('package.json'))


if __name__ == '__main__':
    unittest.main()
