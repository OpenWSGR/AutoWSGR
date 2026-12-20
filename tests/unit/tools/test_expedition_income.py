"""离线测试远征收益、编成限制和多队选择。"""

from __future__ import annotations

import json
import math
import re
import sys
from itertools import product
from pathlib import Path

import pytest
from pydantic import ValidationError

import expedition_income as income
from autowsgr.types import ShipType


_EXAMPLE = Path(income.__file__).resolve().parents[1] / 'references/example.json'
_ROUTES = {r.key: r for r in income.default_routes()}


def _plan(**values: object) -> income.Plan:
    data = {'unlocked': 10, 'minutes': 480, **values}
    return income.Plan.model_validate_json(json.dumps(data))


def _chosen(plan: income.Plan) -> dict[str, str]:
    return {o.slot: o.route.key for o in income.recommend(plan, income.candidates(plan))}


def test_routes() -> None:
    known = {f'{c}-{n}' for c in range(1, 10) for n in range(1, 5)} | {'10-1'}
    assert known <= _ROUTES.keys()
    assert len(_ROUTES) == len(income.default_routes())
    for r in income.default_routes():
        assert sum(r.required.values()) <= r.size <= 6
        assert sum(r.base) > 0
    assert _ROUTES['7-4'].flagship == 12
    assert _ROUTES['9-4'].base == (450, 0, 550, 20)
    assert _ROUTES['10-1'] == income.Route(
        '10-1',
        360,
        (120, 0, 600, 400),
        100,
        6,
        {ShipType.BB: 1, ShipType.DD: 1},
    )


@pytest.mark.parametrize(
    ('minutes', 'interval', 'cycle', 'runs'),
    [
        (14, None, 15, 0),
        (480, None, 480, 1),
        (15, 15, 15, 1),
        (19, 10, 20, 0),
        (40, 10, 20, 2),
        (59, 10, 20, 2),
        (1440, 15, 15, 96),
    ],
)
def test_collection_window(minutes: int, interval: int | None, cycle: int, runs: int) -> None:
    plan = _plan(minutes=minutes, interval=interval, unlocked=['1-1'], fleets={'5': {'great': 0}})
    (option,) = income.candidates(plan)['5']
    assert (option.cycle, option.runs, option.gain) == (cycle, runs, (0, 30 * runs, 0, 0))
    assert bool(_chosen(plan)) is bool(runs)


def test_balance_tracks_actual_stock() -> None:
    for stock in (None, [0] * 4, [100] * 4):
        assert _plan(stock=stock).weights() == (1, 1, 1, 1)
    assert _plan(stock=[100, 99, 100, 100]).weights() == pytest.approx((1, 1.2, 1, 1))
    data = {
        'unlocked': ['1-3', '2-2'],
        'minutes': 60,
        'interval': 15,
        'fleets': {'5': {'great': 0}},
    }
    low = [1000, 1000, 1000, 0]
    assert _chosen(_plan(**data, stock=low)) == {'5': '2-2'}
    assert _chosen(_plan(**data, stock=low, balance=0)) == {'5': '1-3'}
    assert _chosen(_plan(**data, stock=[1000] * 4)) == {'5': '1-3'}


@pytest.mark.parametrize(
    ('interval', 'balance', 'expected'),
    [
        (None, 4, (1050, 630, 315, 577.5)),
        (30, 4, (819, 504, 819, 945.4)),
        (30, 0, (1743, 1806, 504, 0)),
    ],
)
def test_guide_examples(interval: int | None, balance: int, expected: tuple[float, ...]) -> None:
    doc = _EXAMPLE.with_name('calculation.md').read_text(encoding='utf-8')
    (example,) = re.findall(r'```json\n(.*?)\n```', doc, re.DOTALL)
    plan = _plan(**json.loads(example), interval=interval, balance=balance)
    picks = income.recommend(plan, income.candidates(plan))
    assert income.credited(plan, picks) == pytest.approx(expected)


def test_busy_slots_and_map_filter() -> None:
    busy = {'5': '1-2', '7': '1-3'}
    plan = _plan(unlocked=1, busy=busy)
    assert list(income.candidates(plan)) == ['6', '8']
    assert [r.key for r in plan.routes()] == ['1-1', '1-4']
    assert set(_chosen(plan).values()) == {'1-1', '1-4'}
    assert not _chosen(_plan(busy={**busy, '6': '3-1', '8': '3-2'}))
    assert not _chosen(_plan(fleets={}))


def test_joint_choice_reserves_only_suitable_map_for_second_fleet() -> None:
    fleets = {
        '5': {'ships': [['驱逐', 5]] * 4, 'great': 0},
        '6': {'ships': [['轻巡', 1]] * 2, 'great': 0},
    }
    # 两队各自首选 1-1。把它留给 6 队才能兼收 1-4。
    plan = _plan(unlocked=['1-1', '1-4'], minutes=60, interval=15, fleets=fleets)
    assert _chosen(plan) == {'5': '1-4', '6': '1-1'}
    only = _plan(unlocked=['1-1'], fleets={'5': {'great': 0}, '6': {'great': 1}})
    assert _chosen(only) == {'6': '1-1'}


def test_flagship_size_and_types() -> None:
    ships = [['重巡', 80], ['轻巡', 100], ['轻巡', 1], *([['驱逐', 1]] * 3)]
    fleets = {
        '5': {'ships': ships},
        '6': {'ships': ships[:-1]},
        '7': {'ships': [['重巡', 79], *ships[1:]]},
        '8': {'ships': [*ships[:2], ['重巡', 80], *ships[3:]]},
    }
    rows = income.candidates(_plan(unlocked=['8-3'], fleets=fleets))
    assert [slot for slot, row in rows.items() if row] == ['5']


