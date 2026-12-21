---
name: emulator-debug
description: 测量 AutoWSGR 模拟器的连接、截图和 ADB 耗时，排查无法识别模拟器、ADB 连错实例、MuMu 保活时只截到桌面、scrcpy 连接失败、截图超时和缺少依赖等问题。也用于诊断 Windows 和 macOS 上 Google Android Emulator（AVD）的启动、显示和存储问题。
---

# 核对模拟器连接和性能

先确认用户要连接的实例、实际加载的配置文件和第一条报错。按下列步骤定位故障，每次只改一项，复查同一实例。
多开时先核对设备身份，避免改到其他实例或连接 USB 真机。

## 1. 确认模拟器已启动

使用 Google Android Emulator 时，先按 [Windows x64](../autowsgr-setup/references/platforms.md#windows-上的-android-emulator)
或 [Apple 芯片 Mac](../autowsgr-setup/references/platforms.md#mac-上的-android-emulator) 的清单核对 AVD。
用 `adb -s 序列号 emu avd name` 确认名称。已确认的 AVD 跳过厂商进程和 TCP 端口检查。

其他模拟器按[进程和实例表](references/troubleshooting.md#确认厂商实例)核对目标和本地 ADB 端口。尚未安装时走[安装技能](../autowsgr-setup/SKILL.md)。

## 2. 核对 ADB 连接

在项目根目录查出 `adbutils` 使用的 ADB。下文用 `adb` 指代输出的程序。若它不在 PATH 中，
PowerShell 可用 `& "完整路径" devices -l` 调用。

```sh
uv run --no-sync python -c "from adbutils._utils import adb_path; print(adb_path())"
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

游戏已经运行却只截到桌面时，核对渠道包名和[游戏所在的显示屏](references/troubleshooting.md#游戏所在的显示屏)。

## 4. 按目标验证

- 设备离线、连错实例、缺少依赖或收不到首帧时，查[选择顺序、错误表和连接链路](references/troubleshooting.md#按报错定位故障)。连接失败时控制器可能重启共享 ADB 服务，避免打断其他会话。
- Windows 或 macOS 本机模拟器运行中持续无响应时，按[运行中自动重启](references/troubleshooting.md#运行中自动重启)核对适用条件、配置和中断结果。只做连接诊断时保持该功能关闭。
- 需要降低推流开销时，先核对 `emulator.max_fps`，按[性能测量](references/performance.md)比较实际帧率和识别表现。
- 测速或对比模拟器时按[性能测量](references/performance.md)运行[无触控脚本](scripts/measure.py)。原基准程序默认会点击和滑动。
- 已能截图但认错页面或文字时，交给[视觉诊断](../autowsgr-vision/SKILL.md)。

回报确认过的实例、首个失败步骤、修改和复测结果。只需恢复连接时不启动游戏，不附带账号、原始序列号或未脱敏截图。
