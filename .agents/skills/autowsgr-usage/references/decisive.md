# 决战与续打

## 确认入口和范围

一轮是三个小关。先核实章节、当前小关、进度、可用舰船、磁盘、快修和船坞余量。只问进度、要求保留现场或不允许重置时，优先读日志或按[只看画面](../SKILL.md#连接与执行)检查。**不要用启动控制器来探测进度**。遇到「重置关卡」入口时[控制器会尝试消耗磁盘重置](../../../../autowsgr/ops/decisive/handlers.py)。无法保证符合用户限制时不要启动。

## 配置一轮

将下列段落合并到已确认的个人配置。按用户实际舰名替换，预览生效值，核对 `chapter`（1–6）、`decisive_rounds`、首选和备选名单、旗舰优先顺序。

```yaml
decisive_battle:
  chapter: 6
  decisive_rounds: 1
  level1: [鲃鱼, U-1206, U-47, 射水鱼, U-96, U-1405]
  level2: [U-81, 大青花鱼]
  flagship_priority: [U-1405, U-47, U-96, U-1206]
  repair_level: 1
  use_quick_repair: false
  full_destroy: false
```

- 首选 `level1` 建议至少 6 艘。`repair_level` 为 1 时中破修，2 时大破修。默认 `use_quick_repair` 开启，示例显式关闭。`full_destroy` 默认关闭，船坞满时停止，开启会按[自动解装范围](operations.md#自动解装范围)消耗舰船。
- [decisive.py](../../../../examples/decisive.py) 实际设置了 3 轮，显式传给 `DecisiveConfig` 的字段会[覆盖 YAML](../../../../autowsgr/ops/decisive/base.py)。使用配置文件时按下例调用，实际轮数由 `run_for_times` 的实参决定。

## 执行和判断是否完成

仅在已授权进入决战、确认进度与入口后使用。重新进入前先核对当前游戏状态，避免离开未结算的奖励页。正常从母港发起时使用以下脚本。

```python
from autowsgr.ops import DecisiveController
from autowsgr.scheduler import launch

ctx = launch('local.yaml')
try:
    config = ctx.config.decisive_battle
    if config is None:
        raise ValueError('缺少 decisive_battle')
    results = DecisiveController(ctx, config).run_for_times(config.decisive_rounds)
    print([result.value for result in results])
finally:
    ctx.ctrl.disconnect()
```

只有 `chapter_clear` 表示整轮通关，[轮次控制器](../../../../autowsgr/ops/decisive/controller.py)才会进入下一轮。`leave` 表示暂离，`stopped` 表示收到停止请求，`error` 表示异常。保留日志中的章节、小关、节点与第一条异常，按已确认完成的轮数计算剩余目标。舰船库存或编队校验失败时先排查遮挡、滚动文字、改名和识别结果。不要用重试清空现场。
