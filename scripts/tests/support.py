"""Load the repo's scripts in tests by path (some names have hyphens), and find its skills."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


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
    """{name: folder} of every skill in the repo: each skills/<name>/ that holds a SKILL.md."""
    return {path.parent.name: path.parent for path in sorted(Path(root).glob('skills/*/SKILL.md'))}
