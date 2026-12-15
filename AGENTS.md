# Agent Guidelines

## 开发环境

用户要求一键安装 AutoWSGR、配置模拟器或安装战舰少女 R 时，请按 [安装技能](.agents/skills/autowsgr-setup/SKILL.md) 执行。

复用已有 `.venv` 时，先用其中的解释器确认版本。若要沿用非默认版本，运行 uv 前按[快速入门](docs/usage/usage_quickstart.md#准备环境)设置 `UV_PYTHON`。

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

- 用户文档地址：[docs/usage](docs/usage/README.md)
- 代码变更后同步更新文档，并鼓励在代码中编写注释和文档字符串。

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
