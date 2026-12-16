# 日常操作与满仓处理

[用户文档](README.md) · [日常调度配置](tasks.md#日常调度) · [决战](usage_decisive.md)

## 自动安排日常

按[快速入门](usage_quickstart.md)准备 `local.yaml`。运行 `uv run python examples/auto_daily.py --config local.yaml` 前，逐项检查 `daily_automation`。下表按调度优先级从高到低排列，**这些开关默认都开启**。

| 开关 | 行为与注意事项 |
| --- | --- |
| `auto_expedition` | 收取并重新派遣已经安排的远征。用 `--expedition-interval 600` 设置检查间隔，单位为秒。 |
| `auto_gain_bonus` | 按远征检查周期尝试领取任务奖励。 |
| `auto_battle` | 按 `battle_type` 选择战役，默认困难潜艇。需要自动开启支援时再设置 `auto_set_support: true`。 |
| `auto_exercise` | 按 `exercise_fleet_id` 指定演习舰队。 |
| `auto_normal_fight` | 执行 `normal_fight_tasks`。列表默认为空。有限次数的计划先执行，无限计划随后轮换。 |
| `auto_bath_repair` | 在战斗任务空闲时派修，可用 `bath_repair_blacklist` 排除指定舰名。无限出击可能使派修一直等候。 |

跨日会重置日常计数。需要重启时先核对实际进度，尤其是限次计划。旧版 `TaskRunner` 的轮换练级配置不能直接放进日常任务表。要限制等级或设置替补，见[按位置设置备选舰船](usage_combat.md#按位置设置备选舰船)。

## 单独执行一次

以下示例只收取任务奖励。存为仓库根目录下的 `collect_once.py`，核对配置并自行登录到母港后运行 `uv run python collect_once.py`。
`launch` 返回的 `ctx` 是 [GameContext](../../autowsgr/context/game_context.py)，下列操作都需要它。

```python
from autowsgr import ops
from autowsgr.scheduler import launch

ctx = launch('local.yaml')
print(ops.collect_rewards(ctx))
```

要换成其他操作，请替换最后一行。各调用会实际操作游戏。

| 操作 | 调用 |
| --- | --- |
| 识别当前页面 | `ops.identify_current_page(ctx)`，未识别时返回 `None` |
| 返回母港 | `ops.goto_page(ctx, '主页面')` |
| 收取并重新派遣远征 | `ops.collect_expedition(ctx)` |
| 食堂做菜 | `ops.cook(ctx, position=1, force_cook=False)`，菜谱为 1–3，默认不替换生效中的菜 |
| 浴室全部修理 | `ops.repair_in_bath(ctx)`，会点击“全部修理” |
| 收取舰船或装备 | `ops.collect_built_ships(ctx, build_type='ship', allow_fast_build=False)`，收装备时改为 `'equipment'` |

[建造操作](../../autowsgr/ops/build.py)分为收取和新建。`allow_fast_build=True` 可能消耗快建道具。
`ops.build_ship(ctx, build_type='ship')` 会先收取再启动一次建造，队列满时会报错。
当前未实现自动调整资源滑块，即使传入 `recipe` 也会使用默认配方。请先确认资源设置。

## 满仓时会发生什么

**解装和强化都会消耗舰船。请先锁定需要保留的舰船。** 在 `local.yaml` 顶层明确设置 `dock_full_mode`，控制常规战和活动战的满仓处理。

| 值 | 行为 |
| --- | --- |
| `0` | 不自动处理。推荐首次使用。 |
| `1` | 尝试解装。 |
| `2` | 尝试用舰船作为素材进行强化。 |
| `3` | 先尝试强化，再尝试解装。强化消耗了素材也会进入解装步骤。 |

未设该项时，会回退到默认开启的 `dock_full_destroy`。满仓且无法继续时，日常调度停止派发常规战，需清理船坞后重启。
决战单独使用 `decisive_battle.full_destroy`，默认关闭。

### 自动解装范围

常规战、活动和决战一旦触发自动解装，都读取 `local.yaml` 顶层的 `destroy_ship_work_mode`。默认 `all` 不筛选舰种。只想解装指定舰种时，设为 `destroy_only` 并填非空的 `destroy_ship_types`，例如 `[驱逐, 重巡]`。请使用中文舰种名。

**`destroy_only` 配空列表或省略 `destroy_ship_types` 仍会全选。** `keep_only` 则保留列表内的舰种，解装其余舰种。自动解装前默认卸下装备（`remove_equipment_mode: true`）。要关闭常规战和活动的自动解装，请用 `dock_full_mode: 0`，不要靠清空列表关闭。

**升级后，防战也参与舰种筛选。** 旧版 `keep_only` 总会跳过防战。要继续保留防战，请在启动前把 `防战` 加入 `destroy_ship_types`。游戏没有名为「其他」的舰种筛选按钮，`destroy_only` 和 `keep_only` 列表中含有 `其他` 时会在连接设备前报错。

### 解装字段校验

YAML 顶层的 `destroy_ship_*` 字段只有 `destroy_ship_work_mode` 和 `destroy_ship_types`。如果误写成 `destroy_ship_type: [驱逐]`，加载配置时会提示改正。卸下装备的配置键是 `remove_equipment_mode`。

手动调用 `POST /api/destroy` 时，请求体只接受 `ship_types` 和 `remove_equipment`，例如 `{"ship_types": ["驱逐"], "remove_equipment": true}`。误写为 `ship_type`，或传入 `DD`、`其他` 等无法筛选的值，会返回 HTTP 422，且不会操作设备。**省略 `ship_types`、传 `null` 或传 `[]` 都表示全选。**

详见 [日常调度](../../autowsgr/scheduler/daily_plan.py)、[满仓处理](../../autowsgr/ops/normal_fight.py)、[解装](../../autowsgr/ops/destroy.py) 和 [强化](../../autowsgr/ops/intensify.py)。
