"""离线估算远征油弹钢铝，按当前库存为可用队选择不重复的路线。"""

from __future__ import annotations

import argparse
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cache
from operator import add
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeFloat,
    NonNegativeInt,
    PositiveInt,
    PrivateAttr,
    ValidationInfo,
    model_validator,
)

from autowsgr.types import ShipType
from expedition_routes import RULES, Route, Stock, assemble, snapshot, workbook


if TYPE_CHECKING:
    from collections.abc import Sequence


type Slot = Literal['5', '6', '7', '8']
type Skill = Literal['天龙', '龙田', '贝亚恩', 'CNT巡洋舰']
type Equipment = Literal['C-1', 'PZL M-15', '喷火战斗机（酒桶）', 'CH-37通用直升机']
_EQUIPMENT = {'C-1': 5, 'PZL M-15': 5, '喷火战斗机（酒桶）': 10, 'CH-37通用直升机': 10}
_TECH = {
    **dict.fromkeys(
        ('驱逐', '防驱', '潜艇', '炮潜', '补给', '重炮', '轻母', '轻巡', '航巡', '航战', '大巡'), 5
    ),
    **dict.fromkeys(('导潜', '导巡', '防巡', '防战'), 10),
}
_SLOTS: tuple[Slot, ...] = ('5', '6', '7', '8')


@cache
def default_routes() -> list[Route]:
    return assemble(snapshot())


