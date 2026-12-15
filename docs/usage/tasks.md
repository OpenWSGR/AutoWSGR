# 任务与策略

[用户文档](README.md) · [快速入门](usage_quickstart.md)

下面的命令都在仓库根目录运行。**只有日常脚本使用这里的 `--config local.yaml`**。
运行其他示例前，先将脚本中的 `launch(...)` 改为 `launch('local.yaml')`，或单独配置它读取的文件。
先核对舰队、资源和次数，再启动脚本。

## 日常调度

将 [首次运行配置](usage_quickstart.md) 中的整个 `daily_automation` 段替换为下面的内容，
再运行 `uv run python examples/auto_daily.py --config local.yaml`。
此例用第 3 舰队执行一次 9-2 计划，同时收远征和任务奖励。

```yaml
daily_automation:
  auto_expedition: true
  auto_gain_bonus: true
  auto_bath_repair: false
  auto_battle: false
  auto_exercise: false
  auto_normal_fight: true
  stop_max_ship: true
  normal_fight_tasks:
    - name: 9-2速刷胖次
      fleet_id: 3
      times: 1
```

- 每个任务写一组计划名、舰队号和目标次数。先按列表顺序完成有次数的计划，再轮流执行省略 `times` 的无限计划。无限出击可能让低优先级的浴室修理一直等候。
- `stop_max_ship` 在脚本统计的当日掉船数达到 500 时停止继续派发常规战。还可设置 `stop_max_loot` 或 `quick_repair_limit`。这些限制不等于退出日常脚本，其他任务仍可运行，跨日重置。要退出请按 Ctrl+C。
- 要自动打战役或演习，分别打开 `auto_battle` 或 `auto_exercise`，并核对 `battle_type` 和 `exercise_fleet_id`。调度规则见 [日常计划](../../autowsgr/scheduler/daily_plan.py) 和 [触发器](../../autowsgr/scheduler/triggers.py)。

## 出击计划

| 用途 | 命令 | 运行前检查 |
| --- | --- | --- |
| 常规练级或打捞 | `uv run python examples/normal_fight.py` | 默认第 3 舰队跑 10 次「9-2速刷胖次」，首次把 `times` 改为 1。 |
| 周常 | `uv run python examples/week.py 1` | 参数 1 对应 [1周常](../../autowsgr/data/plan/normal_fight/1周常.yaml)。脚本默认读当前目录的 `./usersettings.full.yaml`，请先改路径，并核对计划内的舰名。 |
| 活动 | `uv run python examples/event_fight.py` | 默认第 2 舰队跑 5 次。内置 [H5A夜战](../../autowsgr/data/plan/event/H5A夜战.yaml) 属于 20260930 活动，先确认活动和地图匹配。 |

计划名对应 [常规](../../autowsgr/data/plan/normal_fight) 或 [活动](../../autowsgr/data/plan/event) 目录下的 YAML 文件名，可省略扩展名。活动也能直接加入日常的 `normal_fight_tasks`。找不到对应活动时，不要套用往期地图。

### 自定义计划

例如要在 1-1 的 A 点打完就回港，在根目录创建 `myplans/normal_fight/单点练级.yaml`：

```yaml
chapter: 1
map: 1
selected_nodes: [A]
node_defaults:
  formation: 2
  night: false
  proceed: false
```

在 `local.yaml` 顶层加上 `plan_root: ./myplans`，将日常任务中的 `name` 改成 `单点练级`。
日常脚本优先查自定义目录。单独调用 `run_yaml_plan` 时也可以直接传计划文件路径。

- `chapter` 和 `map` 指定章节和地图。活动用 `E`（简单）或 `H`（困难）作章节，多入口地图可写 `1a`、`1b`。
- `selected_nodes` 是允许战斗的节点。用 `node_defaults` 统一设置阵型、夜战和是否前进，用 `node_args` 按节点覆盖。例如在上例末尾追加以下内容，让 A 点打夜战且至少取得 S 胜才计数。**未达标会重打**，目标次数不一定等于实际出击次数。

```yaml
node_args:
  A:
    night: true
    grade: S
```

需要按敌方阵容决定迂回或撤退，可参考 [9-2 的 enemy_rules](../../autowsgr/data/plan/normal_fight/9-2速刷胖次.yaml)。
二次开发可沿着 [启动与连接](../../autowsgr/scheduler/launcher.py) → [计划调度](../../autowsgr/scheduler/plan_runner.py) → [常规战执行](../../autowsgr/ops/normal_fight.py) 阅读代码。

## 其他战斗

- **决战**：修改 [decisive.py](../../examples/decisive.py) 中直接创建的 `DecisiveConfig`。选择章节 `chapter`（1–6），按自己的舰名填写首选 `level1`、备选 `level2` 和旗舰顺序 `flagship_priority`。示例实际设置了 3 轮，试跑请改为 `decisive_rounds=1`，再执行 `uv run python examples/decisive.py`。使用快修时 `repair_level=1` 为中破修，`2` 为大破修。
- **战役**：在 [campaign.py](../../examples/campaign.py) 修改 `campaign_name` 和 `times`，运行 `uv run python examples/campaign.py`。
- **演习**：在 [exercise.py](../../examples/exercise.py) 修改 `fleet_id`，运行 `uv run python examples/exercise.py`。

## 非战斗操作

[expedition.py](../../examples/expedition.py) 每隔 `check_time` 分钟收远征和任务奖励，默认也会尝试浴室修理。只想收取时将 `enable_bath_repair` 改为 `False`，再执行 `uv run python examples/expedition.py`。

也可将以下代码保存到仓库根目录，用 `uv run python 文件名.py` 单次执行：

```python
from autowsgr.ops import collect_built_ships, cook
from autowsgr.scheduler import launch

ctx = launch('local.yaml')
collect_built_ships(ctx, build_type='ship', allow_fast_build=False)
cook(ctx, position=1, force_cook=False)
```

只保留需要的操作。收装备时将 `ship` 改为 `equipment`。另行调用 [build_ship](../../autowsgr/ops/build.py) 会开始新建造，目前不能自动调整资源滑块。做菜位置为 1–3，已有菜生效时默认不强制重做。
