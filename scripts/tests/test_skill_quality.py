"""What every skill in this repo keeps to: names, frontmatter, size, links, references and distinct descriptions."""
import json
import math
from pathlib import Path
import re
import tempfile
import unittest

from support import ROOT, SKILL_FOLDERS, repo_skills

MAX_SKILL_BYTES = 20_000
COLLISION_THRESHOLD = 0.75
DISALLOWED_SKILL_FILES = ('test-*.md', 'CREATION-LOG.md')
STOPWORDS = frozenset({
    'a', 'an', 'and', 'any', 'are', 'as', 'at', 'be', 'before', 'by', 'for',
    'from', 'in', 'into', 'is', 'it', 'its', 'my', 'need', 'needs', 'of', 'on',
    'or', 'our', 'so', 'that', 'the', 'them', 'this', 'to', 'use', 'want',
    'we', 'when', 'with', 'you', 'your', 'help', 'me', 'i',
})
FENCE_RE = re.compile(r'^\s*(`{3,}|~{3,})')
INLINE_CODE_RE = re.compile(r'``[^`]*``|`[^`]*`')
LINK_RE = re.compile(r'!?\[[^\]]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)')

# Anthropic's limits for a skill ("Skill authoring best practices", platform.claude.com); the
# matt-writing-for-agents skill states them in SKILL-MECHANICS.md.
MAX_NAME_CHARS = 64
MAX_DESCRIPTION_CHARS = 1024
MAX_BODY_LINES = 500
RESERVED_NAME_WORDS = ('anthropic', 'claude')
CONTENTS_OVER_LINES = 100  # a longer reference file opens with a contents list
CONTENTS_WITHIN_LINES = 30  # "opens with": room for the title and an intro paragraph above it
NAME_RE = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
TAG_RE = re.compile(r'</?[A-Za-z][^<>]*>')
# A quoted trigger ("grill me") is the user's words, not the description's point of view.
QUOTED_RE = re.compile(r'"[^"]*"|(?<!\w)\'[^\']*\'(?!\w)|`[^`]*`')
FIRST_SECOND_PERSON_RE = re.compile(r"\b(I|[Mm]e|[Mm]y|[Ww]e|[Oo]ur|[Yy]ou|[Yy]our)\b")
CONTENTS_RE = re.compile(r'^#{1,6}\s+(?:table of )?contents\b', re.IGNORECASE)
WINDOWS_PATH_RE = re.compile(r'\b[\w.-]+\\[\w.-]+\.(?:py|sh|md|json|ts|js)\b')
NOTICE_FILES = ('CREDITS.md',)  # an author's notices beside LICENSE: not reference to point at
# Reference files of skills pinned in skills.lock that miss a packaging rule. Fixing one is a local
# edit to re-apply at every upstream refresh, so each waits here for that call; the test fails when
# an entry stops being true.
KNOWN_UPSTREAM_GAPS = {'unpointed': set(), 'no contents': set()}  # none waiting: the five were fixed here


def parse_frontmatter(text):
    """Parse SKILL.md YAML frontmatter; raise ValueError on missing closing --- or duplicate keys."""
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        raise ValueError('missing opening ---')
    try:
        end = lines.index('---', 1)
    except ValueError as err:
        raise ValueError('missing closing ---') from err
    fm_lines = lines[1:end]
    fields = {}
    block_key = None
    block_lines = []
    for line in fm_lines:
        if not line.strip():
            continue
        if line.startswith((' ', '\t')):
            if block_key is not None:
                block_lines.append(line.strip())
            continue
        if block_key is not None:
            fields[block_key] = ' '.join(block_lines).strip()
            block_key = None
            block_lines = []
        if line.lstrip().startswith('#'):
            continue
        key, sep, raw = line.partition(':')
        if not sep:
            raise ValueError(f'malformed frontmatter line: {line!r}')
        key = key.strip()
        if key in fields:
            raise ValueError(f'duplicate frontmatter key: {key}')
        val = raw.strip()
        if val in ('|', '>', '|-', '>-'):
            block_key = key
            fields[key] = ''
        else:
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            fields[key] = val
    if block_key is not None:
        fields[block_key] = ' '.join(block_lines).strip()
    return fields, fm_lines


