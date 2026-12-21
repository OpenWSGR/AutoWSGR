<div align=center>
<img src="https://raw.githubusercontent.com/OpenWSGR/AutoWSGR/main/docs/logo.png">
</div>

## 项目简介

![Repo Size](https://img.shields.io/github/repo-size/OpenWSGR/AutoWSGR) ![Pypi Version](https://img.shields.io/pypi/v/autowsgr) ![Pypi Downloads](https://img.shields.io/pypi/dm/autowsgr) ![Github Issues](https://img.shields.io/github/issues/OpenWSGR/AutoWSGR) ![Github Last Commit](https://img.shields.io/github/last-commit/OpenWSGR/AutoWSGR) [![Codecov](https://codecov.io/gh/OpenWSGR/AutoWSGR/graph/badge.svg)](https://codecov.io/gh/OpenWSGR/AutoWSGR) [![License](https://img.shields.io/badge/license-OpenWSGR%20Strict%20NC-red.svg)](LICENSE)

用 Python 与 C++ 实现的 战舰少女R 的自动化流水线 & 数据统计一体化脚本, 提供 `WSGR` 游戏级别接口以及部分图像和原子操作接口。

**⚠️ 严正声明：本项目仅供学习交流使用，严禁任何形式的商业行为（包括但不限于代练、脚本售卖、变相收费等）。**

## 用户社群

- [QQ](https://qm.qq.com/q/PEcqOtqZSU)，入群口令本项目 **main 分支最新 [commit hash](https://github.com/OpenWSGR/AutoWSGR/commits/main/)** 前七位。
- [Discord](https://discord.gg/jHMcD7Kh)。

## 安装使用

把这句话发给能在你电脑上操作文件和运行命令的 AI 助手（Agent）。

> 帮我装好 AutoWSGR、模拟器和战舰少女 R。优先用已有环境，如果没有仓库就从 https://github.com/OpenWSGR/AutoWSGR 获取。按仓库的 AGENTS.md 和安装技能操作，验证完告诉我结果。登录我自己来。

登录后可以直接说“帮我看看现在在哪个页面，别点屏幕”，或“只收一次远征并重新派遣，完成后就停”。

[选模拟器或使用 Windows 图形界面](docs/usage/usage_quickstart.md) · [更多任务示例](docs/usage/tasks.md) · [查看 Agent 会做什么](docs/usage/README.md)

[各版本更新日志](changelog/) · [全部历史发布](https://github.com/OpenWSGR/AutoWSGR/releases)

## 参与开发

欢迎有一定 Python 基础的同学加入开发，共同完善这个项目。

您可以实现新的功能，也可以改进现有功能，或者修复 bug。

如果您有好的想法，也可以提出 Issue 或加社群讨论。一些经过讨论确定需要实现的任务在 [Projects](https://github.com/orgs/OpenWSGR/projects/2) 中有列出，你可以从中选择能力之内的项目着手贡献。

开发前请阅读[贡献指南](.github/CONTRIBUTING.md)。架构说明和专题记录见 [文档索引](docs/README.md)。

## 贡献者

<a href="https://github.com/OpenWSGR/AutoWSGR/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=OpenWSGR/AutoWSGR" />
</a>

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=OpenWSGR/AutoWSGR&type=Date)](https://star-history.com/#OpenWSGR/AutoWSGR&Date)

---

## 开源协议与商业化禁止声明 (License)

本项目采用 [OpenWSGR Strict Non-Commercial License](LICENSE) 授权。

**核心红线：**

1. **绝对禁止商业化**：严禁将本项目及其衍生作品用于营利活动。禁止代练收费、脚本整合包售卖。
2. **禁止变相收费**：严禁以“服务器费”、“捐赠”、“工本费”或“入群门槛费”等名义变相收取任何费用。
3. **开源传染性**：基于本项目进行的任何二次开发、修改或再发布的产物，必须**继承本协议**，且**同样禁止任何形式的收费或商业化**。

对于任何违反协议的行为，项目组保留采取包括但不限于公开通报、技术封锁及法律追诉在内的一切权利。

随包分发的第三方组件保留各自的许可证。PP-OCRv6-small 模型采用 [MIT 许可证](autowsgr/data/ocr/ppocr_v6_small/LICENSE)，[WSG-NCC](https://github.com/CV-souryu/WSG-NCC/tree/df8708dba83141310b77038325c6897e238257fb) 舰卡识别引擎采用 [MIT 许可证](licenses/WSG-NCC.LICENSE)，[scrcpy-server 5.1](https://github.com/Genymobile/scrcpy/releases/tag/v5.1) 采用 [Apache License 2.0](licenses/scrcpy-server.LICENSE)。
