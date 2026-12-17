# 更新与迁移

## 更新源码

1. 确认运行入口、当前版本、分支、跟踪分支和工作区状态。先停当前实例对应的任务，保存实际进度，备份个人配置、计划和 GUI 导出。保留未提交修改。
2. 在跟踪目标版本的干净 Git 分支执行 `git pull --ff-only`。分支分叉或有本地改动时先核对差异，不重置用户分支。压缩包安装用新目录解压目标版本，保留旧目录。托管 GUI 按[对应版本说明](platforms.md#windows-图形界面)处理。
3. 按[环境检查](environment.md#复用已有环境)沿用解释器。项目专用环境执行 `uv sync --locked`，开发环境加 `--extra dev`。曾同时安装两种 OpenCV 时改用[重装 headless 的命令](environment.md#修复-opencv)。需要保留额外依赖时采用 `--inexact` 流程。
4. 执行[离线验收](environment.md#离线验收)，再用[使用技能](../../autowsgr-usage/SKILL.md#先离线核对)检查当前实际使用的配置和计划。报告更新前后版本、改动和遗留风险。仅更新时不启动游戏或恢复挂机。

## 检查版本差异

- Native 0.4 的预编译包覆盖 Windows x64、Apple 芯片 macOS、Linux glibc x86_64 和 ARM64，使用常规 CPython 3.12–3.14。能安装库不代表支持在原生 Linux 上启动游戏。
- 对照[舰种迁移表](../../../../docs/developer/vessel-types.md#迁移现有配置)检查旧计划、强化素材、船卡和 GUI 导出。原舰队代码 `bg` 若指大巡改为 `cbg`，新版 `bg` 是防战。避免全局替换。旧版保留列表可能需要显式加上防战，见[自动解装范围](../../autowsgr-usage/references/operations.md#自动解装范围)。
- [配置定义](../../../../autowsgr/infra/config.py)会忽略部分旧 OCR 选项。不要直接清空整段或删除个人舰名映射。旧脚本引用 `autowsgr.fight.event` 时改用[同版活动入口](../../autowsgr-usage/references/combat.md#选择计划)。

## 迁移 classic 配置

出现 `LegacyConfigError` 或用户要求迁移时，用[迁移工具](../scripts/migrate_config.py)预览，按真实来源替换路径。

```sh
uv run --no-sync python .agents/skills/autowsgr-setup/scripts/migrate_config.py --usersettings old/usersettings.yaml --planroot old/plans --dry-run
```

- 省略输入项时工具会在当前目录查找 `usersettings.yaml` 或 `plans/`。核对预览列出的每个输入，避免把无关文件一起迁移。
- 仅预览时到此结束。用户要求实际迁移时，核对范围后去掉 `--dry-run`，写入新的空目录。默认输出为 `migrated_config/`，可用 `--output` 指定。`--force` 会删除非空输出目录，改用新路径。
- 对照原件核对新配置的 `plan_root`、模拟器地址、渠道、每日开关、舰船筛选和各计划条件。用新文件做离线预览，后续显式指定新配置。不要替换原文件。