def test_separate_rounding_and_three_bonus_categories() -> None:
    fleet = {
        'ships': [[kind, 100] for kind in ('轻巡', '航母', '驱逐', '驱逐', '防战', '补给')],
        'skills': {'天龙': 3, '贝亚恩': 3},
        'equipment': ['C-1', '喷火战斗机（酒桶）'],
    }
    plan = _plan(
        unlocked=['2-1'], fleets={'5': fleet}, engineering={'驱逐': 5, '防战': 10, '潜艇': 5}
    )
    (option,) = income.candidates(plan)['5']
    assert option.rate == pytest.approx(0.77)
    # 驱逐只计一次，潜艇不在队。大成功的弹先把 175 * 1.5 进到 263，再乘 1.15 的三次方。
    assert option.normal == (228, 266, 30, 30)
    assert option.great == (342, 399, 45, 45)
    assert option.single[1] == pytest.approx(266 + (399 - 266) * 0.77)


def test_rate_override_event_and_limit() -> None:
    fleet = {
        'ships': [['轻巡', 110], ['轻巡', 110], ['航母', 110]],
        'skills': {'龙田': 3, 'CNT巡洋舰': 3, '贝亚恩': 3},
    }
    plan = _plan(
        unlocked=['1-1'],
        event=True,
        fleets={
            '5': fleet,
            '6': {**fleet, 'great': 0},
            '7': {**fleet, 'ships': fleet['ships'] * 2},
        },
    )
    options = income.candidates(plan)
    assert options['5'][0].rate == pytest.approx(0.77)
    assert options['6'][0].rate == 0
    assert options['6'][0].normal[1] == 32
    assert options['7'][0].rate == 1


def test_high_stock_without_verified_hard_caps_still_earns_resources() -> None:
    plan = _plan(unlocked=['2-1'], stock=[200_000] * 4, fleets={'5': {'great': 0}})
    picks = income.recommend(plan, income.candidates(plan))
    assert income.credited(plan, picks) == (150, 175, 20, 20)


def test_shared_caps_consider_random_outcomes_and_existing_overflow() -> None:
    plan = _plan(
        unlocked=['1-1', '1-2'],
        stock=[0, 10, 0, 0],
        hard_caps=[None, 80, None, None],
        fleets={'5': {'great': 0.5}, '6': {'great': 0.5}},
    )
    options = income.candidates(plan)
    picks = income.recommend(plan, options)
    # 两次普通概率 1/4 得 60 弹，其余 3/4 只能入库 70。
    assert income.credited(plan, picks) == pytest.approx((0, 67.5, 37.5, 0))
    full = _plan(unlocked=['1-1'], stock=[0, 100, 0, 0], hard_caps=[None, 80, None, None])
    assert not _chosen(full)
    assert income.credited(full, picks)[1] == 0


def test_search_agrees_with_exhaustive_assignments() -> None:
    plan = _plan(
        unlocked=2,
        stock=[75, 140, 10, 35],
        hard_caps=[240, 280, 135, 200],
        interval=20,
        minutes=160,
        fleets={'5': {'great': 0.1}, '6': {'great': 0.4}, '7': {'great': 0.8}},
    )
    rows = income.candidates(plan)

    def score(picks: tuple[income.Option, ...]) -> float:
        return math.sumprod(plan.weights(), income.credited(plan, picks))

    expected = max(
        score(picks)
        for combo in product(*([None, *row] for row in rows.values()))
        if (picks := tuple(o for o in combo if o))
        and len({o.route.key for o in picks}) == len(picks)
    )
    assert score(income.recommend(plan, rows)) == pytest.approx(expected)


@pytest.mark.parametrize(
    'bad',
    [
        {'unlocked': max(int(k.split('-')[0]) for k in _ROUTES) + 1},
        {'unlocked': ['0-1']},
        {'minutes': -1},
        {'interval': 0},
        {'stock': [0, 1, -1, 1]},
        {'hard_caps': [1, 2, 3, 4]},
        {'balance': -1},
        {'busy': {'5': '2-1', '6': '2-1'}},
        {'busy': {'5': '1-1'}, 'fleets': {'5': {}}},
        {'fleets': {'1': {}}},
        {'fleets': {'5': {'great': 1.1}}},
        {'engineering': {'轻巡': 6}},
        {'fleets': {'5': {'ships': [['驱逐', 70]], 'skills': {'天龙': 3}}}},
        {'fleets': {'5': {'ships': [['轻巡', 80]], 'skills': {'天龙': True}}}},
        {'fleets': {'5': {'ships': [['轻巡', 80]] * 2, 'skills': {'龙田': 3, '天龙': 3}}}},
        {'fleets': {'5': {'equipment': ['C-1']}}},
        {'intervel': 5},
    ],
)
def test_bad_inputs(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _plan(**bad)


def test_cli_example_and_pending_requirements(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, 'argv', ['expedition_income.py', str(_EXAMPLE), '--all'])
    income.main()
    output = capsys.readouterr().out
    assert '★ 6 队 1-1' in output
    assert '★ 7 队 10-1' in output
    assert '717.6/4542.48/3602.4/2402.4' in output
    assert '11264.880' in output
    income.report(_plan(unlocked=['8-3'], fleets={'7': {}}), show_all=False)
    assert '待核 旗舰≥80、至少6舰、1艘重巡、2艘轻巡' in capsys.readouterr().out
