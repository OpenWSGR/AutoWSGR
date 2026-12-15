# 决战与续打

[用户文档](README.md) · [任务与策略](tasks.md) · [常见问题](usage_quickstart.md#常见问题)

## 先试一轮

1. 自行登录游戏，确认决战章节、剩余磁盘、快修道具和船坞空间。
2. 在 [examples/decisive.py](../../examples/decisive.py) 中改用 `launch('local.yaml')`。示例实际设置了 3 轮，先改为 `decisive_rounds=1`。一轮包含三个小关。
3. 把 `level1`、`level2` 和 `flagship_priority` 换成自己的舰名。从仓库根目录运行 `uv run python examples/decisive.py`。

## 从配置文件读取舰队

若希望长期在 `local.yaml` 里维护决战配置，可添加下面的顶层段落，按实际情况替换舰名。

```yaml
decisive_battle:
  chapter: 6
  decisive_rounds: 1
  level1: [鲃鱼, U-1206, U-47, 射水鱼, U-96, U-1405]
  level2: [U-81, 大青花鱼]
  flagship_priority: [U-1405, U-47, U-96, U-1206]
  repair_level: 1
  use_quick_repair: true
  full_destroy: false
```

然后使用下面的脚本。原示例里显式传给 `DecisiveConfig` 的字段会覆盖 YAML。轮数由调用 `run_for_times` 时传入的参数决定。

```python
from autowsgr.ops import DecisiveController
from autowsgr.scheduler import launch

ctx = launch('local.yaml')
config = ctx.config.decisive_battle
if config is None:
    raise ValueError('请先填写 decisive_battle')
results = DecisiveController(ctx, config).run_for_times(config.decisive_rounds)
print([result.value for result in results])
```

| 设置 | 说明 |
| --- | --- |
| `chapter` | 取 1–6，默认 6。若其他章节还在挑战中，先在游戏内核对进度。 |
| `level1`、`level2` | 按顺序选择首选、备选舰船。首选建议至少填 6 艘。 |
| `flagship_priority` | 按列表顺序从当前编队中选择旗舰。 |
| `repair_level` | 1 为中破修（默认），2 为大破修。`use_quick_repair` 默认开启，可能消耗快修道具。 |
| `full_destroy` | 默认 `false`。船坞满时停止并报错，开启后会尝试自动解装。 |

## 中断后继续

再次运行前，先回到母港，确认脚本选中的章节与游戏里已有的进度一致。脚本会识别当前入口和小关，重新检查舰船库存与编队。**若入口显示“重置关卡”，脚本会尝试消耗磁盘重置。** 需要保留现场时先不要重跑。

- `chapter_clear` 表示整轮通关，才会开始下一轮。`leave` 表示暂离。`stopped` 表示收到停止请求，`error` 表示异常。后两种结果都不能用来判断当前节点已完成。
- 若报错涉及战备舰队、库存或编队校验，先对照游戏中的舰名与位置，检查画面遮挡、滚动文字和改名。必要时[配置舰名纠错和别名](usage_quickstart.md#舰名纠错和别名)。
- 不确定进度时，保留日志中的章节、小关、节点和报错信息，确认后再继续。

详见 [配置定义](../../autowsgr/infra/config.py)、[配置合并](../../autowsgr/ops/decisive/base.py)、[入口与编队处理](../../autowsgr/ops/decisive/handlers.py) 和 [轮次控制](../../autowsgr/ops/decisive/controller.py)。