class _Input(BaseModel):
    model_config = ConfigDict(
        extra='forbid', strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class Fleet(_Input):
    # 第一艘为旗舰。省略编成时只给出带条件的候选。
    ships: (
        Annotated[tuple[tuple[ShipType, PositiveInt], ...], Field(min_length=1, max_length=6)]
        | None
    ) = None
    great: Annotated[float, Field(ge=0, le=1)] | None = None
    skills: dict[Skill, Annotated[int, Field(ge=1, le=3)]] = {}
    equipment: tuple[Equipment, ...] = ()

    @model_validator(mode='after')
    def check_skills(self) -> Self:
        if not self.ships:
            if self.skills or self.equipment:
                raise ValueError('请先提供携带技能或装备的编队')
            return self
        kinds = [kind for kind, _ in self.ships]
        if ShipType.OTHER in kinds:
            raise ValueError('请填实际玩家舰种')
        leaders = self.skills.keys() & {'天龙', '龙田'}
        if len(leaders) > 1 or (leaders and kinds[0] != ShipType.CL):
            raise ValueError('天龙、龙田只计轻巡旗舰本人的技能')
        if kinds.count(ShipType.CL) < len(leaders) + ('CNT巡洋舰' in self.skills):
            raise ValueError('技能船所需轻巡数量不足')
        if '贝亚恩' in self.skills and ShipType.CV not in kinds:
            raise ValueError('贝亚恩需要航母在队')
        return self

    def accepts(self, route: Route) -> bool:
        if self.ships is None:
            return True
        counts = Counter(kind for kind, _ in self.ships)
        return (
            len(self.ships) >= route.size
            and self.ships[0][1] >= route.flagship
            and all(counts[kind] >= n for kind, n in route.required.items())
        )


class Plan(_Input):
    _table: list[Route] = PrivateAttr()
    unlocked: PositiveInt | tuple[str, ...]
    minutes: PositiveInt
    interval: PositiveInt | None = None
    stock: Stock | None = None
    hard_caps: tuple[
        NonNegativeInt | None, NonNegativeInt | None, NonNegativeInt | None, NonNegativeInt | None
    ] = (None, None, None, None)
    balance: NonNegativeFloat = 4
    busy: dict[Slot, str] = {}
    fleets: dict[Slot, Fleet] | None = None
    event: bool = False
    engineering: dict[ShipType, NonNegativeInt] = {}

    @model_validator(mode='after')
    def check_plan(self, info: ValidationInfo) -> Self:
        self._table = default_routes() if info.context is None else info.context
        keys = {route.key for route in self._table}
        if isinstance(self.unlocked, int):
            if self.unlocked > max(int(k.split('-')[0]) for k in keys):
                raise ValueError('开放章节超出数据表')
        elif not self.unlocked or not set(self.unlocked) <= keys:
            raise ValueError('请给出已开放的有效地图编号')
        if set(self.busy.values()) - keys or len(set(self.busy.values())) != len(self.busy):
            raise ValueError('在途地图未知或重复')
        if self.fleets and self.busy.keys() & self.fleets.keys():
            raise ValueError('在途队不能同时列为空闲队')
        if self.stock is None and any(cap is not None for cap in self.hard_caps):
            raise ValueError('计算硬上限需要当前库存')
        for kind, value in self.engineering.items():
            if value > _TECH.get(kind.value, -1):
                raise ValueError(f'{kind.value} 的工程局远征加成无效')
        return self

    def weights(self) -> tuple[float, ...]:
        stock = self.stock or (0, 0, 0, 0)
        high = max(stock)
        scale = max(1, high - min(stock), high * 0.2)
        return tuple(1 + self.balance * (high - s) / scale for s in stock)

    def room(self) -> tuple[float, ...]:
        stock = self.stock or (0, 0, 0, 0)
        return tuple(
            math.inf if cap is None else max(0, cap - s)
            for cap, s in zip(self.hard_caps, stock, strict=True)
        )

    def routes(self) -> list[Route]:
        return [
            r
            for r in self._table
            if r.key not in self.busy.values()
            and (
                int(r.key.split('-')[0]) <= self.unlocked
                if isinstance(self.unlocked, int)
                else r.key in self.unlocked
            )
        ]


def bonuses(plan: Plan, fleet: Fleet) -> tuple[float, int]:
    """大成功率可直接指定。三类增益保留整数百分数乘积，结算时才取整。"""
    skills = fleet.skills
    bearn = (0, 3, 5, 7)[skills.get('贝亚恩', 0)]
    resource = (0, 4, 6, 8)[skills.get('天龙', 0)] + bearn
    gear = sum(_EQUIPMENT[item] for item in fleet.equipment)
    ships = fleet.ships or ()
    tech = sum(plan.engineering.get(kind, 0) for kind in {kind for kind, _ in ships})
    rate = fleet.great
    if rate is None:
        chance = (0, 4, 6, 8)[skills.get('龙田', 0)] + 3 * skills.get('CNT巡洋舰', 0) + bearn
        levels = sum(level for _, level in ships)
        rate = min(1.0, ((20 if plan.event else 10) * 10 + levels + chance * 10) / 1000)
    return rate, (100 + resource) * (100 + gear) * (100 + tech)


@dataclass(frozen=True)
class Option:
    slot: Slot
    route: Route
    cycle: int
    runs: int
    rate: float
    normal: tuple[int, ...]
    great: tuple[int, ...]
    single: tuple[float, ...]
    gain: tuple[float, ...]


def estimate(plan: Plan, slot: Slot, fleet: Fleet, route: Route) -> Option:
    rate, factor = bonuses(plan, fleet)
    # 没有周期检查时只在窗口末尾收一次。未到期不计收益。
    cycle = (
        max(plan.minutes, route.minutes)
        if plan.interval is None
        else ((route.minutes + plan.interval - 1) // plan.interval * plan.interval)
    )
    runs = plan.minutes // cycle
    normal = tuple(b * factor // 1_000_000 for b in route.base)
    great = tuple(((3 * b + 1) // 2) * factor // 1_000_000 for b in route.base)
    single = tuple(n + (g - n) * rate for n, g in zip(normal, great, strict=True))
    gain = tuple(runs * x for x in single)
    return Option(slot, route, cycle, runs, rate, normal, great, single, gain)


def _credited(picks: Sequence[Option], i: int, room: float) -> float:
    """按各队合计计算 E[min(收益, 剩余容量)]，不能先取期望再截断。"""
    if math.isinf(room) or room >= sum(o.great[i] * o.runs for o in picks):
        return sum(o.gain[i] for o in picks)
    left = int(room) - sum(o.normal[i] * o.runs for o in picks)
    if left <= 0:
        return room
    # 普通收益已扣除。逐轮累积还没满仓的概率，满仓分支没有剩余容量。
    free = {left: 1.0}
    for o in picks:
        extra = o.great[i] - o.normal[i]
        if not extra or not o.rate:
            continue
        for _ in range(o.runs):
            after: dict[int, float] = defaultdict(float)
            for space, prob in free.items():
                if o.rate < 1:
                    after[space] += prob * (1 - o.rate)
                if space > extra:
                    after[space - extra] += prob * o.rate
            free = after
    return room - math.fsum(space * prob for space, prob in free.items())


def credited(plan: Plan, picks: Sequence[Option]) -> tuple[float, ...]:
    return tuple(_credited(picks, i, room) for i, room in enumerate(plan.room()))


def candidates(plan: Plan) -> dict[Slot, list[Option]]:
    fleets = plan.fleets
    if fleets is None:
        fleets = {slot: Fleet() for slot in _SLOTS if slot not in plan.busy}
    return {
        slot: [estimate(plan, slot, fleet, r) for r in plan.routes() if fleet.accepts(r)]
        for slot, fleet in sorted(fleets.items())
    }


def recommend(plan: Plan, options: dict[Slot, list[Option]]) -> tuple[Option, ...]:
    """最多四队联合选图。每队单独最优分之和是上界，可安全跳过较差组合。"""
    weights = plan.weights()
    room = plan.room()
    ceiling = math.sumprod(weights, room)

    def bound(gain: tuple[float, ...]) -> float:
        # 先求期望再截断仅作上界，可能胜出的方案才计算真实的入库期望。
        return math.sumprod(weights, map(min, room, gain))

    ranked = [
        sorted(((bound(o.gain), o) for o in row if o.runs), key=lambda pair: -pair[0])
        for row in options.values()
    ]
    best: tuple[Option, ...] = ()
    best_score = 0.0

    def search(index: int, picks: tuple[Option, ...], gain: tuple[float, ...]) -> None:
        nonlocal best, best_score
        upper = bound(gain)
        if upper > best_score:
            value = math.sumprod(weights, credited(plan, picks))
            if value > best_score:
                best, best_score = picks, value
        if index == len(ranked):
            return
        rest = sum(row[0][0] for row in ranked[index + 1 :] if row)
        for alone, option in ranked[index]:
            if best_score >= ceiling or upper + alone + rest <= best_score:
                return
            if any(o.route.key == option.route.key for o in picks):
                continue
            search(index + 1, (*picks, option), tuple(map(add, gain, option.gain)))
        # 让当前队留空可能让另一队跑同图获得更多。
        if upper + rest > best_score:
            search(index + 1, picks, gain)

    search(0, (), (0, 0, 0, 0))
    return best


def _vector(values: Sequence[float]) -> str:
    return '/'.join(f'{v:.3f}'.rstrip('0').rstrip('.') for v in values)


def report(plan: Plan, *, show_all: bool) -> None:
    options = candidates(plan)
    picks = recommend(plan, options)
    net = credited(plan, picks)
    gross = tuple(sum(o.gain[i] for o in picks) for i in range(4))
    mode = f'每 {plan.interval} 分钟检查并重派' if plan.interval else '结束时只收一次'
    print(f'离线估算（油/弹/钢/铝）  窗口 {plan.minutes} 分钟，{mode}')
    print(f'库存权重 {_vector(plan.weights())}，均衡系数 {plan.balance:g}。收取后按实际库存重算。')
    if plan.stock is None:
        print('未提供库存，按等权计算。')
    if all(cap is None for cap in plan.hard_caps):
        print('未设远征入库硬上限。面板容量只影响自然生产。')
    if plan.busy:
        print('在途占位，不计其收益', '、'.join(f'{s} 队 {k}' for s, k in plan.busy.items()))
    print('派遣前核对满补给和空闲状态。待核队只作假设比较，未计等级与工程局。')
    if any(o.route.key == '9-3' for o in picks):
        print('9-3 编队条件来自社区表，需复核国服准备页。')
    for key, fix in RULES.corrections.items():
        if any(o.route.key == key for o in picks):
            print(f'{key} 基础{fix.resource}原表为 {fix.expected}，取 {fix.value}。{fix.reason}。')
    if not picks:
        print('没有可增加入库量的组合，请核对空闲队、地图、编队、时长和上限。')
    for slot, row in options.items():
        unknown = plan.fleets is None or plan.fleets[slot].ships is None
        if not any(o.slot == slot for o in picks):
            print(f'{slot} 队未选用')
        for o in row:
            selected = o in picks
            if not (selected or show_all):
                continue
            r = o.route
            needed = '、'.join(f'{n}艘{k.value}' for k, n in r.required.items()) or '不限舰种'
            label = '待核' if unknown else '符合'
            print(
                f'{"★" if selected else "·"} {slot} 队 {r.key}  {label} 旗舰≥{r.flagship}、'
                f'至少{r.size}舰、{needed}  耗时{r.minutes}分 等待{o.cycle - r.minutes}分 '
                f'可收{o.runs}次  大成功率{o.rate:.2%}'
            )
            print(
                f'  基础 {_vector(r.base)}  普通 {_vector(o.normal)}  大成功 {_vector(o.great)}'
                f'  单次期望 {_vector(o.single)}  窗口期望 {_vector(o.gain)}'
            )
    print(f'★ 组合预计产出 {_vector(gross)}，共 {sum(gross):.3f}')
    if any(cap is not None for cap in plan.hard_caps):
        print('预计溢出', _vector([max(0, a - b) for a, b in zip(gross, net, strict=True)]))
    print(
        f'预计入库 {_vector(net)}，共 {sum(net):.3f}，加权得分 {math.sumprod(plan.weights(), net):.3f}'
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path, help='UTF-8 JSON 方案，- 表示标准输入')
    parser.add_argument('--workbook', type=Path, help='直接读取本地固定版本 xlsx 或首楼 ZIP')
    parser.add_argument('--all', action='store_true', help='同时列出各队通过编队筛选的全部可选图')
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.read() if str(args.plan) == '-' else args.plan.read_bytes()
        table = assemble(workbook(args.workbook)) if args.workbook else None
        plan = Plan.model_validate_json(data, context=table)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    report(plan, show_all=args.all)


if __name__ == '__main__':
    main()
