"""Load the repo's scripts in tests by path (some names have hyphens), and find its skills."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL_FOLDERS = ('skills', 'features')  # where the repo's skills are: a feature's own sit in its folder


def load(script):
    """The module in scripts/<script>, or in lib/<script>, e.g. load('door.py')."""
    path = next((ROOT / base / script for base in ('scripts', 'lib') if (ROOT / base / script).is_file()),
                ROOT / 'scripts' / script)
    spec = importlib.util.spec_from_file_location(path.stem.replace('-', '_'), path)
    assert spec and spec.loader, path
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def repo_skills(root):
    """{name: folder} of every skill in the repo: a folder holding a SKILL.md, under SKILL_FOLDERS or one
    level down in a bundle (skills/git/). The CLIs read one level, so a name twice is an error."""
    found = {}
    for top in SKILL_FOLDERS:
        for outer in sorted(path for path in (Path(root) / top).glob('*') if path.is_dir()):
            inner = [outer] if (outer / 'SKILL.md').is_file() else sorted(
                path.parent for path in outer.glob('*/SKILL.md'))
            for folder in inner:
                if folder.name in found:
                    raise ValueError(f'Two skills named {folder.name}: {found[folder.name]} and {folder}')
                found[folder.name] = folder
    return found
