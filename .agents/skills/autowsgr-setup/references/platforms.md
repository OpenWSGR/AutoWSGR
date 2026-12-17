# 平台步骤

## 工具与源码

先检查系统版本、CPU 架构、磁盘空间和已有安装。使用用户选定的版本或渠道。需要系统授权、接受协议、开通付费服务或重启时先交给用户处理。不要关闭系统保护。

- **Windows**：用 PowerShell 查 `Get-Command uv,git -ErrorAction SilentlyContinue`。缺 uv 可执行 `winget install --id astral-sh.uv -e`。
- **macOS**：检查 `uname -m`，Rosetta 下还要确认实际芯片。用 `command -v uv` 查安装，已有 Homebrew 时缺 uv 执行 `brew install uv`。
- 没有上述包管理器时，按 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/) 使用对应平台的独立安装器。刷新 PATH 后用 `uv --version` 复验，无须另装全局 Python。
- 已有源码就进入含 `pyproject.toml`、`uv.lock` 的根目录。否则按用户指定的协议克隆 [仓库](https://github.com/OpenWSGR/AutoWSGR)，SSH 可用时执行 `git clone git@github.com:OpenWSGR/AutoWSGR.git`，也可执行 `git clone https://github.com/OpenWSGR/AutoWSGR.git`。无 Git 时解压 [仓库源码](https://github.com/OpenWSGR/AutoWSGR/archive/refs/heads/main.zip) 到新目录。
- **WSL**：优先在 Windows 宿主完成全流程。用户指定 WSL 时模拟器仍在 Windows 上，确认 WSL 可达的 ADB 地址和模拟器路径。原生 Linux 暂不支持启动，不能伪造系统类型。Intel Mac 不安装仅支持 Apple Silicon 的模拟器。特殊架构先验证依赖能安装和厂商兼容性。

## Windows 图形界面

Windows 10/11 x64 上，用户选择图形界面时从独立项目的[稳定版发布页](https://github.com/yltx/AutoWSGR-GUI/releases/latest)取得安装包，核对[兼容版本](https://github.com/yltx/AutoWSGR-GUI#安装与运行)。在「设置」核对模拟器和 ADB 地址。

- 默认 `managed` 首次联网安装配套后端。选择 `external` 复用兼容环境时，指定源码目录和其中的 `.venv\Scripts\python.exe`。
- 安装阶段验证后端与设备配置即可。用户另行要求运行时，按[使用技能](../../autowsgr-usage/SKILL.md)核对范围，在「计划」保存舰队与策略，在「作战」核对队列和次数后再启动。

## 模拟器

在询问用户前补查 Windows 的卸载注册表、开始菜单和进程，或 macOS 的 `/Applications`、`~/Applications`。组内推荐顺序如下，已安装优先。

| 平台 | 候选和安装来源 |
| --- | --- |
| Windows x64 | [MuMu](https://mumu.163.com/download/) → [Google Android Emulator](https://developer.android.com/studio/run/emulator)（[AVD 配置清单](#windows-上的-android-emulator)）→ [雷电](https://www.ldmnq.com/) → [蓝叠 5](https://www.bluestacks.com/) |
| Apple Silicon Mac | [Android Emulator](https://developer.android.com/studio/run/emulator)（[AVD 配置清单](#mac-上的-android-emulator)）→ [MuMu](https://mumu.163.com/download/) → [蓝叠 Air](https://www.bluestacks.com/mac) |

Windows 日常使用优先 MuMu，需要从启动时就无窗口或固定端口时优先 AVD，内存紧张可试雷电。蓝叠 5 保留为备选。用户已指定 Windows 云手机时，使用 `--emulator 云手机` 和服务商提供的实际 ADB 序列号，确认设备已在线并允许 scrcpy，不代为开关机。

只安装选中且缺失的产品，从官网下载并核对发布者和系统签名，跳过可选捆绑。新建实例用 16:9 横屏（建议 1280×720），保留已有兼容分辨率。只开本地 ADB。Windows 未开启虚拟化时，说明阻塞并交由用户处理固件或重启。

- 雷电可用安装目录下的 `ldconsole.exe list2` 核对实例，从设置开启本地 ADB。
- MuMu 用 [Windows 设备诊断](https://mumu.163.com/help/20240807/40912_1073151.html) 或 [Mac 工具菜单](https://mumu.163.com/mac/tutorials/connect-adb.html) 查端口。Windows 也可用 [`MuMuManager.exe info -v 0`](https://mumu.163.com/help/20240807/40912_1170006.html) 查询运行中的设备，将 `0` 换成所选编号，按返回的 `adb_host_ip` 和 `adb_port` 填写本地地址。Mac 可用 [`brew install --cask mumuplayer`](https://formulae.brew.sh/cask/mumuplayer) 安装，在应用包的 `Contents/MacOS` 下用 `./mumutool info all` 查看，`./mumutool open 编号` 打开已选实例。
- 蓝叠从设置查看 Android 调试桥和端口，参见 [蓝叠 5 说明](https://support.bluestacks.com/hc/en-us/articles/23925869130381)。以当前版本实际提供的本地 ADB 为准。

Windows 上的 `emulator-5554` 可能指向雷电、MuMu 或 AVD。同一实例也可能同时出现在 `adb devices -l` 的两行。可用 `adb -s 序列号 shell cat /proc/sys/kernel/random/boot_id` 比对本次启动标识，核对目标后再写入 `serial`。重启后重新确认。

### Windows 上的 Android Emulator

1. `--list-emulators` 只检测 `emulator.exe`。依次检查 `ANDROID_HOME`、`ANDROID_SDK_ROOT`、`%LOCALAPPDATA%\Android\Sdk` 下的 `emulator` 目录和 `PATH`。缺少组件时用 [Android Studio](https://developer.android.com/studio) 的 SDK Manager 安装 Android Emulator 和 Platform-Tools。
2. 在 SDK 的 `emulator` 目录用 PowerShell 运行 `.\emulator.exe -accel-check`，确认 [Windows Hypervisor Platform（WHPX）](https://developer.android.com/studio/run/emulator-acceleration) 可用。用 `.\emulator.exe -list-avds` 检查已有实例。
3. 已有 Android 14（API 34）或 Android 15（API 35）的 Google APIs `x86_64` 实例时，先核对配置并复用。缺少合适实例时，在 [Device Manager](https://developer.android.com/studio/run/managing-avds) 新建普通手机（Phone），建议选 Android 14、Google APIs、`x86_64`，配置 1280×720 横屏、240 DPI、4 核、3072 MB 内存、16 GB 内部存储，图形选 Hardware。
4. 先启动所选 AVD。需要无窗口运行或避开其他模拟器的端口时，可用 [启动参数](https://developer.android.com/studio/run/emulator-commandline) 指定空闲的偶数端口，例如 `.\emulator.exe -avd 实例名 -no-window -port 5578`，同时确保相邻的 5579 空闲。
5. 用 `adb devices -l` 查在线设备，再用 `adb -s emulator-5578 emu avd name` 核对实例名。安装工具传 `--emulator 其他 --serial emulator-5578`，两处都要替换为实际序列号，无需 `adb connect`。

### Mac 上的 Android Emulator

Apple 芯片 Mac 上，战舰少女 R 专用 AVD 选**普通手机（Phone）**。创建前按表设置，启动后和排障时按表核对。已有实例先只读检查，保留可用配置和数据。

| 项目 | 新建推荐 | 验收与排障 |
| --- | --- | --- |
| 镜像 | Android 14（API 34），Google APIs，`arm64-v8a` | `config.ini` 中的 `tag.id=google_apis`，以及 `getprop ro.build.version.sdk`、`getprop ro.product.cpu.abi` |
| [虚拟化](https://developer.android.com/studio/run/emulator-acceleration) | macOS 内置 Hypervisor.Framework | Mac 上的 `-accel-check` 应返回 `0` 和 `Hypervisor.Framework` |
| CPU / 内存 | 4 核、3072 MB | `config.ini` 中的 `hw.cpu.ncore` 和 `hw.ramSize` |
| 存储 | 16 GB 内部存储（Internal Storage） | 更新前用 `df -h /data` 查总量和余量，SD 卡容量不计入 |
| 画面 | 1280×720 横屏、240 DPI | `wm size`、`wm density` 核对有效值，有 Override 时以它为准 |
| 窗口 | 关闭 Freeform 和强制调整应用大小 | `settings get global enable_freeform_support` 和 `settings get global force_resizable_activities` 均不应为 `1` |
| [图形](https://developer.android.com/studio/run/emulator-troubleshooting) | GPU 选 Hardware（`host`），专用实例关闭 Vulkan | `dumpsys SurfaceFlinger` 的 `GLES:` 行应显示 Apple GPU，另查下方实例参数 |

#### 检查环境

`--list-emulators` 只检测程序，Rosetta 下可能漏报。用 [Android Studio](https://developer.android.com/studio) 的 SDK Manager 补齐 Android Emulator 和 Platform-Tools，再从终端检查虚拟化和已有实例。

```sh
SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
"$SDK/emulator/emulator" -accel-check
"$SDK/emulator/emulator" -list-avds
```

#### 新建与启动

1. 缺少合适实例时，在 [Device Manager](https://developer.android.com/studio/run/managing-avds) 自定义手机硬件，按表设置分辨率，选 Landscape，在高级设置中分配内存和内部存储。
2. 仅对已关机的游戏专用 AVD，用 **Show on Disk** 打开目录，备份 `config.ini`。确认 `hw.lcd.density=240`、`hw.gpu.enabled=yes`、`hw.gpu.mode=host`，设置 `hw.featureflags=-Vulkan`。保留其他标志，用逗号分隔。依赖 Vulkan 的应用可能受影响。

用实际名称替换示例名。以下命令保留 OpenGL ES 硬件加速并[冷启动](https://developer.android.com/studio/run/emulator-commandline)，避免载入旧快照。实例已运行时跳过此步。

```sh
"$SDK/emulator/emulator" -avd AutoWSGR_API_34 -gpu host -feature -Vulkan -no-snapshot-load
```

#### 验收与排障

另开终端，用 `adb devices -l` 查在线序列号，替换下列示例中的 `emulator-5554`。找不到 `adb` 时用 SDK 的 `platform-tools/adb`。

- 用 `adb -s emulator-5554 emu avd name` 核对实例，`adb -s emulator-5554 emu avd path` 定位目录。登录闪退时先查 `hardware-qemu.ini` 中的 `host` 和 `-Vulkan`，只读不改。
- 表中安卓命令通过 ADB 运行，例如 `adb -s emulator-5554 shell wm size`。竖屏或小窗先查画面和窗口两行。
- 安装工具传 `--emulator 其他 --serial emulator-5554`。AVD 无需 `adb connect`，运行 AutoWSGR 前先启动实例。

## ADB 与游戏

1. 运行 `uv run --no-sync python -c "from adbutils._utils import adb_path; print(adb_path())"`。可复用模拟器自带的 ADB，缺失时安装 [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools)。非 PATH 下的可执行文件用当前终端的 `ADBUTILS_ADB_PATH` 指定，下文 `adb` 均指这个程序。
2. TCP 实例用 `adb connect 127.0.0.1:实际端口`，通过 `adb devices -l` 核对目标状态为 `device`。用 `adb -s 序列号 shell getprop sys.boot_completed` 等到返回 1。不要猜端口或选择旁边的 USB 真机。
3. 渠道以所选实例的安装状态和用户选择为准，包名取自 [GameAPP](../../../../autowsgr/types.py)。不根据配置默认值自动选服。
4. 官服由工具从 [战舰少女 R 官网](https://www.jianniang.com/index.html) 解析当前下载地址。自动下载失败时用宿主浏览器选择“官网下载”，核对来源后传 `--apk`。小米或应用宝先在宿主浏览器尝试从 [小米应用商店](https://app.mi.com/details?id=com.hoolai.zjsnr.mi) 或 [应用宝](https://sj.qq.com/appdetail/com.tencent.tmgp.zhanjian2) 获取对应的单个 APK，无法取得时请用户提供可信的本地安装包，不改用其他渠道。大文件下载前核对主机临时目录和模拟器剩余空间。
