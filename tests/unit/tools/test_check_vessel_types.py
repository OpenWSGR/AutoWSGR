"""舰种百科工具的快照重放和协议隔离测试。"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
import requests

from autowsgr.contracts.vessel_types import fleet_vessel_type_contract

from tools import check_vessel_types as wiki


if TYPE_CHECKING:
    from pathlib import Path


def _table(rows: str) -> str:
    return (
        '<table class="wikitable"><tr><th>全称</th><th>二字简称</th><th>字母缩写</th></tr>'
        f'{rows}</table>'
    )


def _row(label: str, code: str) -> str:
    names = {v.value: v.full_name for v in (*wiki.FLEET_VESSEL_TYPES, *wiki.EnemyOnlyType)}
    name = names.get(label, f'{label}全称')
    return f'<tr><td>{name}</td><td><i>{label}</i></td><td>{code}</td></tr>'


def _snapshot(*, extra: str = '', omit: str = '', change: str = '\uff21\uff30') -> bytes:
    player = {item.value: item.code for item in wiki.FLEET_VESSEL_TYPES}
    player['导巡'] = '\u041a\u0420'
    rows = ''.join(
        _row(label, change if code == 'AP' else code)
        for label, code in player.items()
        if label != omit
    )
    enemy = _row('旗舰', 'Elite') + _row('港口', 'Port') + _row('要塞', 'Fortress')
    enemy += _row('机场', 'Airfield') + _row('调谐', '?')
    html = '<table class="wikitable"><tr><th>无关</th></tr></table>'
    html += _table(rows + extra) + _table(enemy)
    page = {'title': '舰船类型', 'revid': 123, 'text': html, 'wikitext': 'source'}
    return json.dumps({'parse': page}).encode()


def test_download_then_offline_replay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _snapshot()
    response = Mock(content=raw)
    request = Mock(return_value=response)
    monkeypatch.setattr(wiki.requests, 'get', request)
    snapshot = tmp_path / 'wiki.json'
    before = fleet_vessel_type_contract()
    assert wiki.main(['--save', str(snapshot)]) == 0
    assert snapshot.read_bytes() == raw
    assert request.call_args.kwargs['params']['page'] == '舰船类型'
    response.raise_for_status.assert_called_once()
    assert wiki.main(['--input', str(snapshot), '--list']) == 0
    request.assert_called_once()
    output = capsys.readouterr().out
    assert '28 项' in output
    assert '大巡\tCBG' in output
    assert '防战\tBG' in output
    assert '导巡\tKP' in output
    assert fleet_vessel_type_contract() == before


def test_cli_reports_differences_without_modifying_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _snapshot(extra=_row('新增', 'NEW'), omit='航母', change='OTHER')
    snapshot = tmp_path / 'wiki.json'
    snapshot.write_bytes(raw)
    before = fleet_vessel_type_contract()
    assert wiki.main(['--input', str(snapshot)]) == 1
    result = capsys.readouterr().out
    assert '新增 新增全称' in result
    assert '缺失 航母 / CV' in result
    assert '缩写变化 补给 AP → OTHER' in result
    assert snapshot.read_bytes() == raw
    assert fleet_vessel_type_contract() == before


@pytest.mark.parametrize(
    'payload',
    [
        b'not json',
        b'{"error": "unavailable"}',
        _snapshot().replace(b'"revid": 123', b'"revid": true'),
        _snapshot().replace(b'"revid": 123', b'"revid": 0'),
        _snapshot(change=''),
        _snapshot(change='航母'),
        _snapshot(extra=_row('冲突', 'ＫＰ')),  # noqa: RUF001
        _snapshot(extra=_row('补给', 'NEW')),
        _snapshot(extra='<tr><td>不完整</td></tr>'),
        _snapshot().replace(b'wikitable', b'different'),
        _snapshot().replace(b'"wikitext": "source"', b'"wikitext": {}'),
    ],
)
def test_rejects_invalid_pages_and_normalization_collisions(
    payload: bytes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wiki, 'fetch_snapshot', lambda: payload)
    target = tmp_path / 'bad.json'
    assert wiki.main(['--save', str(target)]) == 2
    assert not target.exists()


def test_network_failure_preserves_previous_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / 'previous.json'
    target.write_bytes(b'previous')
    monkeypatch.setattr(wiki, 'fetch_snapshot', Mock(side_effect=requests.Timeout))
    assert wiki.main(['--save', str(target)]) == 2
    monkeypatch.setattr(wiki, 'fetch_snapshot', _snapshot)
    assert wiki.main(['--save', str(target)]) == 2
    assert target.read_bytes() == b'previous'


def test_moving_a_vessel_between_tables_is_reported() -> None:
    _, items = wiki.parse_snapshot(_snapshot())
    index = next(i for i, vessel in enumerate(items) if vessel.label == '导战')
    items[index] = replace(items[index], enemy_only=True)
    assert wiki.differences(items) == ['所属表变化 导战']


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('\u0415lit\u0435', 'Elite'),
        ('\u039a\u03a1', 'KP'),
        ('\uff1f', '?'),
        ('Airfield', 'Airfield'),
    ],
)
def test_code_normalization_preserves_ascii_case(raw: str, expected: str) -> None:
    assert wiki.normalize_code(raw) == expected


def test_no_exceptions_for_changed_wiki_codes_or_names() -> None:
    _, items = wiki.parse_snapshot(_snapshot())
    changes = {
        '大巡': {'code': 'BG'},
        '防战': {'code': 'CBG'},
        '调谐': {'code': 'NotDef'},
        '导战': {'full_name': '新全称'},
    }
    modified = [replace(item, **changes.get(item.label, {})) for item in items]
    assert set(wiki.differences(modified)) == {
        '缩写变化 大巡 CBG → BG',
        '缩写变化 防战 BG → CBG',
        '缩写变化 调谐 ? → NotDef',
        '全称变化 导战 反舰导弹战列舰 → 新全称',
    }
