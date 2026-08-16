"""用本地小文件验证 EasyOCR 缓存校验、分片合并与压缩包提取。"""

import hashlib
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from autowsgr.vision import easyocr_models_checker as checker
from autowsgr.vision import easyocr_models_cli as cli


@pytest.fixture
def cached_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    model = tmp_path / 'model.pth'
    model.write_bytes(b'old')
    monkeypatch.setattr(checker, 'ensure_model_dir', lambda: str(tmp_path))
    monkeypatch.setattr(checker, 'MODEL_FILES', [model.name])
    monkeypatch.setitem(
        cli.EXPECTED_MD5, model.name, hashlib.md5(b'new', usedforsecurity=False).hexdigest()
    )
    return model


def test_replaces_corrupt_model_once_and_reuses_verified_cache(cached_model: Path) -> None:
    def download(url: str, dest: str) -> None:
        assert url.endswith('/model.pth')
        assert cached_model.read_bytes() == b'old'
        Path(dest).write_bytes(b'new')

    with patch.object(cli, 'download_file', side_effect=download) as fetch:
        checker.ensure_models()
        checker.ensure_models()
    assert cached_model.read_bytes() == b'new'
    fetch.assert_called_once()


@pytest.mark.parametrize('interrupted', [True, False])
def test_failed_download_preserves_previous_file(cached_model: Path, interrupted: bool) -> None:
    tmp = cached_model.with_suffix('.pth.tmp')
    tmp.write_bytes(b'stale')

    def download(_url: str, dest: str) -> None:
        assert not Path(dest).exists()
        Path(dest).write_bytes(b'partial')
        if interrupted:
            raise ConnectionError('interrupted')

    with (
        patch.object(cli, 'download_file', side_effect=download),
        pytest.raises(
            ConnectionError if interrupted else RuntimeError,
            match='interrupted' if interrupted else 'MD5',
        ),
    ):
        checker.ensure_models()
    assert cached_model.read_bytes() == b'old'
    assert not tmp.exists()


def test_split_model_is_assembled_in_order_without_temporary_files(tmp_path: Path) -> None:
    dest = tmp_path / 'model.pth'

    def download(url: str, path: str) -> None:
        Path(path).write_bytes(url.rsplit('_', 1)[-1].encode())

    with patch.object(cli, 'download_file', side_effect=download):
        cli.download_split('https://example.invalid/', dest.name, str(dest), parts=3)
    assert dest.read_bytes() == b'001002003'
    assert list(tmp_path.iterdir()) == [dest]


@pytest.mark.parametrize('has_model', [True, False])
def test_zip_selects_named_model_and_removes_archive(tmp_path: Path, has_model: bool) -> None:
    dest = tmp_path / 'model.pth'

    def download(_url: str, path: str) -> None:
        with ZipFile(path, 'w') as archive:
            archive.writestr('README', 'info')
            if has_model:
                archive.writestr('other.pth', b'other')
                archive.writestr('nested/model.pth', b'expected')

    with patch.object(cli, 'download_file', side_effect=download):
        if has_model:
            cli.download_zip('https://example.invalid/model.zip', dest.name, str(dest))
            assert dest.read_bytes() == b'expected'
        else:
            with pytest.raises(RuntimeError, match='未找到'):
                cli.download_zip('https://example.invalid/model.zip', dest.name, str(dest))
            assert not dest.exists()
    assert not list(tmp_path.glob('*.zip'))
