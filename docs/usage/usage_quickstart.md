# 快速入门与常见问题

[用户文档](README.md) · [任务与策略](tasks.md)

## 让 Agent 一键配置

把下面的指令发给能在本机执行命令的 Agent。即使它不会自动发现技能，也能按 [SKILL.md](../../.agents/skills/autowsgr-setup/SKILL.md) 操作。

> 请使用本地 AutoWSGR 仓库，如果还没有就从 https://github.com/OpenWSGR/AutoWSGR 获取。阅读 `.agents/skills/autowsgr-setup/SKILL.md`，帮我配好环境和模拟器，装好战舰少女 R。登录我自己来。

Agent 会检查并补齐 uv、Python、AutoWSGR 和依赖。你可以先选模拟器，再按原账号选择游戏渠道，两次都会优先列出已安装的选项。官服支持自动下载，小米或应用宝可能需要提供对应渠道的 APK。

安装核验完成后，请自行打开游戏、更新资源、登录并停在母港。默认新建的 `local.yaml` 已按下方示例配置，已有文件不会被覆盖。核对配置后可直接跳到 [第一次运行](#第一次运行) 末尾的命令。

## 准备环境

1. 在 Windows 或 macOS 上安装安卓模拟器和战舰少女 R。建议将安卓画面设为横屏 16:9（如 1280×720），开启 ADB 调试，手动登录并停在游戏主界面。
2. 安装 [Git](https://git-scm.com/downloads) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。本仓库支持 Python 3.12 和 3.13，下面由 uv 准备 3.12。
3. 在 PowerShell 或终端中执行以下命令。后续命令都从仓库根目录（能看到 `pyproject.toml` 和 `examples`）运行。

```sh
git clone https://github.com/OpenWSGR/AutoWSGR.git
cd AutoWSGR
uv sync --python 3.12
uv run python examples/auto_daily.py --help
```

看到参数列表就说明脚本可以加载。这一步不会连接游戏。

## 第一次运行

在根目录新建 UTF-8 文本文件 `local.yaml`，粘贴以下内容。请勿提交个人配置。这个示例只开启远征收取，
**收取后会重新派遣**。请先在游戏中安排好远征。

```yaml
emulator:
  type: MuMu
  # serial: "127.0.0.1:16384"
account:
  game_app: 官服
dock_full_mode: 0
daily_automation:
  auto_expedition: true
  auto_gain_bonus: false
  auto_bath_repair: false
  auto_battle: false
  auto_exercise: false
  auto_normal_fight: false
```

- 把 `type` 改为实际模拟器，如 `雷电`、`蓝叠` 或 `MuMu`。多开时去掉 `serial` 前的注释符，填目标实例的 ADB 地址或设备名。`game_app` 可选 `官服`、`小米` 或 `应用宝`。
- 用空格缩进，同级字段对齐，冒号后留空格。未写的字段使用默认值，**多个日常任务默认开启**。首次试跑请保留上面的关闭项。
- `dock_full_mode: 0` 关闭常规战满仓自动处理。省略该项时旧字段 `dock_full_destroy` 默认开启，可能自动解装。出击前请锁好要保留的舰船。

```sh
uv run python examples/auto_daily.py --config local.yaml
```

查看终端日志，确认连接到了目标实例。默认每 600 秒检查一次远征。按一次 Ctrl+C 等当前任务结束，再按一次会强制退出。

## 更新

使用上述 Git 安装方式时，先停止脚本，备份个人配置和计划，再在仓库根目录执行：

```sh
git pull --ff-only
uv sync
```

更新后对照 [配置定义](../../autowsgr/infra/config.py) 检查改动。只升级 PyPI 包不会更新另行下载的示例。若只需安装发布版库，可在独立的 Python 3.12 或 3.13 虚拟环境中执行 `python -m pip install -U autowsgr`。

## 常见问题

| 现象 | 优先检查 |
| --- | --- |
| 找不到文件或出现 WinError 2 | 核对报错中的路径、当前目录和文件扩展名，排除 `local.yaml.txt`。若缺少可执行文件，检查安装位置和系统隔离记录。 |
| 连错设备或连接失败 | 检查 ADB 调试和多开端口。装有 ADB 时用 `adb devices` 核对状态为 `device` 的序列号，再填入 `emulator.serial`。 |
| 配置没有生效 | 日常脚本未传 `--config` 时依次查找 `user_settings.yaml`、`usersettings.yaml`。其他示例可能直接写死文件名，见 [任务与策略](tasks.md)。 |
| 安装失败或 DLL 冲突 | 先检查网络和 `uv run python --version`。旧环境混装 OCR 依赖时，另建干净的源码目录执行 `uv sync`，避免手动删除系统 DLL。 |
| 舰名识别错误 | 检查画面比例、遮挡和游戏内改名。尽量让舰名完整显示，避免滚动。可在 `ocr.ship_name_corrections` 中按“识别结果 → 标准舰名”添加映射。 |
