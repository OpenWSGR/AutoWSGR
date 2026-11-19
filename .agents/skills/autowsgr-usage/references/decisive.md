# 决战与续打

## 确认入口和范围

一轮是三个小关。先核实章节、当前小关、进度、可用舰船、磁盘、快修和船坞余量。只问进度、要求保留现场或不允许重置时，优先读日志或按[只看画面](../SKILL.md#连接与执行)检查。**不要用启动控制器来探测进度**。遇到「重置关卡」入口且允许重置时，[控制器会尝试消耗磁盘重置](../../../../autowsgr/ops/decisive/handlers.py)。无法保证符合用户限制时不要启动。

## 配置一轮

将下列段落合并到已确认的个人配置。按用户实际舰名替换，预览生效值，核对 `chapter`（1–6）、`decisive_rounds`、首选和备选名单、旗舰优先顺序。

```yaml
daily_automation: null
quick_repair_threshold_seconds: 180
bathroom_count: 2
decisive_battle:
  chapter: 6
  allow_reset: false
  decisive_rounds: 1
  level1: [鲃鱼, U-1206, U-47, 射水鱼, U-96, U-1405]
  level2: [U-81, 大青花鱼]
  flagship_priority: [U-1405, U-47, U-96, U-1206]
  repair_level: 1
  use_quick_repair: false
  full_destroy: false
```

- `allow_reset` 默认为 `true`。只续打时显式设为 `false`，遇到重置入口会停下，不能用这个选项限制其他游戏开销。船坞满时保留 `full_destroy: false` 会停止，开启会按[自动解装范围](operations.md#自动解装范围)消耗舰船。
- 首选 `level1` 建议至少 6 艘。开启按时长维修或禁用快修时，优先补齐不同的主备舰，再优先升级在队的舰船。`repair_level` 为 1 时中破修，2 时大破修。
- 顶层 `quick_repair_threshold_seconds` 默认为 `null`，直接按原快修策略处理。填非负整数时，短于阈值的舰船按名入浴，达到阈值的优先换健康候补。缺员时仅在 `use_quick_repair: true`（默认）下使用快修桶。若缺员且禁止用桶，会保留进度并报告需要手动修理。按实际浴位数填写 `bathroom_count`，复查时会重新核实舰名和伤情。
- 直接调用控制器时，已启用的远征、领奖、战役、演习等任务可在节点间或等维修时运行，常规出击暂停。只执行决战时设 `daily_automation: null`。

## 执行和判断是否完成

先确认已登录并停在母港或决战总览。以下[示例](../../../../examples/decisive.py)按个人配置执行指定轮数，跳过启动和日常任务。第一条只预览，第二条会实际执行。没有执行授权时只运行第一条。

```bash
uv run --no-sync python .agents/skills/autowsgr-usage/scripts/preview.py --config local.yaml
uv run --no-sync python examples/decisive.py --config local.yaml
```

只有 `chapter_clear` 表示整轮通关，[轮次控制器](../../../../autowsgr/ops/decisive/controller.py)才会进入下一轮。`leave` 表示暂离，`stopped` 表示收到停止请求，`error` 表示异常。保留日志中的章节、小关、节点与第一条异常，按已确认完成的轮数计算剩余目标。舰船库存或编队校验失败时先排查遮挡、滚动文字、改名和识别结果。不要用重试清空现场。
