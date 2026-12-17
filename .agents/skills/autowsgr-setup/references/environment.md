# Python 环境与安装验收

## 复用已有环境

从 [pyproject.toml](../../../../pyproject.toml) 和 [.python-version](../../../../.python-version) 核对版本。源码支持 Python 3.12、3.13 和 3.14，新环境用默认 3.12。进入含 `uv.lock` 的源码根目录，已有 `.venv` 时先直接检查解释器，再使用 uv，避免无意重建。

| 宿主 | 查询已有版本 | 沿用非默认版本的示例 |
| --- | --- | --- |
| PowerShell | `.\.venv\Scripts\python.exe --version` | `$env:UV_PYTHON = "3.14"` |
| macOS 或 WSL | `.venv/bin/python --version` | `export UV_PYTHON=3.14` |

将示例版本替换为已有的受支持版本。后续每个新终端或独立命令进程都要沿用该变量。Windows 和 WSL 各自使用本系统的环境。遇共享环境或版本不兼容时，为此项目准备独立环境，保留用户原环境。

## 安装依赖

1. 运行 `uv sync --locked --inexact --check`。缺项时运行 `uv sync --locked --inexact` 并复查。保留额外依赖和锁文件。此前同时装有两种 OpenCV 时继续执行下节。
2. [安装工具](../../../../tools/setup_autowsgr.py)需要 `--extra dev` 提供的 APK 清单解析库，日常运行不依赖这些工具。开发环境按[贡献指南](../../../../.github/CONTRIBUTING.md#开发设置-development-setup)同步。
3. 源码安装不额外安装 PyPI 版。只需要发布版库时，按 [PyPI](https://pypi.org/project/autowsgr/) 目标版本的 Python 要求，在独立虚拟环境运行 `uv pip install -U autowsgr`。另行下载的示例和 Skills 不随包更新。

## 修复 OpenCV

Native 0.3.0 的旧环境可能同时安装了 `opencv-python` 和 `opencv-python-headless`。用 `uv pip list` 核对。两者共用 `cv2` 文件，卸载完整版后要恢复 headless。

- 在项目专用环境保留额外依赖时，仅当存在旧完整版时执行 `uv pip uninstall opencv-python`，然后执行 `uv sync --locked --inexact --reinstall-package opencv-python-headless`。只剩 headless 但导入失败时直接重装 headless。
- 按锁文件精确升级时用 `uv sync --locked --reinstall-package opencv-python-headless`，开发环境加 `--extra dev`。不直接删除 DLL。

## 离线验收

在已同步的环境执行。按顺序验证包版本、OpenCV 和 Native 识别、日常脚本入口、内置 FastOCR 模型。第一条应打印版本，第二条应列出参数，第三条应成功建立即用引擎。均不连接设备。

```sh
uv run --no-sync python -c "from importlib.metadata import version; import cv2, numpy as np; from autowsgr.vision import ApiDll; assert ApiDll().recognize_enemy([cv2.resize(np.zeros((32, 64), dtype=np.uint8), (32, 16))]) == 'NO'; print(version('autowsgr'))"
uv run --no-sync python examples/auto_daily.py --help
uv run --no-sync python -c "from autowsgr.vision import OCREngine; print(type(OCREngine.create()).__name__)"
```

| 现象 | 排查 |
| --- | --- |
| 文件不存在、WinError 2 | 查工作目录、程序路径、扩展名和系统隔离记录，留意 `local.yaml.txt`。 |
| 下载失败 | 给原同步命令加 `-v` 定位具体依赖，分享日志前去掉凭据与私有地址。 |
| 缺少 `retry` | `adbutils` 使用 `retry2` 提供的模块，执行 `uv sync --locked --inexact --reinstall-package retry2`。 |
| WinError 127、OMP Error #15 | 核对解释器和混装的数值库。在新的源码目录用 `uv sync --locked --python 3.12` 复测，避免强行忽略冲突。 |
| OCR 模型加载失败 | 只在当前进程取消 `AUTOWSGR_FASTOCR_MODEL_DIR` 覆盖并重试。内置文件损坏时修复同版源码或包，保留旧缓存。 |
