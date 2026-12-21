# 模拟器连接层

> 返回 [架构概述](README.md)

本文档描述 AutoWSGR 如何连接和控制 Android 模拟器。

---

## 双层架构

```
┌───────────────────────────────────────┐
│  AndroidController (协议/接口)         │  截图 + 触控 + 应用管理
│    └─ ScrcpyController (实现)         │  基于 scrcpy 协议
├───────────────────────────────────────┤
│  EmulatorProcessManager (抽象)        │  进程启停
│    ├─ WindowsEmulatorManager          │  注册表路径查找
│    ├─ MacEmulatorManager              │
│    └─ LinuxEmulatorManager            │
├───────────────────────────────────────┤
│  detector.py                          │  ADB 设备自动检测
└───────────────────────────────────────┘
```

---

## AndroidController 协议

**文件**: `autowsgr/emulator/controller/__init__.py`

所有设备操作通过此协议访问，上层代码不关心具体实现。

```python
class AndroidController(Protocol):
    def connect() -> DeviceInfo
    def disconnect() -> None
    def screenshot() -> np.ndarray        # HxWx3, RGB, uint8
    def click(x: float, y: float) -> None # 归一化坐标 (0-1)
    def swipe(x1, y1, x2, y2, duration) -> None
    def key(key_code: int) -> None
    def input_text(text: str) -> None
    def is_app_running(package: str) -> bool
    def start_app(package: str, activity: str) -> None
    def stop_app(package: str) -> None
```

### 坐标体系

所有坐标使用 **归一化相对值**（0.0 ~ 1.0）：

- `(0.0, 0.0)` = 左上角
- `(1.0, 1.0)` = 右下角
- `(0.5, 0.5)` = 屏幕正中

这使得代码不依赖具体分辨率，模板图片采集基准为 960x540。

### 截图格式

`screenshot()` 返回 `numpy.ndarray`：

- 形状: `(H, W, 3)` — 高度 x 宽度 x 3通道
- 通道顺序: **RGB**（非 OpenCV 默认的 BGR）
- 数据类型: `uint8`

### 等待新帧

`capture_frame()` 返回最近的 `CapturedFrame`。反复读取同一帧不会更新序号或时间。
已知序号时可调用 `ctrl.wait_for_new_frame(frame, timeout=0.5, stop_event=stop)`，
取得同一流中序号更大的帧或新流的最新帧。允许跳号，静态画面超时或取消返回 `None`。
仅实现截图的控制器没有帧序号，调用方仍按原间隔读取并验证页面。

scrcpy 在发布、结束或重建视频流时唤醒所有读者。首帧握手独立于后续更新通知。
超时为零时只检查缓存，正常等待保留显示屏检测及连接恢复。超时约束等帧时间，
正在执行的 ADB 调用和重连仍有各自的超时。主动断开及模拟器重启会中止原请求。
`stream_id` 变化表示视频流已更换，需要重新判断操作目标。
`captured_at` 是本地解码发布时间，序号更新也可能是相同画面，操作结果仍需核对页面。

---

## ScrcpyController

**文件**: `autowsgr/emulator/controller/scrcpy.py`

基于 scrcpy 协议的 `AndroidController` 实现。通过 ADB 推送随包分发的 `scrcpy-server.jar` 到设备，
再分别建立视频和控制连接，用于获取截图和发送输入。用户无需另装 scrcpy 桌面客户端。

### 构造

```python
ctrl = ScrcpyController(
    serial='emulator-5554',   # ADB serial，可为 None (自动检测)
    config=emulator_config,    # EmulatorConfig
    package_name='com.huanmeng.zhanjian2',  # 按游戏包名选择显示屏
)
ctrl.connect()  # → DeviceInfo(resolution, device_name)
```

### MuMu 等多显示屏模拟器

新版 MuMu 可能将游戏放在独立的 Android 显示屏上，而 0 号屏仍显示启动器。
`Launcher` 会传入账号渠道的游戏包名。控制器先检查游戏进程，再从
`dumpsys activity activities` 的逐屏活动列表定位游戏，优先使用已恢复的游戏活动。
进程不存在或逐屏记录中没有该游戏时使用 0 号屏。若查询超时、权限不足或输出无法解析，
保留上次选择的显示屏，初次连接时使用 0 号屏。

启动应用前会先关闭旧视频与触控连接，避免 MuMu 把新活动放到临时镜像屏。
启动后和视频流重连时会重新检测，正常截图期间最多每 2 秒检测一次，
屏幕编号改变时同时重建视频与触控连接。因此无需将某次运行的编号写死。

