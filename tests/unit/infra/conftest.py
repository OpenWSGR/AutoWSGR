"""配置和文件读写用例共享的临时文件。"""

from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def tmp_yaml(tmp_path: Path) -> Callable[[str, str], Path]:
    """创建临时 YAML 文件的工厂 fixture。"""

    def _factory(name: str, content: str) -> Path:
        p = tmp_path / name
        p.write_text(content, encoding='utf-8')
        return p

    return _factory
