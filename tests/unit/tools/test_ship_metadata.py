"""五个来源只作数据，构造最小图鉴、补丁、换装与同名反例。"""

from __future__ import annotations

import hashlib
import json
from unittest.mock import MagicMock

import pytest

import ship_metadata as meta
import ship_sources as sources
from check_vessel_types import FLEET_VESSEL_TYPES, EnemyOnlyType


# 合成消费模块只保留最小数据通路，也要求所有非映射文本逐字相符。
_CONSUMER = """local data1 = mw.loadData("模块:特殊数据/舰娘")
local ships = data1.ships
local p = {}
local typeName = {}
p['舰种名称'] = function(frame)
    local ship = ships[frame.args[1]]
    return typeName[ship.type]
end
return p"""


@pytest.fixture(autouse=True)
def _reviewed_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, '_CONSUMER_SHA256', hashlib.sha256(_CONSUMER.encode()).hexdigest())


def _snapshot(**edits: str) -> bytes:
    def table(group: tuple) -> str:
        rows = [f'| {v.full_name} || {v.value} || {v.code}' for v in group]
        return '! 全称 !! 二字简称 !! 字母缩写\n|-\n' + '\n|-\n'.join(rows) + '\n|}'

    raw = {'KP': 'CG', 'CG': 'CGAA', 'ASDG': 'DDG', 'AADG': 'DDGAA', 'BG': 'BBGAA'}
    pairs = ','.join(f"{raw.get(v.code, v.code)}='{v.full_name}'" for v in FLEET_VESSEL_TYPES)
    documents = {
        '舰船类型': (table(tuple(FLEET_VESSEL_TYPES)) + '\n' + table(tuple(EnemyOnlyType))).replace(
            'KP', '\u041a\u0420'
        ),
        '模块:舰娘': _CONSUMER.replace(
            'typeName = {}', 'typeName = {' + pairs + ", CF='航空巡洋舰',}"
        ),
        '模块:数据库/舰娘': """local ships = { }
local stats = { }
ships['甲(一)'] = {
    index=1, type='CG', country='日本', modLv=20
}
ships['甲(二)'] = {
    index=2, type='CGAA', country='中国'
}
ships['乙'] = {
    index=1001, type='BBGAA', country='中国'
}
ships['衣'] = {
    index='1_1', desc1='type=DD, fake'
}
stats['DD'] = {
    hp = { mean=10, stddev=0 }
}
ships['欧根亲王（圣诞节）'] = {
    index=8038, type='CA', country='德国'
}
return { ships=ships, stats=stats }""",
        '模块:特殊数据/舰娘': """local data = require("模块:数据库/舰娘")
local function patchShips(data, name, attribute, value)
    if data.ships[name] then
        data.ships[name][attribute] = value
    end
end
patchShips(data, '甲(一)', 'realType', '大巡')

patchShips(data, '衣', 'CV_cn', 1)
data.byIndex = { }
for name, ship in pairs(data.ships) do
    data.byIndex[ship.index] = name
end
return data""",
        '日系舰名对照表': """!编号!!日语舰名!!中文舰名
!中文舰级!!和谐舰名!!拼音!!和谐舰级
|-
|No. 1||甲||[[甲(一)|甲]]
|甲型||[[乙(和谐名)]]||yi||乙型
|}""",
    }
    pages = []
    for revision, (title, original) in enumerate(documents.items(), 1):
        content = original
        for old, new in edits.items():
            content = content.replace(old, new)
        model = 'Scribunto' if title.startswith('模块:') else 'wikitext'
        slot = {'content': content, 'contentmodel': model}
        pages.append({'title': title, 'revisions': [{'revid': revision, 'slots': {'main': slot}}]})
    return json.dumps({'batchcomplete': True, 'query': {'pages': pages}}).encode()


_ROSTER = {
    2: ('甲(二)', '甲(二)', 'CGAA'),
    1001: ('乙', '甲(一)', 'BBGAA'),
    1: ('甲(一)', '甲(一)', 'CG'),
}
_NAMES = {1: ['甲'], 2: ['甲'], 1001: ['乙']}


