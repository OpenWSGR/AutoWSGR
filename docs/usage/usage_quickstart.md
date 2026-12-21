# 安装、更新与排障

## 让 Agent 一键配置

把这段话发给能操作目标电脑的 Agent。已有仓库就直接在项目里发。

> 请帮我装好 AutoWSGR、模拟器和战舰少女 R。优先复用本机环境，没有仓库就从 https://github.com/OpenWSGR/AutoWSGR 获取。按仓库 AGENTS.md 里的安装技能执行，缺少选择时再问我。验证安装并告诉我用了哪个实例和渠道，登录我自己来。

同一台电脑有多个实例时，可以直接指定名称。游戏渠道要与原账号一致，支持官服、小米和应用宝。官服可自动下载，其他渠道可能需要你提供对应安装包。系统授权、协议和重启等决定由你确认。

## 准备环境

源码版支持 Python 3.12–3.14，默认 3.12。Agent 会检查环境并补齐依赖。游戏运行面向 Windows 和 macOS。使用 WSL 时模拟器运行在 Windows 宿主机，原生 Linux 暂不支持启动游戏。

### 连接模拟器

Windows x64 新装推荐顺序为 **MuMu → Google Android Emulator（AVD）→ 雷电 → 蓝叠 5**。希望无窗口启动或固定端口时可优先选 AVD。Apple 芯片 Mac 首选 AVD，其次是 MuMu、蓝叠 Air。可用的已安装选项优先列出。详见[平台选择](../../.agents/skills/autowsgr-setup/references/platforms.md#模拟器)。

## 使用 Windows 图形界面

Windows 10/11 x64 也可选独立的 [AutoWSGR-GUI](https://github.com/yltx/AutoWSGR-GUI/releases/latest)。告诉 Agent “我想用图形界面，帮我检查现有后端能不能复用”，它会按[图形界面说明](../../.agents/skills/autowsgr-setup/references/platforms.md#windows-图形界面)核对。

## 第一次运行

安装验收只检查环境、目标设备、游戏包和配置。你自行打开游戏、完成资源更新并登录后，可以说“看一眼现在是不是母港，别点屏幕”。确认实例正确后，再选择[要执行的任务](tasks.md)。安装工具新建的日常配置只收取并重新派遣远征，已有配置可能不同。

## 更新

> 帮我升级 AutoWSGR，保留个人配置和计划，检查旧舰种、船卡和满仓设置。完成后给我预览，不要自动恢复挂机。

[安装技能](../../.agents/skills/autowsgr-setup/SKILL.md)涵盖环境验收和[旧配置迁移](../../.agents/skills/autowsgr-setup/references/update.md)。已有任务时请说明能否中断。

## 常见问题

使用 Windows 雷电、Windows 或 macOS 上的 MuMu、Google Android Emulator 或蓝叠时，
可以要求「只在模拟器持续无响应时重启指定实例」。蓝叠会先结束目标进程，可能丢失未保存的内容。
[自动重启](../../.agents/skills/emulator-debug/references/troubleshooting.md#运行中自动重启)默认关闭。
开启后，每次连接最多重启一次。设备恢复后，能否重新进入游戏和继续任务取决于各流程的处理方式。

连错实例、截图超时或运行慢时，请 Agent [排查连接和性能](../../.agents/skills/emulator-debug/SKILL.md)。有报错或误读时，说明出错阶段并提供脱敏材料。Agent 可检查[文字与舰船识别](../../.agents/skills/autowsgr-usage/references/recognition.md)或[离线分析截图](../../.agents/skills/autowsgr-vision/SKILL.md)。
