---
name: autowsgr-setup
description: 从零配置 AutoWSGR，安装或复用 uv、Python、AutoWSGR 和安卓模拟器，自动安装并核验战舰少女 R，生成本地配置。用于“一键安装”“配置环境”和中断后继续安装。止于安装验证，登录由用户自行完成。
---

# AutoWSGR 一键配置

实际执行检查和安装，复用已有可用组件。只要求 Python 环境时完成第一步即停。全流程只操作宿主机和 ADB 包管理，不读取安卓画面、不打开游戏、不登录、不跑任务。

## 1. 安装并验证环境

按 [平台步骤](references/platforms.md) 确认系统、架构、uv 和源码。新环境默认用 Python 3.12。若已有可用的 `.venv`，先用其中的解释器确认版本。沿用 3.13 或 3.14 时，按[快速入门](../../../docs/usage/usage_quickstart.md#准备环境)为后续所有 uv 命令设置 `UV_PYTHON`，避免重建环境。

在仓库根目录运行 `uv sync --locked --inexact --check`。通过则跳过安装，否则用 `uv sync --locked --inexact` 补齐项目和依赖，再复查。不另装 PyPI 版，不更新锁文件。

`--inexact` 会保留旧版 Native 引入的 `opencv-python`。在项目专用虚拟环境中用 `uv pip list` 核对 OpenCV 发行包。若仍有 `opencv-python`，先运行 `uv pip uninstall opencv-python`，再运行 `uv sync --locked --inexact --reinstall-package opencv-python-headless` 恢复共用的 `cv2` 文件。若只剩 headless 但下方图像检查失败，也要重装 headless 后复验。共享环境请改用独立环境。

用项目解释器验证安装和启动入口。默认配置执行下面的 EasyOCR 模型预取。用户选择 `ocr.engine: fastocr` 时，跳过预取，改用 `uv run --locked python -c "from autowsgr.vision import OCREngine; OCREngine.create(engine='fastocr')"` 验证内置模型。

```sh
uv run --locked python -c "from importlib.metadata import version; import cv2, numpy as np; from autowsgr.vision import ApiDll; assert ApiDll().recognize_enemy([cv2.resize(np.zeros((32, 64), dtype=np.uint8), (32, 16))]) == 'NO'; print(version('autowsgr'))"
uv run --locked python examples/auto_daily.py --help
uv run --locked python -c "from autowsgr.vision.easyocr_models_checker import ensure_models; ensure_models()"
```

## 2. 让用户选择模拟器

安装工具使用 `dev` 中的 APK 清单解析依赖。运行 `uv run --extra dev --locked python -m tools.setup_autowsgr --list-emulators`。WSL 在 Windows 宿主检查。结合系统应用列表、进程和用户提供的路径补漏，未检测到不代表未安装。过滤系统或架构不兼容的产品。

- **有多个兼容选项时，先让用户选，再打开或安装模拟器**，即使只装了一款。用户本次已明确指定的直接使用。
- 已安装的置顶，组内按平台推荐顺序，标明“已安装”或“需安装”。不要因默认配置、只有一台在线设备或第一项被预选而代选。
- Apple 芯片 Mac 选用 Android Emulator 时，**先读 [AVD 配置清单](references/platforms.md#mac-上的-android-emulator)**。缺少合适实例时才新建普通手机 AVD，启动后按表验收。复用或排障时先只读核对，报告差异。
- 只启动选中的实例。多开时按名称或端口匹配，仍有歧义再列出选择。按[平台步骤](references/platforms.md)配置分辨率和本地 ADB，确认设备后再安装游戏。

## 3. 让用户选择游戏渠道

用 `uv run --extra dev --locked python -m tools.setup_autowsgr --list-channels --serial 实际序列号` 查询所选实例。把**官服、小米、应用宝**和安装状态全部列给用户，已装的置顶，同组按上述顺序。提醒用户按原账号渠道选择。

除非用户本次已指定渠道，否则等用户选择，即使只装了一种或配置里已有默认值。不要把预选项当成答复。选择决定安装的客户端和 `account.game_app`，各渠道使用相同的 AutoWSGR 环境。

## 4. 安装并核验游戏

将示例中的模拟器、序列号、渠道替换为实际值。已有个人配置用 `--config 路径` 指定，默认复用或新建根目录的 `local.yaml`。配置冲突时检查目标或另选新文件，不覆盖原文件，不改仓库的 `usersettings.yaml`。

```sh
uv run --extra dev --locked python -m tools.setup_autowsgr --emulator MuMu --serial 127.0.0.1:16384 --channel 官服 --install
```

- 已安装的目标渠道跳过下载和安装。缺少官服时工具从官网下载 APK。小米或应用宝使用 `--channel 小米` 或 `--channel 应用宝` 并传入 `--apk "可信安装包路径"`。WSL 新建配置另传 `--emulator-path`。
- 安装后去掉 `--install` 和 `--apk` 复跑，确认能加载配置、识别所选实例和游戏包。失败时按具体原因处理，不卸载、清数据或强制降级。

报告环境版本、复用和新增的组件、模拟器与 ADB 地址、游戏包名、配置路径及阻塞项。安装完成后停止，提醒用户自行打开游戏、更新资源和登录。不要索取或保存任何凭据。
