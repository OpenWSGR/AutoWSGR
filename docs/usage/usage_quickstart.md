# 快速入门与常见问题

[用户文档](README.md) · [任务与策略](tasks.md)

## 让 Agent 一键配置

把下面的指令发给能在本机执行命令的 Agent。即使它不会自动发现技能，也能按 [SKILL.md](../../.agents/skills/autowsgr-setup/SKILL.md) 操作。

> 请使用本地 AutoWSGR 仓库，如果还没有就从 https://github.com/OpenWSGR/AutoWSGR 获取。阅读 `.agents/skills/autowsgr-setup/SKILL.md`，帮我配好环境和模拟器，装好战舰少女 R。登录我自己来。

Agent 会检查并补齐 uv、Python、AutoWSGR 和依赖。你可以先选模拟器，再按原账号选择游戏渠道，两次都会优先列出已安装的选项。官服支持自动下载，小米或应用宝可能需要提供对应渠道的 APK。

安装核验完成后，请自行打开游戏、更新资源、登录并停在母港。默认新建的 `local.yaml` 已按下方示例配置，已有文件不会被覆盖。核对配置后可直接跳到 [第一次运行](#第一次运行) 末尾的命令。

## 使用 Windows 图形界面

Windows 10/11 x64 用户可从独立项目的 [稳定版发布页](https://github.com/yltx/AutoWSGR-GUI/releases/latest) 下载 AutoWSGR-GUI 安装包。先启动模拟器并自行登录游戏。

1. 在「设置」核对模拟器和 ADB 地址。默认 `managed` 模式首次需联网安装配套后端。若要复用兼容的本地环境，选 `external`，指定仓库目录和其中的 `.venv\Scripts\python.exe`。
2. 在「计划」编辑并保存舰队与出征计划，回到「作战」加载计划、加入队列，核对次数后开始。版本兼容和升级步骤见 [GUI 说明](https://github.com/yltx/AutoWSGR-GUI#安装与运行)。

## 准备环境

1. 在 Windows 或 macOS 上按下方[连接模拟器](#连接模拟器)的说明选择模拟器并安装战舰少女 R。建议使用 16:9 横屏（如 1280×720），开启 ADB 调试，手动登录并停在游戏主界面。
2. 安装 [Git](https://git-scm.com/downloads) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。源码支持 Python 3.12、3.13 和 3.14，uv 默认准备 3.12，无需手动升级 Python。
3. 打开 PowerShell 或终端。进入仓库后，后续命令都在仓库根目录（能看到 `pyproject.toml` 和 `examples`）运行。

如需沿用 Python 3.13 或 3.14，每次打开终端后先设置 `UV_PYTHON`，以免 uv 按[仓库默认版本](../../.python-version)重建环境。以下以 3.14 为例，使用 3.13 时替换版本号即可。

- PowerShell 运行 `$env:UV_PYTHON = "3.14"`。
- macOS 或 WSL 运行 `export UV_PYTHON=3.14`。

首次安装时运行以下命令。

```sh
git clone https://github.com/OpenWSGR/AutoWSGR.git
cd AutoWSGR
uv sync --locked
uv run --locked python examples/auto_daily.py --help
```

看到参数列表就说明脚本可以加载。这一步不会连接游戏。

### 连接模拟器

- Windows x64 新装推荐顺序为 **MuMu → [Google Android Emulator（AVD）](../../.agents/skills/autowsgr-setup/references/platforms.md#windows-上的-android-emulator) → 雷电 → 蓝叠 5**。安装工具会把已检测到的模拟器排在前面。
  - 日常运行优先选 MuMu。需要无窗口启动、固定端口时选 AVD，建议用 Android 14（API 34）的 Google APIs `x86_64` 镜像。内存紧张时可以试雷电。
  - 同时运行多个模拟器时，`emulator-5554` 可能指向不同产品。按[模拟器设置](../../.agents/skills/autowsgr-setup/references/platforms.md#模拟器)核对目标实例后再填 `serial`。
- Apple 芯片 Mac 首选 [Google Android Emulator（AVD）](../../.agents/skills/autowsgr-setup/references/platforms.md#mac-上的-android-emulator)，也可用 MuMu 或蓝叠 Air。游戏专用 AVD 建议用 Android 14 ARM64 普通手机、1280×720 横屏、240 DPI、4 核、3 GB 内存、16 GB 内部存储，保留硬件加速，关闭 Freeform 和 Vulkan。
- 使用 AVD 时，先启动目标实例，用 `adb devices -l` 查序列号，在 `local.yaml` 中设置 `type: 其他` 和实际 `serial`（如 `emulator-5554`），无需 `adb connect`。
- 对于通过本地 TCP 端口连接的模拟器，按[模拟器设置](../../.agents/skills/autowsgr-setup/references/platforms.md#模拟器)查端口，用 [ADB](https://developer.android.com/tools/releases/platform-tools) 执行 `adb connect 127.0.0.1:实际端口`，再用 `adb devices -l` 核对状态为 `device` 的目标实例。
- Windows 连接云手机时，把 `emulator.type` 设为 `云手机`，显式填写服务商提供的 ADB 序列号。设备需已在线并允许运行 scrcpy 服务，脚本不会代为开关机。
- 在 WSL 下，模拟器仍在 Windows 运行，须同时填写可访问的 `emulator.serial` 和 `emulator.path`。当前不支持原生 Linux。

### 通用 OCR

任务、章节、舰船等文字识别共用内置 FastOCR（PP-OCRv6-small，CPU）。模型随包提供，
首次使用会校验模型和字典，无需下载或单独配置。校验或初始化失败时启动会停止。

已有 OCR 配置无需修改。加载时会忽略 `ocr.engine`、`ocr.mirror` 和 `ocr.enhanced_ship_ocr`，保留原文件。
项目专用环境运行 `uv sync --locked` 可清理锁文件中已移除的依赖。旧模型缓存由用户自行保留或清理。
`ocr.gpu` 和优先级更高的 `AUTOWSGR_OCR_GPU_MODE`（`cpu` 或 `cuda`）仅用于独立的 WSG-NCC 舰卡识别。

在源码目录运行 `uv run --extra dev --frozen python -m tools.benchmark_ocr` 可离线复测
3 张截图的 18 个标注区域。默认重复 3 轮，分别报告单行识别和带检测识别的完全匹配次数、
P50 和 P95 耗时，不含模型预热。

### 舰船识别

舰船识别和通用识别使用同一个 OCR 实例。原有的[舰名纠错和别名](#舰名纠错和别名)及
`ocr.ship_name_match_confidence` 继续生效。

自动强化使用独立的 WSG-NCC 舰卡识别。换装卡按图库目录中的所属舰 ID 查询图鉴。
例如白雪的换装目录 `65_2` 对应白雪（65），普通卡目录 `652` 对应俄亥俄（652）。
若图鉴缺少换装所属舰，该条目不提供身份。换装编码与目录不一致时会停止加载图库。
若多艘舰的有效候选同时得到最高分，该卡片的身份保持未知，避免按候选顺序误选。
同舰的多张图片并列仍可识别。只有没有有效候选时才使用遮罩模式重试。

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

- 把 `type` 改为实际模拟器，如 `雷电`、`蓝叠`、`MuMu` 或 `其他`（AVD）。使用 AVD、多开或非默认端口时，去掉 `serial` 前的注释符，填目标实例的 ADB 序列号或地址。`game_app` 可选 `官服`、`小米` 或 `应用宝`。
- 用空格缩进，同级字段对齐，冒号后留空格。未写的字段使用默认值，**多个日常任务默认开启**。首次试跑请保留上面的关闭项。
- `dock_full_mode: 0` 关闭常规战满仓自动处理。省略该项时旧字段 `dock_full_destroy` 默认开启，可能自动解装。出击前请锁好要保留的舰船。

```sh
uv run python examples/auto_daily.py --config local.yaml
```

查看终端日志，确认连接到了目标实例。默认每 600 秒检查一次远征。按一次 Ctrl+C 等当前任务结束，再按一次会强制退出。

## 更新

使用 Native 0.4 的版本按[舰种迁移表](../developer/vessel-types.md#迁移现有配置)解释舰种。
**先检查旧计划和船卡资源**。原来表示大巡的舰队代码 `bg` 要改成 `cbg`，新版 `bg` 表示防战。
已生成的 GUI 配置也要同步检查。预编译包覆盖 Windows x64、Apple 芯片 macOS、
Linux glibc x86_64 和 ARM64，使用常规 CPython 3.12–3.14。其他平台可能需要从源码编译。

使用上述 Git 安装方式时，先停止脚本，备份个人配置和计划，再在仓库根目录执行以下命令。

```sh
git pull --ff-only
uv sync --locked
```

如果项目专用环境曾同时安装 `opencv-python` 和 `opencv-python-headless`，首次从 Native 0.3.0 升级时，改用下面的命令同步并验证。两包共用 `cv2` 文件，移除完整版可能删掉 headless 仍需的文件。若已经同步后遇到 `ModuleNotFoundError: cv2`，同一组命令也能修复。开发环境在同步命令中加上 `--extra dev`。

```sh
uv sync --locked --reinstall-package opencv-python-headless
uv run --no-sync python -c "import cv2, numpy as np; print(cv2.resize(np.zeros((2, 2), dtype=np.uint8), (1, 1)).shape)"
```

正常输出为 `(1, 1)`。使用 `--inexact` 会保留旧完整版，处理步骤见[环境验证](../../.agents/skills/autowsgr-setup/SKILL.md#1-安装并验证环境)。

更新后对照 [配置定义](../../autowsgr/infra/config.py) 检查改动。开发者按[贡献指南](../../.github/CONTRIBUTING.md#开发设置-development-setup)同步开发依赖。

若只需安装发布版库，请按 [PyPI](https://pypi.org/project/autowsgr/) 上所选版本的 Python 要求，在独立虚拟环境中运行 `uv pip install -U autowsgr`。升级发布版库不会更新另行下载的示例。

若提示检测到 classic 旧版格式，先用 [迁移工具](../../tools/migrate_config.py) 预览。把路径改成实际文件和目录。省略某个输入参数时，工具会查找当前目录的 `usersettings.yaml` 或 `plans/`，请核对预览列出的输入。

```sh
uv run python tools/migrate_config.py --usersettings old/usersettings.yaml --planroot old/plans --dry-run
```

确认后去掉 `--dry-run` 再执行。新文件默认写到 `migrated_config/`，原文件不动。检查新配置的 `plan_root` 和模拟器地址，再用 `--config` 指向新配置。

## 常见问题

排查版本时，在仓库根目录运行 `uv run python -c "from importlib.metadata import version; print(version('autowsgr'))"`。反馈问题前请隐去账号、密码和设备地址。

| 现象 | 优先检查 |
| --- | --- |
| Mac AVD 竖屏、窗口过小、登录闪退或更新空间不足 | 按 [Mac AVD 配置清单](../../.agents/skills/autowsgr-setup/references/platforms.md#mac-上的-android-emulator)逐项核对实际值，保留已有游戏数据。 |
| 找不到文件或出现 WinError 2 | 核对报错中的路径、当前目录和文件扩展名，排除 `local.yaml.txt`。若缺少可执行文件，检查安装位置和系统隔离记录。 |
| 连错设备或连接失败 | 检查 ADB 调试和[实例端口](#连接模拟器)。若自动查找模拟器失败，可在 `emulator.path` 指定安装路径。 |
| 配置没有生效 | 日常脚本未传 `--config` 时依次查找 `user_settings.yaml`、`usersettings.yaml`。其他示例可能直接写死文件名，见 [任务与策略](tasks.md)。 |
| 包下载失败 | 用 `uv sync -v` 定位失败的依赖。 |
| FastOCR 启动失败 | 取消自定义的 `AUTOWSGR_FASTOCR_MODEL_DIR` 后重试。若内置文件校验失败，检查源码或重新安装同版包。需要旧引擎时，请切回兼容版本并按该版本的锁文件同步环境。 |
| WinError 127 或 OMP Error #15 | 用 `uv run python --version` 确认环境。曾混装 OCR 或数值库时，在全新源码目录执行 `uv sync --python 3.12` 复测。避免手删 DLL 或强制忽略冲突。 |
| 找不到 `autowsgr.fight.event` 模块 | 旧活动脚本依赖日期类，改用同版 [event_fight.py](../../examples/event_fight.py) 和[活动计划](tasks.md#出击计划)。 |
| 舰名识别错误 | 检查画面比例、遮挡和游戏内改名。尽量让舰名完整显示，避免滚动。仍然出错时可[配置舰名纠错和别名](#舰名纠错和别名)。 |

### 舰名纠错和别名

识别错字用 `ship_name_corrections`，游戏内主动改名用 `ship_name_aliases`。将需要的条目并入 `local.yaml` 的同一个 `ocr` 段。左边换成实际识别结果或自定义名，右边填标准舰名。无法匹配标准舰名的条目会被跳过。

```yaml
ocr:
  ship_name_corrections:
    鳟盹: 鳞鲀
  ship_name_aliases:
    U-47·狼群: U-47
```
