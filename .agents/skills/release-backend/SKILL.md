---
name: release-backend
description: 处理 AutoWSGR 的“发个版”、升级后端版本号、编写中文更新日志（Changelog、Release Notes）、准备 Release PR、发布到 PyPI 和 GitHub Releases、验收或补发。本机安装升级使用 autowsgr-setup。
---

# 发布 AutoWSGR 后端

上游 `OpenWSGR/AutoWSGR` 的 `main` 变更 [autowsgr/__init__.py](../../../autowsgr/__init__.py) 会触发公开发布。先按用户请求确定终点。

- 用户在本仓库直接说“发个版”时，发布 AutoWSGR Python 后端。未指定版本号就按变更范围选择，准备 Release PR、自审合入并跟进到验收完成。用户保留审核权时等待其审核。
- 询问发版流程或版本、查看未发布变更或试写说明时，只读核对并返回结果。
- 只要求准备发版或开 Release PR 时，完成下方准备步骤，停在草稿 PR。若用户指定只改本地文件，按指定范围操作。
- 检查或恢复已有版本时，先读[恢复说明](references/recovery.md)。仅在获准补发时重跑任务，不另升版本。

## 准备 Release PR

1. 核对上游、最近一次成功发布的标签、最新 `main` 提交和已有 Release PR。按[撰写更新日志](references/release-notes.md)逐项核对变更、选定版本并撰写中文正文。遇到同版本已发布或发布中断，转到[状态核对与补发](references/recovery.md)。
2. 按[仓库约定](../../../AGENTS.md)从最新主线准备独立分支和工作区。同一 PR 只修改 `autowsgr/__init__.py` 的 `__version__`，新增 [changelog/](../../../changelog/) 下的 `vX.Y.Z.md`。保留历次日志。[Hatch](../../../pyproject.toml) 动态读取版本号。
3. 从仓库根目录运行下列检查。第一条命令只预览本次 GitHub Release 正文。若检查自动修复了文件，复核、重新暂存并复跑。

```sh
uv run --no-project python -I .agents/skills/release-backend/scripts/release_backend.py notes
uv run --extra dev --frozen pre-commit run --all-files
uv run --extra dev --frozen pytest -q
git diff --check
git diff --cached --check
uv build --no-sources
```

4. 创建或更新单提交的 `chore(release): 发布 vX.Y.Z` PR。说明上一个标签、本次基线提交、版本选择依据、日志预览和检查结果。未授权正式发布时交付草稿链接，不合并、不创建标签。

## 发布与验收

发布任务通过 GitHub 的 `pypi` 环境向 PyPI 申请短期上传凭据。首次启用、调整发布来源或遇到授权失败时，先[核对 Trusted Publishing 配置](references/recovery.md#pypi-发布授权)。

1. 自审完整 diff，核对版本、日志、目标仓库和分支。若 `main` 前进，更新基线、补审新增变更并重新验证。确认最终提交的 [Lint](../../../.github/workflows/lint.yml) 和 [Pytest](../../../.github/workflows/pytest.yml) 必过项全绿，转为就绪并 squash 合入上游 `main`。记录合入 SHA，跟踪该提交的 [Release & Publish](../../../.github/workflows/release.yml)。由流水线创建标签及 Release。
2. 核对 [PyPI](https://pypi.org/project/autowsgr/) 的 wheel、sdist 文件名和 SHA-256 与已验证产物一致，检查 [GitHub Releases](https://github.com/OpenWSGR/AutoWSGR/releases) 的正式版标签指向合入 SHA，正文与该提交的 `changelog/vX.Y.Z.md` 一致。出现不一致先读[恢复说明](references/recovery.md)，不要手动补传。
3. 将下方版本替换为已发布版本，隔离安装并比对两处输出。汇报版本、实际提交、检查结果、发布链接和任何未完成项。

```sh
uv run --isolated --no-project --with "autowsgr==X.Y.Z" python -I -c "import autowsgr; from importlib.metadata import version; print(autowsgr.__version__, version('autowsgr'))"
```