@pytest.fixture
def miniature_contract(monkeypatch: pytest.MonkeyPatch):
    # 正常生成的小型夹具只有一艘日本舰。
    monkeypatch.setattr(meta, '_MIN_ALIASES', 1)
    monkeypatch.setattr(meta, '_REQUIRED_ALIASES', {})


@pytest.mark.usefixtures('miniature_contract')
def test_offline_generation() -> None:
    data, report = meta.build_metadata(_ROSTER, {}, _NAMES, _snapshot())
    assert json.loads(data) == {
        'schema': 1,
        'ships': [[1, '甲', 'KP', 1], [2, '甲', 'CG', 2], [1001, '乙', 'BG', 1]],
        'alias_candidates': {'1': '乙'},
    }
    assert report['aliases'][0]['collisions'] == [1001]
    assert report['ambiguous'] == {'甲': [1, 2]}
    assert report['excluded'] == [8038]
    assert report['sources']['模块:舰娘']['revision'] == 2
    assert report['form_changes'] == [1001]
    updated = _snapshot(
        **{'1_1': '1_2', 'desc1': 'desc2', 'return { ships': '----\n\nreturn { ships'}
    )
    assert meta.build_metadata(_ROSTER, _NAMES, _NAMES, updated)[0] == data


@pytest.mark.parametrize(
    ('old', 'new', 'reason'),
    [
        ("CG='反舰导弹巡洋舰'", "CG='防空导弹巡洋舰'", '舰种代码'),
        ('导巡 ||', '防巡 ||', '舰种表'),
        ("type='CG'", "type='KP'", '未知数据库舰种'),
        ("type='CG'", "type='CF'", '未知数据库舰种'),
        ("type='CG'", "type='SSV'", '未知数据库舰种'),
        ("type='CG'", "type='CGAA'", '图标.*CG.*CGAA'),
        ('modLv=20', 'other=20', '改造依据'),
        ("'realType'", "'type'", '补丁目标'),
        ("'realType'", "'index'", '补丁目标'),
        ("'realType'", "'modLv'", '补丁目标'),
        ("'衣', 'CV_cn'", "'无', 'CV_cn'", '补丁目标'),
        ('[[甲(一)|甲]]', '[[甲(二)|甲]]', '日系舰名编号'),
        ('No. 1', 'No. 2', '日系舰名编号'),
        ('No. 1', 'N0. 1', '日系舰名编号'),
        ("'中国'", "'日本'", '对照缺号'),
        ('index=2,', 'index=3,', '数据库缺少'),
        ('index=8038,', 'index=8039,', '未核对编号'),
        ("type='CGAA',", "type='CGAA', modLv=50,", '关系不一致'),
    ],
)
def test_report_conflicts(old: str, new: str, reason: str) -> None:
    with pytest.raises(sources.MetadataConflictError, match=reason):
        meta.build_metadata(_ROSTER, {}, _NAMES, _snapshot(**{old: new}))


@pytest.mark.parametrize(
    ('old', 'new', 'reason'),
    [
        ("CG='反舰导弹巡洋舰'", "CG='反舰导弹巡洋舰',CG='反舰导弹巡洋舰'", '字段重复'),
        ('模块:特殊数据/舰娘', '模块:数据库/舰娘', '来源变化'),
        ('字母缩写', '原码', '两表'),
        ("type='CG'", "type='DD',type='CG'", '字段重复'),
        ('index=1,', 'index=2,', '编号'),
        ('index=1,', "index='1',", '编号'),
        ('index=1,', 'index=func(),', '非字面量'),
        ("'1_1',", "'1_1',type='DD',", '换装'),
        ('No. 1', 'No. 1001', '日系舰名格式'),
        ('和谐舰名', '和谐舰级', '未识别'),
        ('|}', '|-', '日系舰名对照表不完整'),
        ("ships['乙']", "ships['甲(二)']", '重名'),
        ("ships['乙']", "ships.x = func()\nships['乙']", '未知语句'),
        ('hp = {', 'ships = {', '统计块'),
        ('local stats', 'local other', '声明变化'),
        ('return { ships', '-- return { ships', '返回结构'),
        ('return p', 'return {}', '来源变化'),
        (
            'return typeName',
            "if ship.type == 'CG' then return '防空导弹巡洋舰' end\n    return typeName",
            '来源变化',
        ),
        ("country='日本'", "nationality='日本'", '国籍'),
        ("country='日本'", 'country=1', '国籍'),
        ("'CV_cn', 1", "'country', 1", '补丁国籍'),
        ('modLv=20', "modLv='20'", '改造等级'),
        ('mean=10', 'mean=other()', '统计块'),
        ("type='CG'", "type='Elite'", '舰种格式'),
        ("type='CG'", "type=''", '舰种格式'),
        ("type='CG'", "other='DD'", '舰种格式'),
        ('||yi||', '||  ||', '日系舰名格式'),
        ('return { ships', 'return { alternate', '返回结构'),
        ('data.ships[name][attribute]', 'data.ships[name].type', '写入方式'),
        ('return data', 'return other', '索引构造'),
        ("'CV_cn', 1)", "'CV_cn', func())", '单行字面量'),
        ('||乙型\n|}', '||乙型', '不完整'),
    ],
)
def test_malformed_input_fails(old: str, new: str, reason: str) -> None:
    with pytest.raises(ValueError, match=reason) as error:
        meta.build_metadata(_ROSTER, {}, _NAMES, _snapshot(**{old: new}))
    assert not isinstance(error.value, sources.MetadataConflictError)


