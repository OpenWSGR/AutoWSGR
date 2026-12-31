import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

import check_ship_metadata as check
import update_shipnames as names


def card(number: int, name: str, target: str = '胡德') -> str:
    link = f'<a href="/wiki/{target}" title="{target}">'
    return (
        '<td><table><tbody>'
        f'<tr><td>{link}<img src="https://0v0.zjsnrwiki.com/gameRes/M_NORMAL_WEBP/M_NORMAL_{number}.webp"/></a>'
        '<img src="https://www.zjsnrwiki.com/static/images/bc.webp" style="right:8%;top:0;width:30%"/></td></tr>'
        f'<tr><td><center><b>No. {number}</b></center></td></tr>'
        f'<tr><td><center><b>{link}{name}</a></b></center></td></tr>'
        '</tbody></table></td>'
    )


def page() -> str:
    body = (
        '<script>{"wgPageName":"舰娘图鉴","wgCurRevisionId":42,"wgRevisionId":42}</script>'
        '<div class="mw-parser-output"><big>目前游戏中已经实装共有2个普通图鉴、1个改造图鉴。</big>'
    )
    for heading, cards in [
        ('普通图鉴', card(1, '胡德') + card(2, '山城', '山城')),
        ('改造图鉴', card(1001, '信赖')),
        ('非图鉴船只', card(8007, '胡德')),
    ]:
        body += f'<div><h2 id="{heading}">{heading}</h2></div><p></p><table><tbody><tr>{cards}<td></td></tr></tbody></table>'
    return body + '</div>'


@pytest.fixture
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / 'shipnames.yaml'
    path.write_text(
        'No.1: # 注释\n  - "胡德"\n  - 旧名\nNo.8007:\n  - 胡德\nOther:\n  - 战例\n',
        encoding='utf-8',
    )
    monkeypatch.setattr(names, 'YAML_PATH', path)
    monkeypatch.setattr(names, '_MIN_COUNTS', (2, 1, 1))
    return path


def test_update_targets_repository_shipnames():
    assert Path(__file__).resolve().parents[3] / 'autowsgr/data/shipnames.yaml' == names.YAML_PATH


def test_reject_single_card_or_shrunken_page():
    for html in [card(1, '胡德'), page()]:
        with pytest.raises(ValueError, match=r'需要唯一|图鉴|No'):
            names.parse_roster(html)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        ('<b><a', '<strong><a'),
        ('>胡德</a>', '></a>'),
        ('No. 1', 'No. ?'),
        ('title="胡德"', 'title="扶桑" title="胡德"'),
        ('href="/wiki/胡德"', 'href="/wiki/扶桑" href="/wiki/胡德"'),
        ('</big>', '3个普通图鉴、2个改造图鉴</big>'),
        ('bc.webp', 'BC.webp'),
        ('right:8%', 'left:8%'),
        ('No. 1001', 'No. 1003'),
        ('No. 1</b>', 'No. 1</b><span>No. 2</span>'),
        ('<div><h2', '<div><div><h2'),
        (card(2, '山城', '山城'), card(1, '胡德')),
        (card(1001, '信赖'), card(1001, '信赖', '山城')),
        ('No. 2', 'No. 1'),
        ('No. 2', 'No. 3'),
        ('/wiki/山城', '/wiki/其他'),
        ('>山城</a>', '>别名</a>'),
        ('M_NORMAL_1.', 'M_NORMAL_3.'),
        ('改造图鉴"', '未知"'),
        ('2个普通', '1个普通'),
        ('<tr><td><center>', '<tr><td></td><td><center>'),
        ('>信赖</a>', '>信赖\nOther:</a>'),
        ('<td></td>', '<td>新布局</td>'),
    ],
)
@pytest.mark.usefixtures('library')
def test_bad_layout(old: str, new: str):
    with pytest.raises(ValueError, match=r'需要唯一|图鉴|No'):
        names.parse_roster(page().replace(old, new, 1))


@pytest.mark.usefixtures('library')
def test_opposite_missing_fields():
    html = page().replace('>胡德</a>', '></a>', 1).replace('No. 8007', '')
    with pytest.raises(ValueError, match=r'需要唯一|图鉴|No'):
        names.parse_roster(html)


