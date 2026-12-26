# Agent Guidelines

## 代办用户请求

先按用户目标选取本仓库同一版本的 `SKILL.md`，按需读取其中链接的参考文件。即使客户端没有自动加载技能，也可以直接读取。确认已有环境和授权，实际完成请求并核验结果。只询问无法从现有信息确定且会影响结果的问题。

| 用户目标 | Skill |
| --- | --- |
| 安装或升级 AutoWSGR、设置模拟器、安装战舰少女 R 的 APK、迁移旧配置 | [安装与更新](.agents/skills/autowsgr-setup/SKILL.md) |
| 配置、预览、单次操作、日常调度、出击、决战、停止任务、舰名别名 | [游戏任务](.agents/skills/autowsgr-usage/SKILL.md) |
| 离线计算远征收益、按库存和收取间隔选多队路线、核对远征工作簿 | [远征收益](.agents/skills/autowsgr-expedition/SKILL.md) |
| 核对 OpenWSGR 工程、游戏公告、百科、资料库和社区原帖 | [信源索引](.agents/skills/autowsgr-usage/references/sources.md) |
| 连接或首帧失败、多开连错实例、模拟器测速 | [连接与性能](.agents/skills/emulator-debug/SKILL.md) |
| 截图、OCR、像素标注、舰种与舰名数据、融合回放、决战采样 | [视觉诊断](.agents/skills/autowsgr-vision/SKILL.md) |
| 分析公开 Issue、附件和日志 | [问题分析](.agents/skills/generic-issue-log-analysis/SKILL.md) |
| “发个版”、发布 AutoWSGR Python 后端、编写更新日志、准备 Release PR、核验或恢复发布 | [后端发布](.agents/skills/release-backend/SKILL.md) |

只改配置或分析现成材料时不连设备。区分查看画面与操作游戏，区分本机升级与公开发布。交付时说明实际执行范围、结果与尚未验证的部分。不要在仓库或回复中写入账号凭据。

## 开发环境

