"""离线检查用户入口、技能引用和可复制示例，不执行文档中的命令。"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
import yaml


_ROOT = Path(__file__).resolve().parents[3]
_SKILLS = _ROOT / '.agents/skills'
_AGENTS = _ROOT / 'AGENTS.md'
_GUIDES = [
    _AGENTS,
    _ROOT / 'README.md',
    _ROOT / 'docs/README.md',
    *sorted((_ROOT / 'docs/usage').glob('*.md')),
    *sorted(_SKILLS.rglob('*.md')),
]


def test_skill_index() -> None:
    index = _AGENTS.read_text(encoding='utf-8')
    entries = sorted(_SKILLS.glob('*/SKILL.md'))
    assert entries
    for entry in entries:
        assert f'({entry.relative_to(_ROOT).as_posix()})' in index
        text = entry.read_text(encoding='utf-8')
        assert text.startswith('---\n'), entry
        metadata = yaml.safe_load(text.split('---', 2)[1])
        assert set(metadata) == {'name', 'description'}, entry
        assert metadata['name'] == entry.parent.name
        assert metadata['description'].strip(), entry


@pytest.mark.parametrize('guide', _GUIDES, ids=lambda path: path.relative_to(_ROOT).as_posix())
def test_guide_examples_and_links(guide: Path) -> None:
    text = guide.read_text(encoding='utf-8')
    for language, source in re.findall(r'^```(\w+)\n(.*?)^```', text, re.MULTILINE | re.DOTALL):
        if language == 'python':
            ast.parse(source, filename=str(guide))
        elif language == 'yaml':
            yaml.safe_load(source)

    # 命令中的脚本路径以仓库根目录为基准，Markdown 链接以文档所在目录为基准。
    for script in re.findall(r'\bpython (?:-I )?(\.agents/skills/[\w/-]+\.py)\b', text):
        assert (_ROOT / script).is_file(), f'{guide.name} → {script}'

    # 只检查 Markdown 正文中的相对路径，跳过示例里的占位链接和外部站点。
    prose = re.sub(r'^```.*?^```', '', text, flags=re.MULTILINE | re.DOTALL)
    for href in re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)', prose):
        url = urlsplit(href)
        if url.scheme or url.netloc or not url.path:
            continue
        target = guide.parent / unquote(url.path)
        assert target.exists(), f'{guide.name} → {href}'