def test_do_not_guess_mod_or_overwrite_aliases() -> None:
    with pytest.raises(sources.MetadataConflictError, match='未审核的编号'):
        meta.build_metadata(
            {**_ROSTER, 8038: ('欧根亲王（圣诞节）', '欧根亲王', 'CA')},
            {},
            {**_NAMES, 8038: ['欧根亲王']},
            _snapshot(),
        )
    with pytest.raises(sources.MetadataConflictError, match='改造依据'):
        meta.build_metadata({**_ROSTER, 1001: ('乙', '甲(二)', 'BBGAA')}, {}, _NAMES, _snapshot())
    with pytest.raises(sources.MetadataConflictError, match='别名变化'):
        meta.build_metadata(_ROSTER, {1: ['甲', '曾用名']}, _NAMES, _snapshot())
    with pytest.raises(sources.MetadataConflictError, match='基础舰'):
        meta.build_metadata({**_ROSTER, 1: ('甲(一)', '甲(二)', 'CG')}, {}, _NAMES, _snapshot())
    with pytest.raises(sources.MetadataConflictError, match='本地舰名'):
        meta.build_metadata(_ROSTER, {}, {**_NAMES, 1: ['错']}, _snapshot())


@pytest.mark.usefixtures('miniature_contract')
def test_patch_order_repeats_and_country() -> None:
    patch = "patchShips(data, '甲(一)', 'country', '日本')"
    edits = {
        "country='日本'": "country='其他'",
        'data.byIndex =': f'{patch}\n{patch}\ndata.byIndex =',
    }
    names = {**_NAMES, 1: ['手工首名', '甲']}
    raw = _snapshot(**edits)
    data, report = meta.build_metadata(_ROSTER, names, names, raw)
    assert report['patches']['repeated'] == [['甲(一)', 'country']]
    assert json.loads(data)['ships'][0][1] == '手工首名'
    with pytest.raises(sources.MetadataConflictError, match='补丁冲突'):
        meta.build_metadata(
            _ROSTER,
            {},
            _NAMES,
            _snapshot(**{'data.byIndex =': edits['data.byIndex ='].replace('日本', '其他', 1)}),
        )


@pytest.mark.usefixtures('miniature_contract')
def test_special_and_unmodified_name() -> None:
    raw = _snapshot(
        **{
            "ships['乙']": "ships['甲(一)·改']",
            "type='CGAA'": "type='DDG'",
            "type='BBGAA'": "type='DDGAA'",
            "ships['衣']": "ships['特（儿童节）'] = {\n    index=8007, type='BB', country='中国'\n}\nships['衣']",
            '[[乙(和谐名)]]': '[[丙]]',
        }
    )
    roster = {
        **_ROSTER,
        2: ('甲(二)', '甲(二)', 'DDG'),
        1001: ('甲(一)', '甲(一)', 'DDGAA'),
        8007: ('特', '特', 'BB'),
    }
    names = {**_NAMES, 1001: ['甲'], 8007: ['特']}
    data, report = meta.build_metadata(roster, {}, names, raw)
    assert json.loads(data)['ships'][1:] == [
        [2, '甲', 'ASDG', 2],
        [1001, '甲', 'AADG', 1],
        [8007, '特', 'BB', None],
    ]
    assert report['aliases'][0]['status'] == '待核实'
    with pytest.raises(sources.MetadataConflictError, match='非图鉴'):
        meta.build_metadata({**roster, 8007: ('特', '错', 'BB')}, {}, names, raw)


