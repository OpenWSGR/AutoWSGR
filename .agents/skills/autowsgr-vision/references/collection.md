# 决战原始观察采集与中断恢复

[采集器](../scripts/collect_decisive.py)会实际编队、维修、战斗和结算。只分析样本时用[离线回放](replay.md)，采集期间禁用日常任务，仍遵守个人配置中的 `allow_reset` 限制。普通决战走[使用技能](../../autowsgr-usage/references/decisive.md)。采集前确认用户已指定目标实例、章数、可用资源和是否允许重置。没有授权的操作无法排除时保留现场。

## 首次采集

1. 在固定提交的独立工作目录使用已验证环境，不在采集进程运行时更换代码。按[连接检查](../../emulator-debug/SKILL.md#2-核对-adb-连接)核对实例，检查配置文件确实存在，`decisive_battle.chapter` 为 6。核实当前地图和小关。采集在运行内关闭 `useful_skill`、`useful_skill_strict` 并开启融合日志，沿用原舰队、旗舰、维修设置。
2. 替换下列路径及进度。输出选择仓库外的空目录。`--rounds` 表示本次剩余章数，默认 3，显式指定。`--start-stage` 是当前小关 1 至 3。未知节点省略 `--start-node`，不能把预测用作标签。

```powershell
uv run --no-sync python .agents/skills/autowsgr-vision/scripts/collect_decisive.py --config D:/Games/autowsgr/local.yaml --output D:/Games/autowsgr/decisive-samples/run-01 --rounds 1 --start-stage 1
```

3. 默认首轮保留地图，在母港则导航到第 6 章已有进度。首轮遇「重置关卡」会保存现场停止。完整通过三个小关后，再开下一轮会正常重置章节。
4. 记录 `manifest.json` 中的 PID 和停止文件。需要停止时在本次输出目录创建空文件 `STOP`，[记录器](../scripts/decisive_recording.py)会配合控制器在循环、识别和点击前检查。等待退出，核对 `progress.json`、`summary.json` 及最后的事件，报告实际完成数。异常、满仓、撤退或中断时检查现场，禁止无条件重跑。

## 续采

核对实际画面、已通关章数及最后一次已确认推进。始终用新的输出目录，`--round-offset` 填已完成章数，`--rounds` 只填剩余章数。以下三种附加参数互斥。

| 已确认的现场 | 附加参数与行为 |
| --- | --- |
| 当前小关及节点明确 | 指定当前小关，人工确认节点后可加 `--start-node A`（A 至 J）。若停在决战准备页，采集器先核对页面并退回地图，失败即停 |
| 已通关至少一章且停在入口，允许重置 | `--start-at-entry --round-offset 1 --rounds 2` 表示已完成一章，重置后再采两章。要求偏移大于 0、从第一小关开始 |
| 终点战斗结束，实际停在掉落奖励页 | `--resume-stage-clear --start-stage 1 --round-offset 1 --rounds 2` 恢复第二轮第一小关的结算。核实掉落与对话控件，完成后进入下一关，不重复终点战 |

输出包含现场截图、路径、有效配置和识别记录，仅保留在私有目录。字段关系见[档案说明](../../../../docs/architecture/decisive-archive.md)。
