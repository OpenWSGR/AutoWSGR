"""离线校验工作簿结构、路线更新和国服差异，不下载或执行附件。"""

from __future__ import annotations

import hashlib
import os
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

import expedition_income as income
import expedition_routes as routes


# 最小 OOXML 样本。表头、行序、工作表编号均与第 24 版不同，AD 和公式列不能参与计算。
_HEADER = ('章节', '油', '弹', '钢', '铝', '单次时长(时)', '旗舰等级')
_KEYS = ('9-4', '1-1', '10-1')
_STRINGS = (
    ''.join(f'<si><t>{name}</t></si>' for name in _HEADER)
    + '<si><r><t>I0</t></r><r><t>-1</t></r></si>'
)
_COLUMNS = ('A', 'B', 'C', 'D', 'E', 'F', 'AE')
_CELLS = ''.join(f'<c r="{c}7" t="s"><v>{i}</v></c>' for i, c in enumerate(_COLUMNS))
_SHEET = f"""<worksheet><sheetData>
<row r="7">{_CELLS}</row>
<row r="8">
  <c r="A8" t="inlineStr"><is><t>9-4</t></is></c>
  <c r="B8"><v>450</v></c><c r="C8"><v>0</v></c><c r="D8"><v>550</v></c>
  <c r="E8"><v>30</v></c><c r="F8"><v>4</v></c><c r="AE8"><v>100</v></c>
</row>
<row r="9">
  <c r="A9" t="inlineStr"><is><t>1-1</t></is></c>
  <c r="B9"><v>0</v></c><c r="C9"><v>31</v></c><c r="D9"><v>0</v></c>
  <c r="E9"><v>0</v></c><c r="F9"><v>0.25</v></c><c r="AE9"><v>1</v></c>
  <c r="O9"><f>1+1</f><v>9999</v></c><c r="AD9" t="inlineStr"><is><t>6战列</t></is></c>
</row>
<row r="10">
  <c r="A10" t="s"><v>7</v></c><c r="B10"><v>120</v></c>
  <c r="C10"><v>0</v></c><c r="D10"><v>600</v></c><c r="E10"><v>400</v></c>
  <c r="F10"><v>6</v></c><c r="AE10"><v>100</v></c>
</row></sheetData></worksheet>"""


def _book(sheet: str = _SHEET, strings: str = _STRINGS) -> bytes:
    data = BytesIO()
    with ZipFile(data, 'w') as z:
        z.writestr(
            'xl/workbook.xml',
            '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="远征加权排名" r:id="rId2"/></sheets></workbook>',
        )
        z.writestr(
            'xl/_rels/workbook.xml.rels',
            '<Relationships><Relationship Id="rId2" Target="worksheets/sheet3.xml"/></Relationships>',
        )
        z.writestr('xl/sharedStrings.xml', f'<sst>{strings}</sst>')
        z.writestr('xl/worksheets/sheet3.xml', sheet)
    return data.getvalue()


def test_snapshot_has_original_not_corrected_values() -> None:
    rows = routes.snapshot()
    guide = routes.SNAPSHOT.with_name('workbook.md').read_text(encoding='utf-8')
    assert routes.RULES.sha256 in guide
    assert rows['9-4'].base == (450, 0, 550, 30)
    assert routes.RULES.conditions['9-4'].name == '后勤整备任务'
    assert {r.key: r for r in routes.assemble(rows)}['9-4'].base == (450, 0, 550, 20)
    assert rows['9-4'].base[-1] == 30


def test_original_workbook() -> None:
    path = os.getenv('AUTOWSGR_EXPEDITION_SOURCE')
    if not path:
        pytest.skip('设置 AUTOWSGR_EXPEDITION_SOURCE 后核对本地原件')
    rows = routes.workbook(Path(path), review=True)
    assert routes._render(rows) == routes.SNAPSHOT.read_bytes()
    assert routes.assemble(rows) == income.default_routes()


@pytest.fixture
def source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / 'source.xlsx'
    content = _book()
    path.write_bytes(content)
    subset = {key: routes.RULES.conditions[key] for key in _KEYS}
    monkeypatch.setattr(routes.RULES, 'conditions', subset)
    monkeypatch.setattr(routes.RULES, 'sha256', hashlib.sha256(content).hexdigest())
    monkeypatch.setattr(routes, 'SNAPSHOT', tmp_path / 'routes.yaml')
    return path