def broken_relative_links(md_path):
    """Return [(lineno, target)] for relative Markdown links in md_path whose target does not exist."""
    broken = []
    fence = None
    for lineno, line in enumerate(md_path.read_text().splitlines(), 1):
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            continue
        if fence is not None:
            continue
        cleaned = INLINE_CODE_RE.sub('', line)
        for match in LINK_RE.finditer(cleaned):
            target = match.group(1)
            if target.startswith(('http://', 'https://', 'mailto:', '#')) or '<' in target or '>' in target:
                continue
            path_part = target.split('#', 1)[0]
            if not path_part:
                continue
            if not (md_path.parent / path_part).resolve().exists():
                broken.append((lineno, target))
    return broken


def _tokenize(text):
    return [tok for tok in re.split(r'[^a-z0-9]+', text.lower()) if len(tok) > 2 and tok not in STOPWORDS]


def label(folder):
    """A skill folder's path in the repo, without the skills/ every one but a feature's starts with."""
    return folder.relative_to(ROOT).as_posix().removeprefix('skills/')


def model_invoked_descriptions(workspace):
    """{name: description} for the skills an agent can fire itself (no disable-model-invocation: true)."""
    found = {}
    for name, folder in sorted(repo_skills(workspace).items()):
        fields, _ = parse_frontmatter((folder / 'SKILL.md').read_text())
        if fields.get('disable-model-invocation', '').lower() != 'true':
            found[name] = fields['description']
    return found


def description_collisions(items, threshold=COLLISION_THRESHOLD):
    """Return [(cosine, name_a, name_b)] for pairs at or above threshold under stdlib TF-IDF.

    Only the descriptions are scored; names are labels. Counting name tokens as well would let one
    description under two different names score below the threshold.
    """
    docs = {}
    df = {}
    for name, description in items.items():
        tf = {}
        for tok in _tokenize(description):
            tf[tok] = tf.get(tok, 0) + 1
        docs[name] = tf
        for tok in tf:
            df[tok] = df.get(tok, 0) + 1
    n = len(docs)
    vectors = {}
    for name, tf in docs.items():
        vec = {tok: count * math.log(1 + n / (1 + df[tok])) for tok, count in tf.items()}
        norm = math.sqrt(sum(val * val for val in vec.values()))
        vectors[name] = (vec, norm)
    collisions = []
    names = sorted(vectors)
    for i, a in enumerate(names):
        vec_a, norm_a = vectors[a]
        if not norm_a:
            continue
        for b in names[i + 1:]:
            vec_b, norm_b = vectors[b]
            if not norm_b:
                continue
            dot = sum(val * vec_b[tok] for tok, val in vec_a.items() if tok in vec_b)
            score = dot / (norm_a * norm_b)
            if score >= threshold:
                collisions.append((score, a, b))
    return sorted(collisions, reverse=True)


def frontmatter_problems(fields):
    """What a skill's name and description break of Anthropic's limits, one message each.

    Point of view and the "when" are asked only of a description an agent reads to choose the skill.
    """
    name, description = fields.get('name', ''), fields.get('description', '')
    problems = []
    if len(name) > MAX_NAME_CHARS or not NAME_RE.fullmatch(name):
        problems.append(f'name is not {MAX_NAME_CHARS} or fewer lowercase letters, digits and hyphens')
    problems += [f'name holds the reserved word {word}' for word in RESERVED_NAME_WORDS if word in name]
    if len(description) > MAX_DESCRIPTION_CHARS:
        problems.append(f'description is {len(description)} characters (limit {MAX_DESCRIPTION_CHARS})')
    tags = TAG_RE.findall(description)
    if tags:
        problems.append(f'description holds XML-like tags {tags}: write a placeholder as an example value')
    if fields.get('disable-model-invocation', '').lower() != 'true':
        person = sorted(set(FIRST_SECOND_PERSON_RE.findall(QUOTED_RE.sub(' ', description))))
        if person:
            problems.append(f'description is not in the third person: {person}')
        if not re.search(r'\bwhen\b', description, re.IGNORECASE):
            problems.append('description does not say when to use the skill')
    return problems


def reference_files(folder):
    """The Markdown a skill discloses behind SKILL.md: every .md but SKILL.md and the notices."""
    return sorted(path for path in folder.rglob('*.md') if path.name not in ('SKILL.md', *NOTICE_FILES))


def unpointed_references(folder):
    """Reference files SKILL.md never names: by path, by file name or by folder ('templates/')."""
    text = (folder / 'SKILL.md').read_text()
    missing = []
    for path in reference_files(folder):
        rel = path.relative_to(folder)
        pointers = [rel.as_posix(), path.name, *(f'{parent.as_posix()}/' for parent in rel.parents if parent.parts)]
        if not any(pointer in text for pointer in pointers):
            missing.append(rel.as_posix())
    return missing


