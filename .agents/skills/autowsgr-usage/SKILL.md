---
name: autowsgr-usage
description: 在已安装的 AutoWSGR 中按用户意图检查或修改配置、编写计划、识别当前页面、执行和停止游戏任务。适用于收取和重派远征、领奖、修理、建造、日常调度、练级打捞、周常、活动、战役、演习、决战续打、满仓处理、舰名纠错及核对公告和社区原帖。只要求配置或预览时不连接设备。
---

# 代办 AutoWSGR 任务

先区分用户要**解释或改配置**、**只看当前画面**，还是**实际操作游戏**。能从现有文件和本次请求确定的内容直接使用。只追问影响结果的缺失信息，例如多开时的目标实例、是否允许换船、次数上限或可消耗的道具。

## 按任务选入口

只读相关的操作说明。安装、升级、旧配置迁移走[安装技能](../autowsgr-setup/SKILL.md)，ADB、scrcpy 和截图超时走[连接排障](../emulator-debug/SKILL.md)。

| 用户想做什么 | 需要读取的说明 |
| --- | --- |
| 只估算远征、按库存选图、比较过夜和循环 | [远征收益](../autowsgr-expedition/SKILL.md)，不连设备 |
| 核对工程文档、游戏公告、百科和攻略原帖 | [信源索引](references/sources.md) |
| 配置日常、限次、收远征、启动或停止挂机 | [日常调度](references/daily.md) |
| 只操作一次、领奖、建造、做菜、修理、解装或强化 | [单次操作与船坞](references/operations.md) |
| 常规出击、周常、活动、练级、备选舰船、节点策略、战役或演习 | [战斗计划](references/combat.md) |
| 决战、续打、检查中断进度 | [决战](references/decisive.md) |
| 舰名读错、改名、OCR 或舰卡识别问题 | [文字与舰船识别](references/recognition.md) |

## 先离线核对

在含 `pyproject.toml` 的仓库根目录操作。使用项目自己的环境，先按[环境检查](../autowsgr-setup/references/environment.md#复用已有环境)确认解释器。以下命令假定依赖已安装。

1. 找到用户指定的配置和实际启动入口。安装工具默认生成 `local.yaml`。日常脚本要显式传 `--config`，否则依次查找 `user_settings.yaml` 和 `usersettings.yaml`。其他示例常写死 `usersettings.yaml`，周常示例还会读 `./usersettings.full.yaml`。文件缺失时不要回退到默认配置执行。
2. 修改前保留原件和无关设置，按请求调整具体字段。同名 YAML 段合并，避免重复键。只临时执行一次时用独立副本，别把个人配置、日志和截图提交到仓库。
3. 用[预览脚本](scripts/preview.py)加载实际生效的默认值。替换配置路径。第一条检查当前配置和已启用的日常计划，第二条单独核对指定计划。单次执行指定舰队时追加 `--fleet-id 3` 等实际编号，省略时使用计划的舰队号。

```sh
uv run --no-sync python .agents/skills/autowsgr-usage/scripts/preview.py --config local.yaml
uv run --no-sync python .agents/skills/autowsgr-usage/scripts/preview.py --config local.yaml --plan 9-2速刷胖次
```

把输出与用户要求逐项比对，尤其留意额外开启的任务、无限次数、编队来源、评级重试、快修和满仓处理。预览不验证真实舰队、游戏进度或设备在线状态。**只要求写配置、制定方案或检查文件时，到这里交付变更和预览结果。**

## 连接与执行

- 用户要求操作设备时，按[实例核对](../emulator-debug/SKILL.md#2-核对-adb-连接)确认目标、渠道及登录状态，避免两个脚本同时控制一个实例。需要登录时由用户在设备上完成。
- 预览中 `emulator_max_fps` 为 scrcpy 推流上限，0 表示不限帧。调整后按[性能测量](../emulator-debug/references/performance.md)核对实际效果。
- 预览中 `emulator_auto_restart` 为真时，运行中可能[重启目标实例](../emulator-debug/references/troubleshooting.md#运行中自动重启)。只看画面时用关闭 `emulator.auto_restart` 的配置副本。
- 只看画面时用下面的脚本。它会连接设备并启动 scrcpy 取流，跳过启动游戏和导航。未识别时报告现状，保留原页面。需要单次操作的 Python 片段可在仓库根目录用 `uv run --no-sync python -` 从标准输入执行。

```python
from autowsgr.ops import identify_current_page
from autowsgr.scheduler import launch

ctx = launch('local.yaml', ensure_game=False)
try:
    print(identify_current_page(ctx), ctx.ctrl.screenshot().shape)
finally:
    ctx.ctrl.disconnect()
```

- 实际执行时从相应说明选能满足要求的最小操作。普通 `launch(...)` 会尝试启动游戏并回到母港。只做一次就用单次入口，持续运行才用日常调度。
- 已明确的授权直接沿用。换船、重新派遣、快修、解装、强化或消耗磁盘超出请求时，先缩小操作范围，无法分开时先说明影响并等待选择。未知弹窗、连错设备、状态不明时停止操作，核实进度后再决定是否重试。
- 交付时说明修改了哪些文件、实际做了什么、完成次数与停止原因。持续运行时给出进程标识、日志位置和停止方式。区分离线检查、已发起和已验证完成，不把脚本退出当作游戏成功。
