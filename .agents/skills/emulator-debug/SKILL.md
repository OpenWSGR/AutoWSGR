---
name: emulator-debug
description: 排查 AutoWSGR 无法识别模拟器、ADB 连错实例、scrcpy 连接失败、截图超时和缺少依赖等问题。也用于诊断 Windows 和 macOS 上 Google Android Emulator（AVD）的启动、显示和存储问题。
---

# 排查模拟器连接问题

先确认用户要连接的实例、实际加载的配置文件和第一条报错。按下列步骤定位故障，每次只改一项，复查同一实例。
多开时先核对设备身份，避免改到其他实例或连接 USB 真机。

## 1. 确认模拟器已启动

使用 Google Android Emulator 时，先按 [Windows x64](../autowsgr-setup/references/platforms.md#windows-上的-android-emulator)
或 [Apple 芯片 Mac](../autowsgr-setup/references/platforms.md#mac-上的-android-emulator) 的清单核对 AVD。
用 `adb -s 序列号 emu avd name` 确认名称。已确认的 AVD 跳过下方厂商进程和 TCP 端口检查。

在 Windows 上用 PowerShell 查看其他模拟器的进程。

```powershell
Get-Process | Where-Object {
  $_.ProcessName -match '^(LdVBoxHeadless|Ld9BoxHeadless|dnplayer|BlueStacks|HD-Player|MuMu|Nox|MEmu)'
} | Select-Object ProcessName, Id
```

| 模拟器 | 常见进程名 | 核对实例 |
| --- | --- | --- |
| MuMu | `MuMuVMMHeadless`、`MuMuNx*` | 用 `MuMuManager.exe info -v 0` 查 `adb_host_ip` 和 `adb_port`，把 0 换成目标编号 |
| 雷电 | `LdVBoxHeadless`、`Ld9BoxHeadless`、`dnplayer` | 用安装目录下的 `ldconsole.exe list2` 查运行中的实例 |
| 蓝叠 | `HD-Player`、`Bluestacks` | 在目标实例设置中查 Android 调试桥和端口 |

## 2. 核对 ADB 连接

在项目根目录查出 `adbutils` 使用的 ADB。下文用 `adb` 指代输出的程序。若它不在 PATH 中，
PowerShell 可用 `& "完整路径" devices -l` 调用。

```sh
uv run --locked python -c "from adbutils._utils import adb_path; print(adb_path())"
adb devices -l
```

- 目标实例应显示为 `device`。用 `adb -s 序列号 shell getprop sys.boot_completed` 确认系统已启动，预期输出为 `1`。
- 对使用 TCP 的实例，先确认本地 ADB 已开启。列表中没有该实例时，按实际端口执行 `adb connect 127.0.0.1:端口`，再查设备列表。
  在 Windows 上可用 `netstat -ano | Select-String "LISTENING"` 比对监听端口和进程 ID。
- 对 `emulator-5554` 这类序列号，先确认它属于哪个实例。AVD 无需 `adb connect`。
  当同一实例可能出现两次时，分别执行 `adb -s 序列号 shell cat /proc/sys/kernel/random/boot_id`。
  启动标识相同的两行指向同一次系统启动。重启后重新核对。

## 3. 检查实际加载的配置

在脚本使用的配置文件（如 `local.yaml`）中核对 `emulator`。使用 AVD 时先启动实例，
选择 `其他` 并显式填写上一步查到的序列号。

```yaml
emulator:
  type: 其他
  serial: emulator-5578  # 示例，换成目标 AVD 的实际序列号
```

其他可选类型为 `MuMu`、`雷电`、`蓝叠`、`云手机`。MuMu 等使用 TCP 时，`serial` 填完整地址，如 `127.0.0.1:16384`。
在 Windows 和 macOS 上，`UserConfig` 会尝试补全厂商模拟器的默认序列号、程序路径 `path` 和进程名 `process_name`。
多开时不要依赖默认端口。WSL 下需要同时填写可访问的 `serial` 和 `path`。

### 自动选择设备的顺序

控制器优先使用显式传入的序列号。通过配置调用 `resolve_serial()` 时，按以下顺序处理。

1. 配置已有 `serial`，直接使用。这也包括加载配置时补全的默认值。
2. 只有一台设备在线，选中该设备。没有设备在线时抛出 `EmulatorConnectionError`。
3. 多台在线时，若只有一台与 `type` 匹配，选中该设备。
4. 仍无法确定时，交互终端会提示选择。非交互环境会报错，需显式设置 `emulator.serial`。

[设备探测代码](../../../autowsgr/emulator/detector.py) 依据序列号格式推断类型。以下是常见示例。

| 序列号示例 | 推断结果 |
| --- | --- |
| `emulator-5554` | 推断为雷电，MuMu 和 Google AVD 也可能使用该序列号 |
| `127.0.0.1:16384`、`127.0.0.1:16416` | MuMu |
| `127.0.0.1:62001` | 旧版 MuMu |
| `127.0.0.1:5555`、`127.0.0.1:5565` | 蓝叠 |

## 4. 按报错定位故障

| 报错或现象 | 排查和处理 |
| --- | --- |
| `device 'emulator-5554' not found` | 查 `adb devices -l`，核对实例和在线状态，再更新 `emulator.serial`。 |
| `device '127.0.0.1:16384' not found` | 控制器会尝试连接 TCP 地址。确认目标端口后，手动执行 `adb connect` 检查返回信息。 |
| `未发现已连接的 ADB 设备` | 确认目标模拟器已启动，用 `adb start-server` 启动服务并复查设备列表。 |
| `连接设备失败（共尝试 3 次）` | 查看首次异常。控制器重试时已尝试重启 ADB 服务。核对 ADB 路径、服务端口和设备状态，避免结束其他会话的 ADB 进程。 |
| 无首帧、视频包长度异常或截图超时 | 先确认 ADB 持续在线，再检查 JAR、[视频与控制协议](../../../docs/architecture/emulator.md#视频与控制协议)及通道占用。确认只是首帧慢时再调整控制器的 `screenshot_timeout`。 |
| `ModuleNotFoundError: cv2` | 卸载 `opencv-python` 可能删除共用文件。在项目专用环境执行 `uv sync --locked --reinstall-package opencv-python-headless`，开发环境加 `--extra dev`。使用 `--inexact` 时按[安装步骤](../autowsgr-setup/SKILL.md#1-安装并验证环境)修复并验证。 |
| `ModuleNotFoundError: retry` | `adbutils` 依赖的 `retry` 模块由 `retry2` 提供。执行 `uv sync --locked --inexact --reinstall-package retry2`。 |

### 从日志追踪连接过程

1. [配置加载](../../../autowsgr/infra/config.py)解析[模拟器类型](../../../autowsgr/types.py)和序列号。
   [Launcher.connect()](../../../autowsgr/scheduler/launcher.py) 创建控制器。
2. [ScrcpyController.connect()](../../../autowsgr/emulator/controller/scrcpy.py) 确定序列号，仅对 TCP 地址执行连接，
   再通过 `adbutils.adb.device()` 取得设备并用 `window_size()` 查询分辨率。
3. 控制器将内置的 [scrcpy-server.jar](../../../autowsgr/data/bin/scrcpy-server.jar) 推送到 `/data/local/tmp/`，
   通过 `app_process` 启动服务端。JAR 版本应与 `_SCRCPY_SERVER_VERSION` 一致。
4. 控制器连接视频通道，读取握手字节，再连接控制通道。PyAV 解码 H.264 首帧后连接才算完成，默认等待 10 秒。
