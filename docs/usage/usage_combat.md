# 战斗计划与节点规则

[用户文档](README.md) · [运行脚本](tasks.md#出击计划) · [决战](usage_decisive.md)

## 选择计划

从仓库根目录运行。日常脚本会读取配置中的 `plan_root`，单次脚本要把目录传给 `run_yaml_plan`，也可直接传 YAML 路径。

```python
from autowsgr.scheduler import launch, run_yaml_plan

ctx = launch('local.yaml')
results = run_yaml_plan(ctx, '9-2速刷胖次', times=1, fleet_id=3, plan_root='./myplans')
print([result.flag for result in results])
```

找不到计划或加载了同名文件时，按以下顺序排查。

1. 先找传入的绝对路径或相对于**当前工作目录**的路径。Windows 路径可以写成 `D:/plans/练级.yaml`。
2. 以计划名查找时，先查 `plan_root/normal_fight/`，再查[内置常规计划](../../autowsgr/data/plan/normal_fight)。
3. 常规计划没有命中，再查 `plan_root/event/` 和[内置活动计划](../../autowsgr/data/plan/event)。各处均会尝试补全 `.yaml`。

未指定 `plan_root` 时跳过自定义目录。活动计划要核对活动标识、难度和地图。以 [E1 炸鱼](../../autowsgr/data/plan/event/E1炸鱼.yaml) 为例，`event: "20260930"` 对应「最强之舟」，`chapter: E` 为简单，`map: 1` 为第 1 图。困难用 `chapter: H`。只有确实提供多个入口的活动地图才用 `map: 1a` 或 `map: 1b`。旧版按日期导入的活动类已不适用。

## 按位置设置备选舰船

固定编队可在计划顶层写 `fleet: [明斯克, 萤火虫, 伏尔塔, 吹雪]`。需要备选或等级限制时，改用下面的 `fleet_presets`，按实际出战顺序填全所需位置。示例给一号位设置了两艘 10–99 级的潜艇，含两个端点。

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

备选写成对象时要单独填写限制。未从调用方指定编队时，[计划解析](../../autowsgr/combat/fleet.py)优先选用第一套预设，再考虑 `fleet`。多套预设不会自动轮换。

## 给不同节点设置规则

以下示例让 1-1 的 A 点使用单横阵对付潜艇，打完回港。运行前先在游戏里检查舰队。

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
- `repair_mode` 决定出击前何时修理，1 表示中破及以上，2 表示大破（默认）。[出击准备](../../autowsgr/ops/normal_fight.py)会取列表里的最小值用于全队，建议直接填一个数。
- `proceed_stop` 决定战后何时回港，阈值含义相同。可填一个数，也可按 1–6 号位填六个值，[逐个位置判定](../../autowsgr/combat/actions.py)。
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

- 条件支持 `==`、`!=`、`>`、`>=`、`<`、`<=`，可用 `+` 求和、`and` 同时判断。要表达“或”，请分为多条规则。补给舰用 `AP`，大巡用 `CBG`，导战用 `BBG`，防战用 `BG`。防战尚无敌舰图像模板，不能依赖它触发战斗规则。升级旧计划前请查阅[舰种迁移表](../developer/vessel-types.md#迁移现有配置)。
- 动作可填 `retreat`（撤退）、`detour`（迂回）或阵型编号。规则要求迂回但该点不能迂回时会报错。只想在有按钮时尝试迂回，可用 `detour: true`。
- 索敌失败可指定 `formation_when_spot_enemy_fails`。若启用 `SL_when_spot_enemy_fails`，索敌失败时优先中断本场。`SL_when_detour_fails` 默认为 `true`，`SL_when_enter_fight` 默认为 `false`。
- 规则触发 SL 时，[战斗引擎](../../autowsgr/combat/engine.py)会尝试重启游戏。此处[重启](../../autowsgr/ops/startup.py)默认使用官服包名，小米和应用宝用户请留意重启目标。

## 次数和战果

在 `node_args` 的目标节点加 `grade: S`，至少 S 胜才计数。由低到高为 D、C、B、A、S、SS。若写进 `node_defaults`，列出的节点都会继承这个要求。

日常调度和 `run_yaml_plan` 要求所有配置了 `grade` 的节点都达标。未经过目标点或评级不足时可能反复重打。没有评级要求时，SL 也会计数。调试时先去掉评级要求并限制次数。

返回列表包含未达标场次。查看每场的 `result.flag`、`result.node_count` 和 `result.fight_results` 核对[战斗结果](../../autowsgr/combat/history.py)，不要用列表长度判断达标次数。

## 战役与演习

- [战役](../../examples/campaign.py)用 `CampaignRunner(ctx, campaign_name='困难航母', times=1).run()`。战役名由简单或困难加航母、潜艇、驱逐、巡洋、战列之一组成。日常调度用 `battle_type` 指定。
- [演习](../../examples/exercise.py)用 `ExerciseRunner(ctx, fleet_id=1).run()`，会依次挑战识别为可用的对手。

代码入口有 [计划解析](../../autowsgr/combat/plan.py)、[索敌规则](../../autowsgr/combat/rules.py)、[节点处理](../../autowsgr/combat/handlers.py) 和 [次数判断](../../autowsgr/scheduler/triggers.py)。