复用已有 `.venv` 时，先用其中的解释器确认版本。若要沿用非默认版本，运行 uv 前按[复用已有环境](.agents/skills/autowsgr-setup/references/environment.md#复用已有环境)设置 `UV_PYTHON`。

```bash
git clone git@github.com:OpenWSGR/AutoWSGR.git
cd AutoWSGR
uv sync --extra dev
uv run --extra dev --frozen pre-commit install
```

使用 uv 管理 Python 和依赖。变更依赖时一并提交 `uv.lock`。
调整 `requires-python` 时，确保 Ruff 和 ty 仍按最低支持版本检查，
并同步更新 [.python-version](.python-version) 和 [CI 测试矩阵](.github/workflows/pytest.yml)。

## 提交前检查

提交前通过 [pre-commit](.pre-commit-config.yaml) 检查全仓。Ruff 和 ty 的规则见 [pyproject.toml](pyproject.toml)。

```bash
uv run --extra dev --frozen pre-commit run --all-files
```

如有自动修复，复核差异，重新暂存相关文件后再运行一次。
只检查类型时，运行 `uv run --extra dev --frozen pre-commit run ty --all-files`。

## 处理类型错误

- 优先通过空值检查等方式缩小类型范围。只读容器参数优先使用 `Sequence` 或 `Mapping`。
- `typing.cast` 仅用于测试替身。
- 确需忽略类型诊断时，写明原因。

## 测试

- pytest 默认运行 `tests/unit/`，按被测模块组织，不连接设备。
- 手动验证使用 `tests/manual/ops/`、`tests/manual/ui/` 和 `examples/` 下的脚本。
  运行前确认设备和账号，详见[测试指南](tests/README.md)。

```bash
uv run --extra dev --frozen pytest
```

## 约定式提交（Conventional Commits）

提交信息和 PR 标题使用约定式提交格式，正文可选。

```
<type>(<scope>): <简短描述>

<正文>
```

常用类型：

- `feat`：新功能
- `fix`：修复
- `build`：构建系统或依赖变更
- `docs`：文档
- `style`：不影响代码逻辑的格式调整
- `refactor`：重构
- `test`：测试

示例：

```
build(python): migrate from setuptools to hatchling

- Replace setuptools with hatchling as build backend
- Remove obsolete MANIFEST.in
```

## 构建与打包

- Build backend：**hatchling**
- 包数据（图片、YAML、JAR 等）位于 `autowsgr/data/`，由 hatchling 自动包含，无需 `MANIFEST.in`

```bash
uv build
```

## 文档

- [用户文档](docs/usage/README.md)说明能做什么、怎样表达目标、需要用户决定的事项与结果边界。用户可直接复制请求，无需理解命令和配置。
- 安装、用法与排障的具体操作维护在 [.agents/skills](.agents/skills/)。`SKILL.md` 使用中文正文，开头只写 `name` 和 `description`，保留触发场景、决策和验收。平台差异、示例与分支流程放在 `references/`，从入口直接链接。
- Agent 可执行的命令行脚本放在所属技能的 `scripts/`，从仓库根目录按文件路径运行。共用逻辑放在 [autowsgr](autowsgr/)，需要人工操作的 GUI 工具放在 [tools](tools/)。补充新工具时写明输入、运行条件、副作用和验证方式。维护脚本或配置时在同一改动中更新相应技能、示例与测试。架构、设计依据与开发契约保留在 [docs](docs/README.md)。

## ShiinaKuroko Fork 分支管理

本仓库的个人 Fork 为 `https://github.com/ShiinaKuroko/AutoWSGR.git`。后续 Agent
必须遵守以下分支职责，不得自行改变分支用途：

- `main` 只用于同步 `OpenWSGR/AutoWSGR:main`，禁止在该分支直接开发、提交或推送功能代码。
- `ShiinaKuroko` 是个人 Fork 的最新开发分支，经过验证的最新代码才允许推送到这里。
- `backup/YYYYMMDD-<short-sha>` 是版本备份分支。每次更新 `ShiinaKuroko` 前，先创建一个指向更新前稳定提交的备份；完成更新后，再创建一个指向新稳定提交的备份，最多保留两个备份分支。
- 备份分支一旦创建不得移动、覆盖或追加提交。超过两个备份时，只删除最旧的备份分支，不删除当前备份和上一个备份。
- Agent 临时分支、worktree 分支和实验分支不得直接推送到 `main` 或冒充 `ShiinaKuroko`；任务完成后应删除不再需要的临时远程分支。
- 推送前必须确认工作树、提交范围和目标分支：`git status --short --branch`、`git diff --check`、`git log --oneline -5`。
- 推送最新代码前必须先创建备份，并使用 `git push --force-with-lease` 更新 `ShiinaKuroko`，禁止无条件 `--force`。
- 任何删除远程分支的操作都必须先列出将被删除的分支、提交和原因；禁止删除 `main`、`ShiinaKuroko` 或未明确授权的分支。
- 新功能必须在独立分支或 worktree 中开发，完成测试后才能合并或推送到 `ShiinaKuroko`。
- 本地独立开发分支只能用于编码、测试和审查，禁止直接推送到 Fork 的任何发布分支。
- 本地独立分支完成后，必须将已验证提交合并、cherry-pick 或 rebase 整理到本地 `ShiinaKuroko` 分支；只有本地 `ShiinaKuroko` 分支允许执行 `git push origin ShiinaKuroko`。
- 不得执行 `git push origin <local-feature-branch>` 作为发布流程；远程临时分支如确有协作需要，必须获得明确授权，并不得替代 `ShiinaKuroko` 发布入口。
- 推送前必须确认当前分支为本地 `ShiinaKuroko`，且 `git log origin/ShiinaKuroko..ShiinaKuroko` 只包含本次计划发布的提交。
- 后端发布至少执行 `pytest -q` 和 `git diff --check`；无法执行的检查必须在交付说明中明确记录。