def test_manual_records_and_aliases():
    current = {273: ['赛尔弗里吉', '塞尔弗里奇', '旧名'], 8007: ['提尔比茨']}
    roster = {
        273: ('赛尔弗里吉', '赛尔弗里吉', 'DD'),
        1273: ('塞尔弗里奇', '赛尔弗里吉', 'DD'),
        8007: ('改名', '改名', 'BC'),
        3: ('旧名', '旧名', 'BC'),
        4: ('提尔比茨', '提尔比茨', 'BC'),
    }
    candidate = names.candidate_names(current, roster)
    assert candidate[273] == current[273]
    assert candidate[1273] == ['赛尔弗里吉', '塞尔弗里奇']
    assert candidate[8007] == ['提尔比茨']
    assert names.conflicts(current, roster, candidate, set(), '') == {8007: '提尔比茨', 3: '旧名'}
    with pytest.raises(ValueError, match='8007'):
        names.candidate_names(current, {273: roster[273]})
    with pytest.raises(ValueError, match='短名'):
        names.candidate_names({}, {1: ('(备注)', '胡德', 'BC')})


def test_library_validation():
    with pytest.raises(ValueError, match='键重复'):
        names.read_names('No.1: [甲]\nNo.1: [乙]\nOther: [战例]\n')
    with pytest.raises(ValueError, match='空名'):
        names.read_names('No.1: []\nOther: [战例]\n')
    raw = 'No.1: # 甲\n  - 甲\nOther: [战例]\n'
    assert names.render(
        raw, {1: ['甲']}, {1: ('甲(1916)', '甲', 'BC')}, {1: ['甲']}
    ) == raw.replace('# 甲', '# 甲(1916)')
    with pytest.raises(ValueError, match='回读'):
        names.render(raw, {1: ['甲']}, {1: ('甲', '甲', 'BC')}, {1: ['乙']})


def test_preview_replay_and_backup(library: Path, monkeypatch: pytest.MonkeyPatch):
    original = library.read_bytes()
    snapshot = library.parent / 'snapshot'
    output = library.parent / 'candidate'
    backup = library.with_suffix('.yaml.old')
    monkeypatch.setattr(names, 'fetch_html', lambda *_: page().encode())
    assert names.main([]) == 1
    assert list(library.parent.iterdir()) == [library]
    assert names.main(['--save', str(snapshot)]) == 1
    assert names.main(['--save', str(snapshot)]) == 2
    monkeypatch.setattr(names, 'fetch_html', lambda *_: pytest.fail('offline'))
    offline = ['--input', str(snapshot)]
    assert names.main([*offline, '--dry-run']) == 1
    assert names.main([*offline, '--output', str(output)]) == 1
    for reserved in (library, output, backup):
        assert names.main([*offline, '--output', str(reserved)]) == 2
    backup.write_bytes(b'keep')
    assert names.main([*offline, '--write']) == 2
    assert backup.read_bytes() == b'keep'
    assert library.read_bytes() == original
    backup.unlink()
    assert names.main([*offline, '--write']) == 1
    assert names.main([*offline, '--write']) == 0
    assert backup.read_bytes() == original
    assert library.read_bytes() == output.read_bytes()
    assert names.read_names(library.read_bytes().decode())[0] == {
        1: ['胡德', '旧名'],
        2: ['山城'],
        1001: ['信赖'],
        8007: ['胡德'],
    }
    (snapshot / 'roster.txt').write_bytes(page().replace('42', '43').encode())
    assert names.main(offline) == 2
    with pytest.raises(ValueError, match='已变化'):
        names._replace(original, b'')
    assert library.read_bytes() == output.read_bytes()


def test_read_only_rejects_legacy_writes(library: Path):
    original = library.read_bytes()
    for args in [
        ['--dry-run', '--cache', str(library)],
        ['--dry-run', '--save', str(library)],
        ['--write'],
        ['--no-backup'],
    ]:
        with pytest.raises(SystemExit) as error:
            names.main(args)
        assert error.value.code == 2
    assert library.read_bytes() == original


def test_no_proxy_leak(
    library: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
):
    def fail(*_args, **_kwargs):
        raise requests.RequestException('private-proxy')

    monkeypatch.setattr(requests.Session, 'get', fail)
    assert names.main(['--proxy', 'private-proxy']) == 2
    output = capsys.readouterr()
    assert 'private-proxy' not in output.err + output.out
    assert list(library.parent.iterdir()) == [library]


def test_fetch_validation(monkeypatch: pytest.MonkeyPatch):
    response = requests.Response()
    response.status_code = 302
    monkeypatch.setattr(requests.Session, 'get', lambda *_a, **_kw: response)
    with pytest.raises(ValueError, match='请求失败'):
        names.fetch_html()
    response.status_code = 200
    monkeypatch.setattr(response, 'iter_content', lambda _: [b'ok'])
    assert names.fetch_html() == b'ok'
    monkeypatch.setattr(response, 'iter_content', lambda _: [bytes(65536)] * 129)
    with pytest.raises(ValueError, match='过大'):
        names.fetch_html()
    with pytest.raises(ValueError, match='修订'):
        names.snapshot(page().replace('42', '43', 1).encode(), None)


