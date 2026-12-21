# 单次操作与船坞

## 只执行所选动作

按[使用技能](../SKILL.md)核对配置、实例和授权。只看当前画面时使用入口中的 `ensure_game=False` 片段。下面的示例会实际进入游戏并尝试收取任务奖励一次。换任务时替换 `try` 中的操作，保留断开连接的清理步骤。

```python
from autowsgr import ops
from autowsgr.scheduler import launch

ctx = launch('local.yaml')
try:
    print(ops.collect_rewards(ctx))
finally:
    ctx.ctrl.disconnect()
```

| 用户目标 | 单次调用 | 核验与影响 |
| --- | --- | --- |
| 返回母港 | `ops.goto_page(ctx, '主页面')` | 用 `ops.identify_current_page(ctx)` 复查，`None` 代表未识别。 |
| 收任务奖励 | `ops.collect_rewards(ctx)` | 优先「全部领取」，否则尝试单条「领取奖励」。没有可领项或点击后列表无变化时返回 `False`。插画可能没有确认框。若弹窗未关闭或出现网络、异地登录提示，保留现场并报告异常。 |
| 收远征并重派 | `ops.collect_expedition(ctx)` | 判断是否实际收取。此接口会重新派遣，无法满足“只收不派”。 |
| 食堂做菜 | `ops.cook(ctx, position=1, force_cook=False)` | 按用户选的 1–3 号菜谱执行，默认保留正在生效的菜。 |
| 浴室全部修理 | `ops.repair_in_bath(ctx)` | 会点击“全部修理”。指定单舰时从 [repair](../../../../autowsgr/ops/repair.py) 导入 `repair_ship_by_name`，调用 `repair_ship_by_name(ctx, 舰名)`。`repair_one_available` 会尝试填满所有空闲槽。 |
| 收取建造或开发结果 | `ops.collect_built_ships(ctx, build_type='ship', allow_fast_build=False)` | 装备改用 `'equipment'`。返回收取数。开启快建可能消耗道具。 |
| 新建一次 | `ops.build_ship(ctx, build_type='ship')` | 会先收取再新建，队列满会报错。当前[资源滑块](../../../../autowsgr/ops/build.py)未实现，传 `recipe` 也会用默认配方。要求特定配方时暂停。 |

[expedition.py](../../../../examples/expedition.py) 按分钟循环，默认还会领奖和尝试浴室修理。单次请求不要直接运行。自编脚本复用同一 [GameContext](../../../../autowsgr/context/game_context.py)，旧 `start_script` 和 `Timer` 改用 [launch](../../../../autowsgr/scheduler/launcher.py)。[点击和滑动](../../../../autowsgr/emulator/controller/protocol.py)使用 0–1 相对坐标。[页面等待](../../../../autowsgr/ui/utils/navigation.py)中的 `wait_for_page(ctx.ctrl, checker)` 用于核实到达，`confirm_operation(ctx.ctrl)` 会点击确认，仅在识别到已授权的具体操作时使用。

## 船坞满时

**解装和强化会消耗舰船。** 用户只要求停刷或保留舰船时，把常规战和活动的顶层 `dock_full_mode` 设为 `0`，决战独立设置 `decisive_battle.full_destroy: false`。需要消耗舰船时先核实允许的范围、保护名单和锁定状态。

| `dock_full_mode` | [常规战和活动](../../../../autowsgr/ops/normal_fight.py)的实际行为 |
| --- | --- |
| `0` | 关闭自动处理。日常因满仓停止派发常规战后，清理船坞再重启该任务。 |
| `1` | 尝试自动解装。 |
| `2` | 尝试[自动强化](../../../../autowsgr/ops/intensify.py)。核对 `intensify` 下的目标、素材舰种、数量和保护名单。 |
| `3` | 先尝试强化，再尝试解装。强化已消耗素材也会继续尝试解装。 |

省略 `dock_full_mode` 时按旧字段 `dock_full_destroy` 回退，默认**开启解装**。满仓处理和舰种筛选是独立设置。

## 自动解装范围

[自动解装](../../../../autowsgr/ops/destroy.py)统一读取配置顶层的 `destroy_ship_work_mode` 与 `destroy_ship_types`，包括决战触发的解装。`remove_equipment_mode` 默认先卸下装备。

- `all` 不筛选。`destroy_only` 只解装列表内的舰种，必须核实非空中文舰种列表，例如 `[驱逐, 重巡]`。**省略或留空会全选**。关闭解装用上面的开关。
- `keep_only` 保留列表内舰种，解装其余。升级后防战也参与筛选，需保留时显式列出 `防战`。可选值见[舰种契约](../../../../docs/developer/vessel-types.md)。`其他` 没有对应筛选按钮，不能用于这两种列表。
- YAML 字段是复数 `destroy_ship_types`。直接调用 `POST /api/destroy` 时请求体改用 `{"ship_types": ["驱逐"], "remove_equipment": true}`。`ship_type`、`DD`、`其他` 等无效输入会返回 422。**省略 `ship_types`、传 `null` 或 `[]` 都是全选**。不要发请求来试验筛选。
