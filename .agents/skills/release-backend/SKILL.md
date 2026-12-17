---
name: release-backend
description: 为 AutoWSGR Python 后端准备版本变更、通过上游 main 发布到 PyPI 和 GitHub Release、验证产物或恢复中断的发布。适用于后端发版、补发、版本号升级和发布故障。用户在本机更新安装时使用 autowsgr-setup。
---

# 发布 AutoWSGR 后端

区分准备版本、实际发布、查状态与补发。只做用户请求的阶段。上游 `OpenWSGR/AutoWSGR` 的 `main` 变更 [autowsgr/__init__.py](../../../autowsgr/__init__.py) 会触发公开发布。未授权发布时不要合入这个文件的变更、重跑发布任务或创建标签。

## 准备版本

1. 核对上游、分支、目标提交和版本范围。待发布功能应已进入上游 `main`。从最新主线建独立分支，按[仓库约定](../../../AGENTS.md)准备开发环境与提交钩子。
2. 新版只修改 `autowsgr/__init__.py` 的 `__version__`。[Hatch 配置](../../../pyproject.toml)动态读取该值。修复升补丁位，新功能升次版本，破坏兼容升主版本。已存在的同版本发布先走[状态核对与补发](references/recovery.md)。
3. 推送前在仓库根目录完成所有检查。自动修复后复核、重新暂存并复跑。另查 `git diff --cached --check` 和相对目标分支的完整差异。

```sh
uv run --extra dev --frozen pre-commit run --all-files
uv run --extra dev --frozen pytest -q
git diff --check
uv build
```

## 发布与验收

1. 通过 PR 合入上游 `main`，先确认 [Lint](../../../.github/workflows/lint.yml) 和 [Pytest](../../../.github/workflows/pytest.yml) 已通过。[发布流程](../../../.github/workflows/release.yml)独立触发，记录实际合入 SHA，跟踪对应的 `Release & Publish` 运行。标签与 Release 由流水线创建。
2. 核对 [PyPI](https://pypi.org/project/autowsgr/) 的 wheel、sdist 文件名和 SHA-256 与已验证产物一致，检查 [GitHub Releases](https://github.com/OpenWSGR/AutoWSGR/releases) 的 `vX.Y.Z` 正式发布及其标签所指提交。出现不一致先读[恢复说明](references/recovery.md)，不要手动补传。
3. 将下方版本替换为已发布版本，隔离安装并比对两处输出。汇报版本、实际提交、检查结果、发布链接和任何未完成项。

```sh
uv run --isolated --no-project --with "autowsgr==X.Y.Z" python -I -c "import autowsgr; from importlib.metadata import version; print(autowsgr.__version__, version('autowsgr'))"
```