def test_single_bounded_request(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = MagicMock()
    monkeypatch.setattr(sources.requests, 'Session', factory)
    session = factory.return_value.__enter__.return_value
    response = session.get.return_value.__enter__.return_value
    response.status_code = 200
    response.iter_content.return_value = [b'a', b'b']
    assert meta.fetch_sources() == b'ab'
    session.get.assert_called_once()
    assert session.trust_env is False
    assert not session.get.call_args.kwargs['allow_redirects']
    assert len(session.get.call_args.kwargs['params']['titles'].split('|')) == 5
    response.status_code = 302
    with pytest.raises(ValueError, match='状态'):
        meta.fetch_sources()
    response.status_code = 200
    monkeypatch.setattr(sources, '_LIMIT', 1)
    with pytest.raises(ValueError, match='过大'):
        meta.fetch_sources()
    with pytest.raises(ValueError, match='过大'):
        sources.read_sources(b'ab')


@pytest.mark.parametrize(
    'raw',
    [
        b'{}',
        b'{"a":1,"a":2}',
        b'{"batchcomplete":false}',
        b'{"batchcomplete":true,"query":{"pages":[]}}',
        _snapshot().replace(b'"revid": 1', b'"revid": true'),
        _snapshot().replace(b'"revid": 1', b'"revid": 2'),
        _snapshot().replace(b'Scribunto', b'wikitext'),
    ],
)
def test_invalid_envelope(raw: bytes) -> None:
    with pytest.raises(ValueError, match=r'快照|百科'):
        sources.read_sources(raw)


@pytest.mark.parametrize('icon', ['', 'cg', '\u041a\u0420', 'DD/'])
def test_bad_icon_precedes_local_conflict(icon: str) -> None:
    with pytest.raises(ValueError, match='图标格式') as error:
        meta.build_metadata(
            {**_ROSTER, 2: ('甲(二)', '甲(二)', icon)}, {1: ['旧名']}, _NAMES, _snapshot()
        )
    assert not isinstance(error.value, sources.MetadataConflictError)


@pytest.mark.parametrize(
    ('old', 'new'),
    [
        ('字母缩写', '?'),
        ('return p', 'return {}'),
        ('return { ships', '-- return { ships'),
        ("'CV_cn', 1)", "'CV_cn', func())"),
        ('||yi||', '||'),
    ],
)
def test_malformed_source_precedes_local_conflict(old: str, new: str) -> None:
    with pytest.raises(ValueError, match=r'两表|来源|返回|字面量|日系') as error:
        meta.build_metadata(_ROSTER, {1: ['旧名']}, _NAMES, _snapshot(**{old: new}))
    assert not isinstance(error.value, sources.MetadataConflictError)


@pytest.mark.parametrize('changed', [42, 73, 332, None])
def test_runtime_alias_contract(changed: int | None) -> None:
    # 其余为合成候选，确保非关键项可增长，不能因换字或缩量令整库失效。
    labels = {i: chr(0x5000 + i) for i in range(1, 118)} | {42: '豹', 73: '柿', 332: '鹰'}

    def generate() -> dict[int, str]:
        ships = {i: {'name': str(i), 'country': "'日本'"} for i in labels}
        rows: list[meta.AliasRow] = [
            (f'No. {i}', str(i), None, f'[[{v}]]', v) for i, v in labels.items()
        ]
        return meta._aliases(rows, ships, {}, {})

    assert generate() == labels
    del labels[1]
    assert generate() == labels
    if changed is None:
        del labels[2]
    else:
        labels[changed] = '檬'
    with pytest.raises(sources.MetadataConflictError, match='显示名候选'):
        generate()
