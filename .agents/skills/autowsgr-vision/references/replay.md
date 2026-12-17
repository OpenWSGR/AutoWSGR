# 离线回放和原始档案转换

先按内容区分[节点融合日志](../../../../autowsgr/combat/node_fusion/README.md#回放)与[原始观察档案](../../../../docs/architecture/decisive-archive.md)。两者都能离线检查，无需开启模拟器。保留原件，用已有私有目录下的新报告名，避免覆盖历史结果。

## 融合日志

[回放入口](../scripts/replay_node_fusion.py)接受明文和 gzip。替换日志路径，已有人工核实的标签才加 `--labels labels.json`。

```sh
uv run --no-sync python .agents/skills/autowsgr-vision/scripts/replay_node_fusion.py logs/node-fusion/sample.jsonl.gz --output summary.json
```

1. 检查版本、地图指纹 `metadata_verified`、`warnings`、`disabled` 和观测数。旧模型日志用相应提交及环境回放，保持输入不变。遇尾部截断如实报告可用范围，不忽略中段损坏。
2. 看 `online_comparison` 中的对照数和不一致事件，结合记录中的战斗模式、初始条件、敌情、节点和采样策略定位首次偏差。
3. `labels.json` 形如 `{"12":"C","28":"E"}`，键是从 0 开始的观测 `event_id`，值是人工核实的实际节点。只对有标签的观测报告 `labels` 中的准确率、歧义和纠偏延迟。未提供标签时只报告一致性。

## 原始采集档案

先找采集目录 `node-fusion/` 中的回放日志。若只有 `observations.jsonl` 或需要重建，使用[转换器](../scripts/replay_collection.py)按轮次和小关生成独立回放。

```sh
uv run --no-sync python .agents/skills/autowsgr-vision/scripts/replay_collection.py /private/run-01/observations.jsonl --output /private/replay-01
```

查看新 `snapshot-*` 下的 `validation-report.json`、回放文件和标签。转换只读取快照中已换行的完整记录，不重新识别图片。核对 `completion_sources`，区分生产提交的 `recorded_observation` 和旧档案的近似时间 `legacy_before_timestamp`。重建与重放一致只能验证这次转换，不能证明旧进程在线使用了当前模型。