def test_direct_zip_and_xlsx_without_snapshot(
    source: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    archive = source.with_suffix('.zip')
    with ZipFile(archive, 'w') as z:
        z.writestr('原件.xlsx', source.read_bytes())
    raw = routes.workbook(archive)
    assert raw == routes.workbook(source)
    assert raw['10-1'] == routes.Row((120, 0, 600, 400), 360, 100)
    assert raw['1-1'] == routes.Row((0, 31, 0, 0), 15, 1)
    assert not routes.SNAPSHOT.exists()
    plan = source.with_suffix('.json')
    plan.write_text(
        '{"minutes":15,"unlocked":["1-1"],"fleets":{"5":{"great":0}}}', encoding='utf-8'
    )
    monkeypatch.setattr(sys, 'argv', ['income', str(plan), '--workbook', str(archive)])
    income.main()
    output = capsys.readouterr().out
    assert '待核 旗舰≥1、至少2舰、不限舰种' in output
    assert '预计入库 0/31/0/0' in output
    assert not routes.SNAPSHOT.exists()


@pytest.mark.parametrize(
    ('before', 'after', 'error'),
    [
        ('<t>钢</t>', '<t>铝</t>', '表头'),
        ('单次时长(时)', '总时长(时)', '表头'),
        ('单次时长(时)', '单次时长(分)', '时长单位'),
        ('<t>1-1</t>', '<t>10-1</t>', '重复'),
        ('<t>1-1</t>', '<t>0-1</t>', '编号'),
        ('<v>7</v>', '<v>-1</v>', '共享字符串'),
        ('<c r="C9"><v>31</v></c>', '', '缺少源字段'),
        ('<v>31</v>', '<f>30+1</f><v>31</v>', '公式缓存'),
        ('<v>31</v>', '<v>-1</v>', '无效数值'),
        ('<v>31</v>', '<v>3.1</v>', '整数'),
        ('<v>0.25</v>', '<v>0.001</v>', '整数'),
        ('<v>0.25</v>', '<v>0</v>', '大于零'),
        ('<v>100</v>', '<v>NaN</v>', '无效数值'),
        ('r="C9"', 'r="B9"', '错位'),
        ('<worksheet>', '<!DOCTYPE worksheet><worksheet>', 'DTDForbidden'),
    ],
)
def test_reject_invalid_source(before: str, after: str, error: str) -> None:
    data = _book(_SHEET.replace(before, after), _STRINGS.replace(before, after))
    with pytest.raises(ValueError, match=error):
        routes.parse_workbook(data)


def test_compare_changes_and_write_only_pinned_version(
    source: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    old = routes.workbook(source)
    old['11-1'] = old.pop('10-1')
    old['1-1'] = routes.Row((0, 30, 0, 0), 15, 1)
    previous = routes._render(old)
    routes.SNAPSHOT.write_bytes(previous)
    monkeypatch.setattr(sys, 'argv', ['routes', str(source)])
    with pytest.raises(SystemExit):
        routes.main()
    assert routes.SNAPSHOT.read_bytes() == previous
    assert '离线表与原件不一致' in capsys.readouterr().err
    monkeypatch.setattr(sys, 'argv', ['routes', str(source), '--write'])
    routes.main()
    output = capsys.readouterr().out
    assert '新增 10-1' in output
    assert '删除 11-1' in output
    assert '改值 1-1 弹 30 → 31' in output
    assert '复核修正 9-4 铝 30 → 20' in output
    assert routes.snapshot() == routes.workbook(source)
    generated = routes.SNAPSHOT.read_bytes()
    source.write_bytes(_book(_SHEET.replace('<v>31</v>', '<v>32</v>')))
    with pytest.raises(SystemExit):
        routes.main()
    assert 'SHA-256' in capsys.readouterr().err
    assert routes.SNAPSHOT.read_bytes() == generated
    with pytest.raises(ValueError, match='SHA-256'):
        routes.workbook(source)


def test_snapshot_rejects_old_pin_and_duplicate_keys(source: Path) -> None:
    current = routes._render(routes.workbook(source))
    for bad in (
        current.replace(routes.RULES.sha256.encode(), b'0' * 64),
        current + current.splitlines(keepends=True)[-1],
    ):
        routes.SNAPSHOT.write_bytes(bad)
        with pytest.raises(ValueError, match='版本或格式'):
            routes.snapshot()


def test_stale_correction_never_masks_upstream_change(source: Path) -> None:
    source.write_bytes(_book(_SHEET.replace('<v>30</v>', '<v>20</v>')))
    with pytest.raises(ValueError, match=r'9-4 铝修正失效.*30.*20'):
        routes.workbook(source, review=True)


def test_require_matching_keys_not_fixed_row_count(source: Path) -> None:
    rows = routes.workbook(source)
    row = rows.pop('1-1')
    with pytest.raises(ValueError, match=r'原表缺图.*1-1'):
        routes.assemble(rows)
    rows['1-1'] = rows['11-1'] = row
    with pytest.raises(ValueError, match=r'缺编队条件.*11-1'):
        routes.assemble(rows)
    routes.RULES.conditions['11-1'] = routes.Condition('测试图', 2, {})
    assert routes.assemble(rows)[-1].key == '11-1'


def test_reject_ambiguous_zip(tmp_path: Path) -> None:
    archive = tmp_path / 'input.zip'
    with ZipFile(archive, 'w') as z:
        z.writestr('one.xlsx', b'')
        z.writestr('two.xlsx', b'')
    with pytest.raises(ValueError, match='只包含'):
        routes.workbook(archive)


def test_reject_invalid_or_oversized_input(source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source.write_bytes(b'not a workbook')
    with pytest.raises(ValueError, match='工作簿结构或压缩格式无效'):
        routes.workbook(source, review=True)
    monkeypatch.setattr(routes, '_LIMIT', 10)
    with pytest.raises(ValueError, match='过大'):
        routes.workbook(source, review=True)