def test_conflict_never_writes(library: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(names, 'fetch_html', lambda *_: page().replace('山城', '旧名').encode())
    assert names.main(['--output', str(library.parent / 'candidate')]) == 1
    assert list(library.parent.iterdir()) == [library]


@pytest.fixture
def upstream(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setattr(names, 'fetch_html', lambda *_: page().encode())
    monkeypatch.setattr(check.time, 'sleep', Mock())
    monkeypatch.setattr(check.ship_metadata, 'fetch_sources', lambda: b'source-1')
    metadata = {
        'schema': 1,
        'ships': [
            [1, '胡德', 'BC', 1],
            [2, '山城', 'BC', 2],
            [1001, '信赖', 'BC', 1],
            [8007, '胡德', 'BC', None],
        ],
        'alias_candidates': {'1': '字'},
    }
    build = Mock(return_value=(json.dumps(metadata).encode() + b'\n', {'skins': 1}))
    monkeypatch.setattr(check.ship_metadata, 'build_metadata', build)
    monkeypatch.setattr(check, 'read_sources', lambda _: ({}, {'sources': {}}))
    return build


def test_weekly_replay_and_quiet_after_update(
    library: Path, upstream: Mock, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
):
    snapshot = library.parent / 'private'
    review = library.parent / 'review'
    original = library.read_bytes()
    assert check.main(['--save', str(snapshot), '--output', str(review)]) == 1
    first = capsys.readouterr().out
    assert first.startswith('candidate-')
    assert library.read_bytes() == original
    assert {p.name for p in review.iterdir()} == {'candidate.patch', 'report.json'}
    patch = (review / 'candidate.patch').read_text(encoding='utf-8')
    assert '--- /dev/null\n+++ b/autowsgr/data/ship_metadata.json' in patch
    assert '+++ b/autowsgr/data/shipnames.yaml' in patch
    report = json.loads((review / 'report.json').read_bytes())
    assert report['roster']['revision'] == 42
    assert report['additions'] == {'2': ['山城', '山城', 'BC'], '1001': ['信赖', '胡德', 'BC']}
    assert check.main(['--output', str(review)]) == 2
    upstream.return_value = upstream.return_value[0], {'skins': 2}
    monkeypatch.setattr(check.ship_metadata, 'fetch_sources', lambda: b'source-2')
    assert check.main([]) == 1
    assert capsys.readouterr().out == first
    monkeypatch.setattr(names, 'fetch_html', lambda: pytest.fail('offline'))
    monkeypatch.setattr(check.ship_metadata, 'fetch_sources', lambda: pytest.fail('offline'))
    offline = ['--input', str(snapshot)]
    transfer = library.parent / 'transfer'
    assert check.main([*offline, '--output', str(transfer), '--actions-base', 'f' * 40]) == 1
    assert capsys.readouterr().out == first
    pair = (transfer / 'pair.env').read_text(encoding='ascii')
    assert [line.split('=', 1)[0] for line in pair.splitlines()] == ['seal', 'names', 'metadata']
    assert (transfer / 'candidate.patch').read_bytes() == (review / 'candidate.patch').read_bytes()
    assert names.main([*offline, '--write']) == 1
    library.with_name('ship_metadata.json').write_bytes(upstream.return_value[0])
    capsys.readouterr()
    quiet = library.parent / 'quiet'
    assert check.main([*offline, '--output', str(quiet)]) == 0
    assert not quiet.exists()
    assert not capsys.readouterr().out
    (snapshot / 'sources.json').write_bytes(b'source-2')
    assert check.main(offline) == 2


def test_weekly_conflict_and_failure(library: Path, upstream: Mock, capsys: pytest.CaptureFixture):
    review = library.parent / 'review'
    upstream.side_effect = ValueError('secret')
    assert check.main(['--output', str(review)]) == 2
    assert not review.exists()
    upstream.side_effect = check.MetadataConflictError('::warning::secret')
    assert check.main(['--output', str(review), '--actions-base', 'a' * 40]) == 1
    assert [p.name for p in review.iterdir()] == ['report.json']
    assert json.loads((review / 'report.json').read_bytes())['status'] == 'conflict'
    output = capsys.readouterr()
    assert 'secret' not in output.out + output.err
    assert output.out.startswith('conflict-')
    library.write_bytes(library.read_bytes().replace('旧名'.encode(), '山城'.encode()))
    upstream.side_effect = ValueError('invalid sources')
    assert check.main([]) == 2
    upstream.side_effect = None
    assert check.main([]) == 1
    with pytest.raises(ValueError, match='换行'):
        check._diff(library, b'invalid')


def test_paired_catalog_requires_joint_patch(
    library: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
):
    snapshot = library.parent / 'snapshot'
    monkeypatch.setattr(names, 'fetch_html', lambda *_: page().encode())
    assert names.main(['--save', str(snapshot)]) == 1
    metadata = library.with_name('ship_metadata.json')
    metadata.write_bytes(b'keep')
    original = library.read_bytes()
    offline = ['--input', str(snapshot)]
    assert names.main([*offline, '--dry-run']) == 1
    assert names.main([*offline, '--write']) == 2
    assert 'check_ship_metadata.py' in capsys.readouterr().err
    assert library.read_bytes() == original
    assert metadata.read_bytes() == b'keep'
    assert not library.with_suffix('.yaml.old').exists()
    assert names.main([*offline, '--output', str(library.parent / 'candidate')]) == 1


def test_protected_destinations(library: Path, upstream: Mock):
    original = library.read_bytes()
    metadata = library.with_name('ship_metadata.json')
    for target in [
        library,
        metadata,
        library.with_suffix('.yaml.old'),
        metadata.with_suffix('.json.old'),
    ]:
        for action in ['--output', '--save']:
            assert names.main([action, str(target)]) == 2
            assert check.main([action, str(target)]) == 2
    assert not upstream.called
    assert list(library.parent.iterdir()) == [library]
    assert library.read_bytes() == original


@pytest.mark.parametrize(
    'field', ['"wgRevisionId":0', '"wgCurRevisionId":0', '"wgPageName":"其他"']
)
def test_duplicate_page_fields(field: str):
    with pytest.raises(ValueError, match='修订'):
        names.snapshot(page().replace('}</script>', ',' + field + '}</script>').encode(), None)


def test_base_target_and_reserved_names(library: Path, monkeypatch: pytest.MonkeyPatch):
    with pytest.raises(ValueError, match='基础卡链接重复'):
        names.parse_roster(page().replace('山城', '胡德'))
    assert names.parse_roster(page().replace('山城', '胡德(1916)'))[2] == (
        '胡德(1916)',
        '胡德(1916)',
        'BC',
    )
    monkeypatch.setattr(names, 'fetch_html', lambda *_: page().replace('山城', '战例').encode())
    assert names.main(['--output', str(library.parent / 'candidate')]) == 1
    assert list(library.parent.iterdir()) == [library]


@pytest.mark.skipif(sys.platform == 'win32', reason='Windows 创建目录链接可能需要特权')
def test_backup_aliases(library: Path):
    link = library.parent / 'alias'
    link.symlink_to(library.parent, target_is_directory=True)
    metadata = library.with_name('ship_metadata.json')
    metadata.symlink_to(library)
    with pytest.raises(ValueError, match='链接'):
        check._validate_existing(metadata, {})
    metadata.unlink()
    for path in [link / 'ShipNames.YAML.old', link / 'SHIP_METADATA.JSON']:
        for action in ['--save', '--output']:
            assert names.main([action, str(path)]) == 2
            assert check.main([action, str(path)]) == 2
        assert not path.exists()


@pytest.mark.parametrize(
    ('i', 'expected', 'other'),
    [
        (1001, '胡德', '胡德(任意内容)'),
        (360, '虎(轻巡洋舰)', '虎(驱逐舰)'),
        (638, '虎(驱逐舰)', '虎(轻巡洋舰)'),
        (183, '拉菲(DD-724)', '拉菲(DD-459)'),
        (1183, '拉菲(DD-724)', '拉菲(DD-459)'),
    ],
)
def test_reviewed_titles(i: int, expected: str, other: str):
    short = expected.split('(', maxsplit=1)[0]
    current = {i: [short]}
    label = short if i in {360, 638} else expected
    text = f'No.{i}: # {label}\n  - {short}\nOther: [战例]\n'
    assert not names.conflicts(current, {i: (expected, expected, 'DD')}, current, set(), text)
    assert names.conflicts(current, {i: (other, other, 'DD')}, current, set(), text) == {
        i: expected
    }


@pytest.mark.parametrize(
    'invalid',
    [
        '{"schema":2,"ships":[],"alias_candidates":{}}',
        '{"schema":2,"schema":1,"ships":[],"alias_candidates":{}}',
        '{"schema":1,"ships":[[]],"alias_candidates":{}}',
        '{"schema":1,"ships":[[1,"胡德","ZZ",1]],"alias_candidates":{}}',
        '{"schema":1,"ships":[],"alias_candidates":{}}',
        '{"schema":1,"ships":[[1,"胡德","BC",1],[8007,"胡德","BC",null]],"alias_candidates":{"1":" "}}',
    ],
)
def test_invalid_catalog_blocks_patch(library: Path, upstream: Mock, invalid: str):
    library.with_name('ship_metadata.json').write_bytes(invalid.encode())
    review = library.parent / 'review'
    assert check.main(['--output', str(review)]) == 2
    assert not review.exists()
    upstream.assert_not_called()
