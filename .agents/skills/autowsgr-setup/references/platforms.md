# 平台步骤

## 工具与源码

先检查系统版本、CPU 架构、磁盘空间和已有安装。使用用户选定的版本或渠道。需要系统授权、接受协议、开通付费服务或重启时先交给用户处理。不要关闭系统保护。

- **Windows**：用 PowerShell 查 `Get-Command uv,git -ErrorAction SilentlyContinue`。缺 uv 可执行 `winget install --id astral-sh.uv -e`。
- **macOS**：检查 `uname -m`，Rosetta 下还要确认实际芯片。用 `command -v uv` 查安装，已有 Homebrew 时缺 uv 执行 `brew install uv`。
- 没有上述包管理器时，按 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/) 使用对应平台的独立安装器。刷新 PATH 后用 `uv --version` 复验，无须另装全局 Python。
- 已有源码就进入含 `pyproject.toml`、`uv.lock` 的根目录。否则用 `git clone https://github.com/OpenWSGR/AutoWSGR.git`，或无 Git 时解压 [仓库源码](https://github.com/OpenWSGR/AutoWSGR/archive/refs/heads/main.zip) 到新目录。
- **WSL**：优先在 Windows 宿主完成全流程。用户指定 WSL 时模拟器仍在 Windows 上，确认 WSL 可达的 ADB 地址和模拟器路径。原生 Linux 暂不支持启动，不能伪造系统类型。Intel Mac 不安装仅支持 Apple Silicon 的模拟器。特殊架构先验证依赖能安装和厂商兼容性。

## 模拟器

在询问用户前补查 Windows 的卸载注册表、开始菜单和进程，或 macOS 的 `/Applications`、`~/Applications`。组内推荐顺序如下，已安装优先。

| 平台 | 候选和安装来源 |
| --- | --- |
| Windows x64 | [雷电](https://www.ldmnq.com/) → [MuMu](https://mumu.163.com/download/) → [蓝叠 5](https://www.bluestacks.com/) |
| Apple Silicon Mac | [MuMu](https://mumu.163.com/download/) → [蓝叠 Air](https://www.bluestacks.com/mac) |

只为选中且缺失的产品下载对应平台的官方安装包，核对发布者和系统签名，按安装界面完成安装，跳过可选捆绑。Mac 已有 Homebrew 时也可用 [`brew install --cask mumuplayer`](https://formulae.brew.sh/cask/mumuplayer)。首次启动等待安卓镜像装好，缺实例才新建。从模拟器管理器设置横屏 16:9（新实例建议 1280×720），保留已有兼容分辨率。只开本地 ADB，无需远程调试。虚拟化未开启时说明具体阻塞，交由本人处理固件或系统重启。

- 雷电可用安装目录下的 `ldconsole.exe list2` 核对实例，从设置开启本地 ADB。
- MuMu 用 [Windows 设备诊断](https://mumu.163.com/help/20240807/40912_1073151.html) 或 [Mac 工具菜单](https://mumu.163.com/mac/tutorials/connect-adb.html) 查实际端口。Mac 也可在应用包的 `Contents/MacOS` 下用 `./mumutool info all` 查看，`./mumutool open 编号` 打开已选实例。
- 蓝叠从设置查看 Android 调试桥和端口，参见 [蓝叠 5 说明](https://support.bluestacks.com/hc/en-us/articles/23925869130381)。以当前版本实际提供的本地 ADB 为准。

## ADB 与游戏

1. 运行 `uv run --locked python -c "from adbutils._utils import adb_path; print(adb_path())"`。可复用模拟器自带的 ADB，缺失时安装 [Android SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools)。非 PATH 下的可执行文件用当前终端的 `ADBUTILS_ADB_PATH` 指定，下文 `adb` 均指这个程序。
2. TCP 实例用 `adb connect 127.0.0.1:实际端口`，通过 `adb devices -l` 核对目标状态为 `device`。用 `adb -s 序列号 shell getprop sys.boot_completed` 等到返回 1。不要猜端口或选择旁边的 USB 真机。
3. 渠道以所选实例的安装状态和用户选择为准，包名取自 [GameAPP](../../../../autowsgr/types.py)。不根据配置默认值自动选服。
4. 官服由工具从 [战舰少女 R 官网](https://www.jianniang.com/index.html) 解析当前下载地址。自动下载失败时用宿主浏览器选择“官网下载”，核对来源后传 `--apk`。小米或应用宝先在宿主浏览器尝试从 [小米应用商店](https://app.mi.com/details?id=com.hoolai.zjsnr.mi) 或 [应用宝](https://sj.qq.com/appdetail/com.tencent.tmgp.zhanjian2) 获取对应的单个 APK，无法取得时请用户提供可信的本地安装包，不改用其他渠道。大文件下载前核对主机临时目录和模拟器剩余空间。
