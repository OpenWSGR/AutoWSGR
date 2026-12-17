---
name: autowsgr-setup
description: 在本机安装或更新 AutoWSGR，迁移旧配置和计划，配置 Windows 或 macOS 模拟器与游戏渠道，安装并核验战舰少女 R 的 APK。适用于一键配置、复用已有环境、升级和中断后继续安装。只做到所需的安装验证，登录由用户完成。
---

# 安装与维护 AutoWSGR

先确定用户要装什么、更新什么、已有哪套环境。复用可用组件，只补齐缺项。根据请求实际执行并验收，不把命令清单留给用户操作。

- 只装 Python 环境、只升级或只迁移时，完成对应步骤即停。用户指定 [Windows 图形界面](references/platforms.md#windows-图形界面) 时走 GUI 流程，避免替托管后端再装一套源码。
- 安装阶段只操作宿主机和 ADB 包管理，不读取游戏画面、打开游戏、登录或运行任务。协议、系统授权、重启或付费需要用户决定时，说明具体影响，沿用已有授权。
- 已完成安装但连接失败时用[模拟器排障](../emulator-debug/SKILL.md)。用户只要求制定计划或运行任务时用[使用技能](../autowsgr-usage/SKILL.md)。

## 1. 安装并验证环境

按[工具与源码](references/platforms.md#工具与源码)定位仓库，在仓库根目录按[环境检查](references/environment.md)确认解释器、依赖、脚本和模型。升级用[更新与迁移](references/update.md)，不要为了安装游戏就切换已有仓库的分支或版本。

## 2. 选择模拟器和实例

[安装工具](scripts/setup_autowsgr.py)使用开发依赖解析 APK 清单。在 Windows 宿主或 macOS 运行下列命令，结合[平台检查](references/platforms.md#模拟器)补查自定义安装位置。

```sh
uv run --extra dev --locked python .agents/skills/autowsgr-setup/scripts/setup_autowsgr.py --list-emulators
```

- 按兼容性过滤，列明已安装或需安装。已安装的置顶，组内按平台推荐顺序。有多个兼容选项时先让用户选，即使只有一个已安装。用户已指定的直接使用。
- 只安装或启动选中的产品和实例。Google Android Emulator 按 [Windows x64](references/platforms.md#windows-上的-android-emulator) 或 [Apple 芯片 Mac](references/platforms.md#mac-上的-android-emulator) 清单核对，缺少合适实例时才新建。
- 按 [ADB 检查](references/platforms.md#adb-与游戏)核实状态、端口和实际序列号。多开时先匹配已知名称或端口，仍有歧义再请用户选。只要求配置模拟器时在此报告结果。

## 3. 选择游戏渠道

替换为已核实的序列号，执行 `uv run --extra dev --locked python .agents/skills/autowsgr-setup/scripts/setup_autowsgr.py --list-channels --serial 实际序列号`。列出**官服、小米、应用宝**及安装状态，已安装优先，同组按上述顺序。按用户原账号渠道选择，已有明确选择就沿用，否则等待用户决定。不能根据默认配置或已安装的客户端推断渠道。**只查询游戏是否已安装时，在本步报告结果并停止。**

## 4. 安装并核验游戏

以下为 MuMu 官服示例。按实际选择替换参数。已有个人配置用 `--config 路径` 指定，默认复用或新建根目录的 `local.yaml`。配置冲突时核实目标或另选新文件，保留原配置。

```sh
uv run --extra dev --locked python .agents/skills/autowsgr-setup/scripts/setup_autowsgr.py --emulator MuMu --serial 127.0.0.1:16384 --channel 官服 --install
```

- 已安装的目标渠道会跳过下载和安装。官服缺包时工具从官网下载。小米、应用宝或官服自动下载失败时按[渠道来源](references/platforms.md#adb-与游戏)取得安装包，再加 `--apk "可信安装包路径"`。WSL 新建配置另传 `--emulator-path`。
- 安装后确认目标配置文件已存在，再去掉 `--install` 和 `--apk` 复跑，检查配置、设备及目标包。省略 `--install` 仍会在游戏已安装而配置缺失时新建配置。禁止写配置时只用上一步的 `--list-channels`。失败时排查原因，避免卸载、清数据或强制降级。
- 报告版本、复用与新增组件、目标实例、ADB 序列号、渠道包名和配置文件位置。新建配置仅开启远征收取与重新派遣，满仓自动处理关闭。告知用户自行打开游戏、更新资源并登录。不要索取或保存凭据。
