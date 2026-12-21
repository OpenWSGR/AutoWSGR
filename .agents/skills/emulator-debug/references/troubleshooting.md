# 模拟器连接排查表

## 确认厂商实例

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

## 运行中自动重启

仅在用户允许中断目标实例时开启。把以下字段合入实际使用的 `emulator` 段，替换为核实过的厂商和序列号。

```yaml
emulator:
  type: 雷电
  serial: emulator-5556
  auto_restart: true
```

| 平台与类型 | `serial` 示例 | 核对条件 |
| --- | --- | --- |
| Windows 雷电，`type: 雷电` | `emulator-5556` 或 `127.0.0.1:5557` | 标准端口对应实例 1，用 `ldconsole.exe list2` 核对编号，虚拟机进程须监听对应的 ADB 端口 |
| Windows MuMu，`type: MuMu` | `127.0.0.1:16416` | 用 `MuMuManager.exe info -v all` 或 `mumu-cli.exe info -v all` 确认实际端口、编号和进程 |
| macOS MuMu，`type: MuMu` | `127.0.0.1:16384` | 用应用包内的 `Contents/MacOS/mumutool info all` 核对 `adb_port`、`index`、`pid` 和运行状态 |
| Windows 或 macOS 的 Google AVD，`type: 其他` | `emulator-5578` | 确认本机 QEMU 持有控制台端口，`adb -s emulator-5578 emu avd name` 返回目标实例名和 `OK` |
| Windows 蓝叠 5 或 macOS 蓝叠 Air，`type: 蓝叠` | `127.0.0.1:5555` | 播放器进程必须带唯一的 `--instance` 名称，且自己监听指定 ADB 端口 |

- 仅使用本机 ADB 服务。自动检测路径失败时，Windows 的 `path` 填与管理工具同目录的程序绝对路径，蓝叠填 `HD-Player.exe` 的绝对路径。Mac 填包含工具的 `.app` 绝对路径。AVD 无需填写路径。
- 蓝叠会结束指定播放器进程再按原实例名启动，未保存的内容可能丢失。端口由辅助进程代理、权限不足、实例不明确时，保持关闭。禁止按进程名批量结束。
- 云手机、真机、远程 ADB 和 WSL 不支持自动重启。多开时请按[平台说明](../../autowsgr-setup/references/platforms.md)核实厂商和序列号，避免将同名端口当作设备身份。重启前后须保持序列号不变。
- 默认 `auto_restart: false`。启用后首次连接必须成功。运行中断流或长时间没有新帧才会探测，
  静止画面、游戏卡住但 Android 正常响应、初连失败都不会单独触发重启。
- 每次连接最多请求一次重启。看到 `EmulatorRestartedError` 表示新系统和视频流已就绪，原操作已中断。
  分别核实设备、游戏页面和任务进度。若启动超时、身份变化或新首帧失败，核对目标后重新连接。

## 自动选择设备的顺序

控制器优先使用显式传入的序列号。通过配置调用 `resolve_serial()` 时，按以下顺序处理。

1. 配置已有 `serial`，直接使用。这也包括加载配置时补全的默认值。
2. 只有一台设备在线，选中该设备。没有设备在线时抛出 `EmulatorConnectionError`。
3. 多台在线时，若只有一台与 `type` 匹配，选中该设备。
4. 仍无法确定时，交互终端会提示选择。非交互环境会报错，需显式设置 `emulator.serial`。

[设备探测代码](../../../../autowsgr/emulator/detector.py) 依据序列号格式推断类型。以下是常见示例。

| 序列号示例 | 推断结果 |
| --- | --- |
| `emulator-5554` | 推断为雷电，MuMu 和 Google AVD 也可能使用该序列号 |
| `127.0.0.1:16384`、`127.0.0.1:16416` | MuMu |
| `127.0.0.1:62001` | 旧版 MuMu |
| `127.0.0.1:5555`、`127.0.0.1:5565` | 蓝叠 |

## 游戏所在的显示屏

MuMu 开启后台保活时，同一实例的桌面和游戏可能位于不同的 Android 显示屏。确认目标实例后执行以下只读检查。

1. 在[渠道列表](../../../../autowsgr/types.py)中核对 `account.game_app` 对应的包名。用 `adb -s 序列号 shell pidof 包名` 确认游戏进程存在。
2. 在 `adb -s 序列号 shell dumpsys activity activities` 输出中，找该包名对应活动所属的 `Display #N`，优先看已恢复的活动。排查时只记录相关屏号和包名，避免公开完整设备记录。
3. 对照启动日志中的 `display_id`。省略 `emulator.display_id` 或填 `null` 会自动跟踪游戏。若固定了旧编号，先恢复自动选择，再复查同一实例的截图。
4. 如设备拒绝查询，可用已核实的逻辑屏号手动指定 `emulator.display_id`，其中 `0` 固定主屏。不要填 ADB 端口或物理显示器 ID。重启后逻辑屏号可能变化。

直接构造 `ScrcpyController` 且只传序列号时，初次连接默认使用主屏。要验证自动选屏，使用加载账号配置的 `Launcher.connect()` 或显式传入 `package_name`。

## 按报错定位故障

| 报错或现象 | 排查和处理 |
| --- | --- |
| `device 'emulator-5554' not found` | 查 `adb devices -l`，核对实例和在线状态，再更新 `emulator.serial`。 |
| `device '127.0.0.1:16384' not found` | 控制器会尝试连接 TCP 地址。确认目标端口后，手动执行 `adb connect` 检查返回信息。 |
| `未发现已连接的 ADB 设备` | 确认目标模拟器已启动，用 `adb start-server` 启动服务并复查设备列表。 |
| `连接设备失败（共尝试 3 次）` | 查看首次异常。控制器重试时已尝试重启 ADB 服务。核对 ADB 路径、服务端口和设备状态，避免结束其他会话的 ADB 进程。 |
| 无首帧、视频包长度异常或截图超时 | 先确认 ADB 持续在线，再检查 JAR、[视频与控制协议](../../../../docs/architecture/emulator.md#视频与控制协议)及通道占用。确认只是首帧慢时再调整控制器的 `screenshot_timeout`。 |
| `ModuleNotFoundError: cv2` | 按[修复 OpenCV](../../autowsgr-setup/references/environment.md#修复-opencv)恢复共享文件并复测。 |
| `ModuleNotFoundError: retry` | `adbutils` 依赖的 `retry` 模块由 `retry2` 提供。执行 `uv sync --locked --inexact --reinstall-package retry2`。 |

### 从日志追踪连接过程

1. [配置加载](../../../../autowsgr/infra/config.py)解析[模拟器类型](../../../../autowsgr/types.py)和序列号。
   [Launcher.connect()](../../../../autowsgr/scheduler/launcher.py) 创建控制器。
2. [ScrcpyController.connect()](../../../../autowsgr/emulator/controller/scrcpy.py) 确定序列号，仅对 TCP 地址执行连接，
   再通过 `adbutils.adb.device()` 取得设备并用 `window_size()` 查询分辨率。
3. 控制器将内置的 [scrcpy-server.jar](../../../../autowsgr/data/bin/scrcpy-server.jar) 推送到 `/data/local/tmp/`，
   通过 `app_process` 启动服务端。JAR 版本应与 `_SCRCPY_SERVER_VERSION` 一致。
4. 控制器连接视频通道，读取握手字节，再连接控制通道。PyAV 解码 H.264 首帧后连接才算完成，默认等待 10 秒。