def missing_contents(folder):
    """Reference files over CONTENTS_OVER_LINES lines with no Contents heading near the top."""
    missing = []
    for path in reference_files(folder):
        lines = path.read_text().splitlines()
        if len(lines) > CONTENTS_OVER_LINES and not any(map(CONTENTS_RE.match, lines[:CONTENTS_WITHIN_LINES])):
            missing.append(path.relative_to(folder).as_posix())
    return missing


class SkillQualityTest(unittest.TestCase):
    def test_every_skill_but_the_generated_router_belongs_to_a_core_feature(self):
        features = json.loads((ROOT / 'lib/installer/core.json').read_text())['features'].values()
        core = {Path(skill).name for feature in features for skill in feature.get('skills', [])}
        self.assertEqual(set(repo_skills(ROOT)) - {'which-skill'}, core)

    def test_every_skill_is_named_by_its_folder_and_parses_as_strict_yaml(self):
        names = repo_skills(ROOT)
        self.assertIn('which-skill', names)
        for name, folder in names.items():
            text = (folder / 'SKILL.md').read_text()
            self.assertTrue(text.startswith(f'---\nname: {name}\n'), name)
            self.assertNotRegex(text, r'/Users/|/opt/homebrew')
            fields, fm_lines = parse_frontmatter(text)
            self.assertTrue(fields.get('description', '').strip(), f'{name}: empty description')
            # Strict YAML (Pi) rejects ': ' or ' #' inside an unquoted value.
            for line in fm_lines:
                key, _, value = line.partition(': ')
                if value[:1] not in ('"', "'", '|', '>'):
                    self.assertNotRegex(value, r': | #|:$', f'{name}: quote {key}')

    def test_repo_skills_pass_size_hygiene_and_link_checks(self):
        names = repo_skills(ROOT)
        disallowed = sorted(
            str(path.relative_to(ROOT))
            for top in SKILL_FOLDERS
            for pattern in DISALLOWED_SKILL_FILES
            for path in (ROOT / top).rglob(pattern)
        )
        self.assertEqual(disallowed, [], f'disallowed scratch files in skills/: {disallowed}')
        for name, folder in sorted(names.items()):
            skill_md = folder / 'SKILL.md'
            size = skill_md.stat().st_size
            self.assertLess(size, MAX_SKILL_BYTES, f'{name}/SKILL.md is {size} bytes (limit {MAX_SKILL_BYTES})')
            for md in sorted(folder.rglob('*.md')):
                broken = broken_relative_links(md)
                self.assertEqual(broken, [], f'{md.relative_to(ROOT)} has broken links: {broken}')

    def test_repo_skills_keep_the_frontmatter_and_body_limits(self):
        for name, folder in sorted(repo_skills(ROOT).items()):
            text = (folder / 'SKILL.md').read_text()
            fields, fm_lines = parse_frontmatter(text)
            self.assertEqual(frontmatter_problems(fields), [], name)
            body = len(text.splitlines()) - len(fm_lines) - 2  # less the two --- lines
            self.assertLess(body, MAX_BODY_LINES, f'{name}/SKILL.md body is {body} lines (limit {MAX_BODY_LINES})')

    def test_repo_reference_files_are_pointed_at_and_open_with_contents(self):
        skills_root = ROOT / 'skills'
        found = {'unpointed': set(), 'no contents': set()}
        for name, folder in sorted(repo_skills(ROOT).items()):
            prefix = label(folder)
            found['unpointed'].update(f'{prefix}/{rel}' for rel in unpointed_references(folder))
            found['no contents'].update(f'{prefix}/{rel}' for rel in missing_contents(folder))
            for md in sorted(folder.rglob('*.md')):
                self.assertNotRegex(md.read_text(), WINDOWS_PATH_RE, f'{md.relative_to(ROOT)}: use forward slashes')
        self.assertEqual(found, KNOWN_UPSTREAM_GAPS)  # a new gap, or a known one that was fixed
        pinned = json.loads((skills_root / 'skills.lock').read_text())['skills']
        for gap in sorted(set().union(*KNOWN_UPSTREAM_GAPS.values())):
            self.assertIn(gap.split('/')[0], pinned, f'{gap}: only a pinned skill may wait in KNOWN_UPSTREAM_GAPS')

    def test_frontmatter_problems_name_each_broken_limit(self):
        good = {'name': 'pdf-processing', 'description': 'Extracts text from PDFs. Use when the user says "help me".'}
        self.assertEqual(frontmatter_problems(good), [])
        self.assertEqual(frontmatter_problems({**good, 'description': "Lands the user's 'approve 57' when asked."}), [])
        for fields, expected in (
            ({**good, 'name': 'PDF_tools'}, 'lowercase letters, digits and hyphens'),
            ({**good, 'name': 'p' * (MAX_NAME_CHARS + 1)}, 'lowercase letters, digits and hyphens'),
            ({**good, 'name': 'claude-helper'}, 'reserved word claude'),
            ({**good, 'description': 'x when ' * 200}, f'limit {MAX_DESCRIPTION_CHARS}'),
            ({**good, 'description': 'Tags archive/<name> when a branch goes.'}, "XML-like tags ['<name>']"),
            ({**good, 'description': 'Use when you need a PDF read.'}, "third person: ['you']"),
            ({**good, 'description': 'Extracts text from PDFs.'}, 'does not say when'),
        ):
            with self.subTest(expected):
                self.assertTrue(any(expected in problem for problem in frontmatter_problems(fields)))
        by_hand = {'name': 'router', 'description': 'Ask which skill fits your work.', 'disable-model-invocation': 'true'}
        self.assertEqual(frontmatter_problems(by_hand), [])  # a human reads it: no point of view, no "when"

    def test_reference_checks_find_the_unpointed_file_and_the_long_one_without_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'templates').mkdir()
            (folder / 'SKILL.md').write_text('See [forms](FORMS.md) and `templates/<type>.md`.\n')
            long_text = '# Title\n' + 'line\n' * CONTENTS_OVER_LINES
            (folder / 'FORMS.md').write_text(long_text.replace('# Title\n', '# Title\n\n## Contents\n', 1))
            (folder / 'templates/memo.md').write_text(long_text)
            (folder / 'STRAY.md').write_text('# short\n')
            (folder / 'CREDITS.md').write_text('# thanks\n')
            self.assertEqual(unpointed_references(folder), ['STRAY.md'])
            self.assertEqual(missing_contents(folder), ['templates/memo.md'])

    def test_model_invoked_descriptions_do_not_collide(self):
        model_invoked = model_invoked_descriptions(ROOT)
        self.assertGreater(len(model_invoked), 0)
        self.assertNotIn('learn', model_invoked)  # disable-model-invocation: true excluded
        collisions = description_collisions(model_invoked, threshold=COLLISION_THRESHOLD)
        self.assertEqual(
            collisions,
            [],
            f'model-invoked skill description collisions >= {COLLISION_THRESHOLD}: {collisions}',
        )

    def test_collision_check_flags_a_copy_of_any_real_description(self):
        model_invoked = model_invoked_descriptions(ROOT)
        for name, description in model_invoked.items():
            with self.subTest(skill=name):
                hits = description_collisions({**model_invoked, 'zz-copy': description})
                self.assertIn((name, 'zz-copy'), [(a, b) for _, a, b in hits])  # 'zz-' sorts last

    def test_parse_frontmatter_checks_closing_fence_duplicates_and_blocks(self):
        with self.assertRaisesRegex(ValueError, 'missing closing ---'):
            parse_frontmatter('---\nname: demo\ndescription: hi\n')
        with self.assertRaisesRegex(ValueError, 'duplicate frontmatter key: description'):
            parse_frontmatter('---\nname: demo\ndescription: one\ndescription: two\n---\n')
        fields, _ = parse_frontmatter(
            '---\nname: demo\ndescription: >\n  first line\n  second line\nmetadata:\n  author: test\n---\n'
        )
        self.assertEqual(fields['description'], 'first line second line')

    def test_broken_relative_links_catches_missing_and_ignores_fences_code_and_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'EXISTS.md').write_text('# ok\n')
            md = folder / 'SKILL.md'
            md.write_text(
                'See [ok](EXISTS.md#heading), [web](https://example.com), [anchor](#local),\n'
                'inline `[fake](NOPE.md)` and [placeholder](<path>), plus [bad](MISSING.md).\n'
                '```markdown\n[fenced](ALSO_MISSING.md)\n```\n'
            )
            self.assertEqual(broken_relative_links(md), [(2, 'MISSING.md')])

    def test_description_collisions_flag_one_description_under_two_names(self):
        same = 'Review pull request diffs against coding standards and spec requirements.'
        items = {
            'spec-audit': same,
            'diff-check': same,
            'daily-log': 'Record finished engineering work in the daily log journal file.',
        }
        hits = description_collisions(items, threshold=COLLISION_THRESHOLD)
        self.assertEqual([(a, b) for _, a, b in hits], [('diff-check', 'spec-audit')])
        self.assertAlmostEqual(hits[0][0], 1.0)


if __name__ == '__main__':
    unittest.main()
