# 战斗计划与节点规则

## 选择计划

先按[离线预览](../SKILL.md#先离线核对)检查用户的配置与目标计划，确认章节、舰队、资源、是否允许换船、快修、重启和[满仓处理](operations.md#船坞满时)。只写计划时不运行游戏。新计划放在用户自己的目录，例如 `myplans/normal_fight/单点练级.yaml`，在个人配置顶层指定 `plan_root: ./myplans`。

[计划加载](../../../../autowsgr/ops/normal_fight.py)先查传入的绝对路径或当前工作目录的相对路径，再依次查 `plan_root/normal_fight/`、[内置常规计划](../../../../autowsgr/data/plan/normal_fight)、`plan_root/event/`、[内置活动计划](../../../../autowsgr/data/plan/event)。无扩展名会尝试补全 `.yaml`。同名时优先使用已核实的完整路径。日常自动传入 `plan_root`，单独调用时显式传入。

| 请求 | 选择与核实 |
| --- | --- |
| 练级、打捞 | [normal_fight.py](../../../../examples/normal_fight.py) 默认第 3 舰队跑 10 次 [9-2速刷胖次](../../../../autowsgr/data/plan/normal_fight/9-2速刷胖次.yaml)。不要把示例次数当作用户次数。 |
| 周常 | [week.py](../../../../examples/week.py) 使用第 2 舰队、章节号拼接计划名，目标为达标一次。内置 1–10 章。[第 1 章](../../../../autowsgr/data/plan/normal_fight/1周常.yaml) 要 B 点至少 S 胜，[第 10 章](../../../../autowsgr/data/plan/normal_fight/10周常.yaml) 要 O 点至少 B 胜。确认名单与剩余章节。 |
| 活动 | 先核对活动标识、难度、地图和入口。示例 [E1 炸鱼](../../../../autowsgr/data/plan/event/E1炸鱼.yaml) 的 `event: "20260930"` 指「最强之舟」，`chapter: E` 简单、`H` 困难。多入口地图才使用 `map: 1a` 或 `1b`。[event_fight.py](../../../../examples/event_fight.py) 默认第 2 舰队执行 5 次 H5A 夜战。活动不匹配时不要套用往期计划。 |

## 区分尝试与达标

- **只试一次或最多 N 次**用 `run_normal_fight_from_yaml`，按尝试次数限制。首次用一次。普通出击会自动补给，按配置修理。以下为已授权单次出击的示例，替换计划、实例配置和舰队号。游戏内有额外资源限制时先核对能否满足。
- **要求达标**才用 `from autowsgr.scheduler import run_yaml_plan`，同样传入配置中的 `plan_root`。它与[日常调度](daily.md)都会按条件重试。未经过目标点或评级不足时可能反复重打。用户同时规定最多尝试次数时，按次调用下方入口，每场核对结果，到上限或达标就停。
- 结束时检查 `result.flag`、`result.node_count` 和 `result.fight_results`。返回列表可含未达标场次。发生未处理满仓、手动修理请求、无法判定进度或异常时停止，别追加出击。`run_yaml_plan` 结束会设置 `ctx.stop_event`。

```python
from autowsgr.ops import run_normal_fight_from_yaml
from autowsgr.scheduler import launch

ctx = launch('local.yaml')
try:
    results = run_normal_fight_from_yaml(
        ctx, '9-2速刷胖次', times=1, fleet_id=3, plan_root=ctx.config.plan_root
    )
    for result in results:
        print(result.flag, result.node_count, result.fight_results)
finally:
    ctx.ctrl.disconnect()
```

## 按位置设置备选舰船

用户要求不换船时，确认预览中 `fleet_source` 为 `none`，并且调用方没有指定换船规则。仅覆盖 `fleet_id` 仍可能按计划改编队。固定编队可在计划顶层写 `fleet: [明斯克, 萤火虫, 伏尔塔, 吹雪]`。需要备选或等级限制时，改用下面的 `fleet_presets`，按实际出战顺序填全所需位置。示例给一号位设置了两艘 10–99 级的潜艇，含两个端点。

```yaml
fleet_presets:
  - name: 潜艇队
    ships:
      - name: U-47
        ship_type: [ss]
        min_level: 10
        max_level: 99
        candidates:
          - {name: U-96, ship_type: [ss], min_level: 10, max_level: 99}
      - U-1206
      - 鲃鱼
      - 射水鱼
      - U-1405
      - U-81
```

备选写成对象时要单独填写限制。未从调用方指定编队时，[计划解析](../../../../autowsgr/combat/fleet.py)优先选用第一套预设，再考虑 `fleet`。多套预设不会自动轮换。

第 1 舰队可以换船，但必须保留至少一艘。如果第 2 舰队要调走第 1 舰队唯一的船，可先给第 1 舰队补一艘不在目标名单里的船，或为第 2 舰队的对应位置指定可用备选。未经授权不要改动其他舰队。

指定了名单或选船规则时，常规战和活动战会在补给、修理后检查每个目标槽位，包括只写了备选的位置。若重新检测后仍有目标槽位未确认有船，本次不会出征。按报错的舰队号和槽位核对准备页，不要删掉缺船的位置继续执行。

## 给不同节点设置规则

下例是完整的 `单点练级.yaml`，在 1-1 的 A 点遇潜艇用单横阵，打完就回港。

```yaml
chapter: 1
map: 1
fleet_id: 3
repair_mode: 2
selected_nodes: [A]
node_defaults:
  formation: 2
  night: false
  proceed: true
  proceed_stop: [1, 2, 2, 2, 2, 2]
node_args:
  A:
    enemy_rules:
      - ["SS > 0", 5]
    proceed: false
```

- `selected_nodes` 限定允许作战的节点，空列表不限制。每个节点继承 `node_defaults`，同名字段以 `node_args` 为准，列表会整体替换。
- `fleet_id` 默认是 1，调用时指定的舰队号优先。`fight_condition` 选择战况，默认 4（瞄准）。
- `formation` 依次为 1 单纵、2 复纵（默认）、3 轮型、4 梯形、5 单横。`night` 默认为 `false`。
- `repair_mode` 决定出击前何时修理，1 表示中破及以上，2 表示大破（默认）。[出击准备](../../../../autowsgr/ops/normal_fight.py)会取列表里的最小值用于全队，建议直接填一个数。
- `proceed_stop` 决定战后何时回港，阈值含义相同。可填一个数，也可按 1–6 号位填六个值，[逐个位置判定](../../../../autowsgr/combat/actions.py)。
- 上例的 `proceed_stop` 表示旗舰中破或其他船大破就回港。A 点另设了 `proceed: false`，因此无论破损程度都会回港。

## 索敌和迂回

以下字段可放在 `node_defaults` 或单个节点下。索敌成功时先判断 `enemy_formation_rules` 中的敌方阵型，再判断 `enemy_rules` 中的舰种数量。每组从上到下取第一条匹配规则。

```yaml
enemy_formation_rules:
  - [单纵阵, retreat]
enemy_rules:
  - ["(BB >= 2) and (CV > 0)", retreat]
  - ["CL + DD >= 3", 4]
  - ["SS > 0", 5]
```

- 条件支持 `==`、`!=`、`>`、`>=`、`<`、`<=`，可用 `+` 求和、`and` 同时判断。要表达“或”，请分为多条规则。补给舰用 `AP`，大巡用 `CBG`，导战用 `BBG`，防战用 `BG`。防战尚无敌舰图像模板，不能依赖它触发战斗规则。升级旧计划前请查阅[舰种迁移表](../../../../docs/developer/vessel-types.md#迁移现有配置)。
- 动作可填 `retreat`（撤退）、`detour`（迂回）或阵型编号。规则要求迂回但该点不能迂回时会报错。只想在有按钮时尝试迂回，可用 `detour: true`。
- 索敌失败可指定 `formation_when_spot_enemy_fails`。若启用 `SL_when_spot_enemy_fails`，索敌失败时优先中断本场。`SL_when_detour_fails` 默认为 `true`，`SL_when_enter_fight` 默认为 `false`。
- 规则触发 SL 时，[战斗引擎](../../../../autowsgr/combat/engine.py)会尝试重启游戏。此处[重启](../../../../autowsgr/ops/startup.py)默认使用官服包名，渠道服先核对重启目标，无法保证正确时停止。

## 次数和战果

在 `node_args` 的目标节点加 `grade: S`，至少 S 胜才计数。由低到高为 D、C、B、A、S、SS。写进 `node_defaults` 时，`node_args` 里显式列出的节点会继承，除非单独覆盖。以预览里的 `grades` 为准。

日常调度和 `run_yaml_plan` 要求所有配置了 `grade` 的节点都达标。未经过目标点或评级不足时可能反复重打。没有评级要求时，SL 也会计数。调试时使用限制尝试次数的入口。

返回列表包含未达标场次。查看每场的 `result.flag`、`result.node_count` 和 `result.fight_results` 核对[战斗结果](../../../../autowsgr/combat/history.py)，不要用列表长度判断达标次数。

## 战役与演习

在[单次调用](operations.md#只执行所选动作)的 `try` 内替换操作。执行后核对每场 flag，报告实际挑战数。

- [战役](../../../../autowsgr/ops/campaign.py)用 `ops.CampaignRunner(ctx, campaign_name='困难航母', times=1).run()`。战役名为简单或困难加航母、潜艇、驱逐、巡洋、战列之一。核对 `daily_automation.auto_set_support`，开启时即使单次运行也可能启动支援。
- [演习](../../../../autowsgr/ops/exercise.py)只挑战一位对手时，从 `autowsgr.ops.exercise` 导入 `ExerciseOnceRunner`，调用 `ExerciseOnceRunner(ctx, fleet_id=1).run()`，无可用对手返回 `SKIP_FIGHT`。只有明确要挑战全部可用对手时才用 `ops.ExerciseRunner(ctx, fleet_id=1).run()`。
- 演习会跳过已有挑战结果的对手。指定对手时用 `run_exercise(ctx, fleet_id=1, rival=2)`（同模块，按需替换编号 1–5），返回空列表表示未挑战，不会改打其他人。单次调度遇到对手无响应且没有开战时返回 `ACTION_FAILED`，按[日常演习](daily.md#日常演习)核对重试。

核对[计划解析](../../../../autowsgr/combat/plan.py)、[索敌规则](../../../../autowsgr/combat/rules.py)、[节点处理](../../../../autowsgr/combat/handlers.py)与[次数判断](../../../../autowsgr/scheduler/triggers.py)。