默认配置使用自动检测，也可为特殊设备手动指定非负的逻辑显示屏编号。

```yaml
emulator:
  display_id: null  # 按游戏包名自动检测，0 表示固定使用默认屏
```

手动编号优先于自动检测。直接使用 `ScrcpyController` 时，在构造函数传入
`package_name`，或通过 `start_app(package)` 设置跟踪的包名。
每次启动 scrcpy server 都分配新的 `scid`，视频和触控连接通过同一套接字名
指向该服务的 `display_id`。重建连接时关闭旧连接、等待解码线程退出并丢弃旧帧。
若重连或手势执行期间发生换屏，控制器会抛出 `EmulatorConnectionError` 并中止原屏输入。
调用方需要重新截图确认页面。同屏重连仍按新尺寸重试一次。

### 连接流程

```
ScrcpyController(serial, config)
       │
       ▼
  connect()
    ├─ serial 为 None → detector.resolve_serial(config)
    ├─ adb connect {serial}
    ├─ 推送 scrcpy-server.jar (从 data/bin/ 加载)
    ├─ 启动 scrcpy server 进程
    ├─ 建立视频连接，读取一个握手字节，再建立控制连接
    └─ 解码首帧后返回 DeviceInfo
```

### 视频与控制协议

控制器与 [scrcpy-server 5.1](https://github.com/Genymobile/scrcpy/releases/tag/v5.1)
配套使用。[上游协议](https://github.com/Genymobile/scrcpy/blob/v5.1/doc/develop.md#protocol)
可能随版本变化。升级时同步核对 JAR、`_SCRCPY_SERVER_VERSION`、启动参数和控制消息编码。

- 视频采用 H.264。保留 `send_dummy_byte=true`，关闭 `send_device_meta` 和 `send_stream_meta`，
  开启 `send_frame_meta`。每包的 12 字节大端帧头包含 8 字节的标志与时间戳和 4 字节的载荷长度。
  解码线程把最新的 SPS/PPS 配置加在每个关键帧前。收到完整视频包即可送给 PyAV，无需等待下一帧。
- 截图返回当前视频流最近一次解码的 RGB 图像，分辨率随解码结果更新。断流、包长无效或解码失败后，
  控制器会在截图或输入时尝试重连。截图过程中发现断流时，丢弃旧流的缓存帧，等待新流的首帧。
  同一次截图中重连后再次断流会抛出 `EmulatorConnectionError`。
  触控和滚轮消息在重连后按首帧更新的尺寸编码，避免服务端丢弃携带旧尺寸的输入。
- 视频读取等待期间定期检查连接是否已关闭，以便系统未及时唤醒读线程时也能退出。
  检查间隔不会截断尚未读完的包，也不替代原有的 ADB 空闲超时。
- `scroll()` 的两个轴仍限制在 `[-1, 1]`。5.1 服务端使用 `[-16, 16]` 的量程，
  发送前先除以 16 再编码为有符号定点数，确保库存扫描等操作的滚动幅度不变。

### 运行中自动重启指定实例

`emulator.auto_restart` 默认关闭。启用时必须明确填写类型和序列号，使用 Windows 或 macOS 本机 ADB。
首次成功解码后，[EmulatorRestart](../../autowsgr/emulator/restart.py) 记录 Android 启动标识、
实例编号或名称和宿主进程 PID。无法验证时连接报错，初连失败不会重启模拟器。

| 模拟器 | 识别和重启方式 |
| --- | --- |
| [Windows 雷电](https://help.ldmnq.com/docs/LDPlayer-ming-ling-hang-kai-fa-zhe-shi-yong-shuo-ming) | 通过 `list2` 确认编号和虚拟机进程，核实 ADB 端口归属后执行 `reboot --index N` |
| [Windows MuMu](https://mumu.163.com/help/20240726/35047_1170006.html) | 查询实际 ADB 端口和进程，执行 `control -v N restart` |
| [macOS MuMu](https://www.mumuplayer.com/help/mac/developer-support-function.html) | 从 `mumutool info all` 取实际编号和进程，执行 `mumutool restart N` |
| [Google Android Emulator](https://developer.android.com/studio/run/emulator-console) | 核对本地 QEMU 进程、控制台端口与 AVD 名称，执行 `adb -s emulator-N emu restart` |
| 蓝叠 5 和蓝叠 Air | 核对播放程序路径、实例参数、进程创建时间和 ADB 监听端口。只结束原进程，确认退出后只传原 `--instance` 名称启动，不附带应用参数 |

1. 截图或输入时发现断流、控制写入失败，或超过 `screenshot_timeout`（默认 10 秒）未收到新帧，
   再探测 Android。静止画面且 ADB 正常时继续使用当前帧。单纯断流沿用 scrcpy 重连逻辑。
2. 连续三次探测无响应后检查宿主 ADB 服务、停止信号和实例身份。仅当目标仍是原进程时，
   按上表请求重启。每次连接最多尝试一次。没有通用的按进程名结束或设备重启兜底。
3. 轮询原序列号，等待新的 `boot_id` 和 `sys.boot_completed=1`，启动等待期限为 120 秒。
   复核实例编号或名称后重新绑定 ADB 和 scrcpy，按配置重新选屏。此路径不重启共享 ADB 服务，不重新选择设备。
4. 收到新首帧后，原请求抛出 `EmulatorRestartedError`（继承 `EmulatorConnectionError`）。
   控制器可接受新请求，旧操作不会自动重放。设备层不启动游戏、不推断任务进度。
   由调用流程决定退出、核对游戏状态或重试。重启或重连失败时抛出连接错误。

---

## 设备检测

**文件**: `autowsgr/emulator/detector.py`

当用户未指定 ADB serial 时，自动检测已连接的设备。

### detect_emulators()

运行 `adb devices`，逐行解析输出，根据 serial 格式推断模拟器类型：

| serial 模式           | 推断类型  |
|----------------------|----------|
| `emulator-NNNN`     | 雷电      |
| `127.0.0.1:16384+`  | MuMu     |
| `127.0.0.1:5555+`   | 蓝叠      |

### resolve_serial(config)

解析最终使用的 serial：

```
config.serial 已指定？ → 直接使用
           │ No
           ▼
  仅检测到 1 个设备？ → 自动选择
           │ No
           ▼
  多设备中类型匹配唯一？ → 自动选择
           │ No
           ▼
  抛出异常 / CLI 提示选择
```

---

## 进程管理

**文件**: `autowsgr/emulator/os_control/`

平台相关的模拟器进程管理。

### 平台差异

| 平台      | 路径查找方式              | 支持的模拟器       |
|-----------|------------------------|--------------------|
| Windows   | 注册表 (`winreg`)       | 雷电、蓝叠、MuMu   |
| macOS     | 固定路径 `/Applications/` | MuMu、蓝叠        |
| Linux/WSL | 未实现                   | -                  |

Windows 注册表路径示例：

- 雷电: `HKLM\SOFTWARE\leidian\{version}\InstallDir`
- 蓝叠: `HKLM\SOFTWARE\BlueStacks_nxt_cn\InstallDir` 或 `HKLM\SOFTWARE\BlueStacks_nxt\InstallDir`
- MuMu: `HKLM\SOFTWARE\...\Uninstall\MuMuPlayer-12.0\UninstallString`

### EmulatorProcessManager 接口

```python
class EmulatorProcessManager(ABC):
    def start() -> None       # 启动模拟器进程
    def stop() -> None        # 停止模拟器进程
    def is_running() -> bool  # 检查进程是否运行

create_emulator_manager(emulator_type, os_type) -> EmulatorProcessManager
```

---

## 与其他模块的关系

- **构造者**: [scheduler](scheduler-and-server.md) 的 `Launcher.connect()` 创建 `ScrcpyController`
- **消费者**: [vision](vision.md) 层通过 `ctrl.screenshot()` 获取截图
- **消费者**: [ui](ui.md) 层通过 `ctrl.click()` / `ctrl.swipe()` 执行触控
- **消费者**: [ops](ops.md) 层通过 `ctrl.start_app()` / `ctrl.stop_app()` 管理游戏进程
- **配置来源**: [context-and-config](context-and-config.md) 的 `EmulatorConfig` 提供连接参数

---

## 开发注意事项

1. **截图性能**: scrcpy 视频流解码有一定延迟，`screenshot()` 返回的是最近一帧。测量方式见[模拟器性能诊断](../../.agents/skills/emulator-debug/references/performance.md)。
2. **连接稳定性**: 手动重启模拟器或自动重启失败后，断开旧连接并重新 `connect()`。
3. **坐标转换**: 所有上层代码使用归一化坐标 (0-1)，`ScrcpyController` 内部按实际分辨率转换为像素坐标
4. **二进制资源**: `scrcpy-server.jar` 打包在 `data/bin/` 中，`pip install` 时随包分发
