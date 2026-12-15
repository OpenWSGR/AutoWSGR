---
name: release-backend
description: 'Release AutoWSGR Python backend to PyPI and GitHub. USE WHEN: bumping backend version, publishing to PyPI, creating backend release, tagging backend build. Includes mandatory local CI check before push.'
---

# Release AutoWSGR Backend

发布 AutoWSGR Python 后端包到 PyPI + 创建 GitHub Release 的完整流程。

## 前置条件

- 已通过 `uv sync --extra dev` 准备 Python 3.12–3.14 开发环境
- `uv run --extra dev --frozen pre-commit install` 已执行
- 所有待发布改动已合并到 `main`

## 发布步骤

### 1. 更新版本号

编辑 `autowsgr/__init__.py`：

```python
__version__ = 'x.y.z'
```

`pyproject.toml` 通过 `[tool.hatch.version]` 指向该文件并动态读取版本号，无需手动编辑。

版本号遵循语义化版本：
- **patch** (x.y.Z): bug 修复、小调整
- **minor** (x.Y.0): 新功能、新 API
- **major** (X.0.0): 破坏性变更

### 2. 本地跑 CI（必须！）

**远端 CI 经常因环境差异失败，必须先在本地确认通过后再推送。**

```bash
# 跑全部 pre-commit 检查（等同 CI lint job）
uv run --extra dev --frozen pre-commit run --all-files

# 运行单元测试并检查补丁
uv run --extra dev --frozen pytest -q
git diff --check

# 确认包能正常构建
uv build
```

常见本地 CI 失败原因及修复：

| 检查项 | 失败原因 | 修复方式 |
|--------|----------|----------|
| `check-shebang-scripts-are-executable` | 有 shebang 的脚本未标记可执行 | `git add --chmod=+x <file>` |
| `ruff-check` | 代码风格/lint 错误 | `uv run --extra dev --frozen pre-commit run ruff-check --all-files` 自动修复；无法自动修复的需手动改 |
| `ty` | 类型错误或过期忽略注释 | `uv run --extra dev --frozen pre-commit run ty --all-files` 查看诊断 |
| `ruff-format` | 格式不规范 | `uv run --extra dev --frozen pre-commit run ruff-format --all-files` |
| `trailing-whitespace` | 行尾空格 | pre-commit 自动修复后 re-add |
| `end-of-file-fixer` | 文件末尾缺换行 | pre-commit 自动修复后 re-add |

#### ruff 常见错误处理策略

- **E402** (import not at top): 把 `_log = get_logger(...)` 移到 import 之后
- **UP042** (str+Enum): 改为继承 `StrEnum`
- **RUF015** (list(...)[0]): 改用 `next(iter(...))`
- **FURB110** (ternary if/else): 改用 `or` 运算符
- **SIM401** (if/else → dict.get): 改用 `.get(key, default)`

**如果 pre-commit 自动修了文件，需要重新 `git add` 再跑一遍（跑两遍是正常的）。**

### 3. 提交版本变更

在发布分支提交版本变更并通过 PR 合入上游 `main`。遵守仓库的分支管理约定，
不要手动打标签。

### 4. CI 自动执行

`main` 上的 `autowsgr/__init__.py` 变更会触发 `release.yml`。
发布工作流独立于 Lint 和 Pytest，合并前应确认两项检查均已通过。

1. 只读的 `build` 任务从目标提交构建 sdist 和 wheel，检查元数据，在隔离环境安装并导入
   wheel。核对远程标签后，保存这两个文件及各自的 SHA-256。
2. 同一版本的 `release` 任务串行执行。它校验下载的产物和远程标签，逐个比对 PyPI
   文件名和 SHA-256，使用仓库 Secret `PYPI_API_TOKEN` 只补传缺失文件。
3. 确认 PyPI 上的两个文件都匹配后，补建缺失的 `vX.Y.Z` 标签和 GitHub Release，
   自动生成发布说明。已有标签或 Release 不会阻止 PyPI 补传。

#### 失败后重试

- 构建成功、发布中断时，优先在原 Actions 运行中选择 **Re-run failed jobs**，
  复用已验证的产物。即使上传成功后响应丢失，也会重新核对远端状态。
- 构建失败或产物已过期时，可重跑全部任务。旧工作流留下的半成品应从
  **Release & Publish → Run workflow** 选择 `main`，在 `commit` 填入原发布提交的
  40 位 SHA。留空会构建本次运行的 `main` 提交。重新构建的文件仍须匹配已上传文件的哈希。
- 查询失败时先排查网络和权限。标签指向其他提交、同名文件哈希不同、已撤回的文件、
  草稿或预发布冲突均须人工核对。不要移动或删除标签来绕过检查。

### 5. 验证发布

- [ ] [PyPI 包页面](https://pypi.org/project/autowsgr/) 版本已更新
- [ ] GitHub Release 页面有新版本
- [ ] `uv run --isolated --no-project --with autowsgr==X.Y.Z python -c "import autowsgr"` 能正常安装

## 关键文件

| 文件 | 说明 |
|------|------|
| `autowsgr/__init__.py` | 版本号定义（唯一版本源） |
| `pyproject.toml` | 包配置、依赖声明 |
| `.github/workflows/release.yml` | 发布入口、权限、构建产物和并发控制 |
| `tools/release_backend.py` | 构建验证、远程状态校验和补发 |
| `.github/workflows/lint.yml` 和 `pytest.yml` | 代码检查和单元测试 |
| `.pre-commit-config.yaml` | 本地 + CI lint 规则 |

## 回滚

如果已发布的包有问题，在 PyPI 撤回（yank）该版本，在 GitHub Release 说明问题，
修复后发布新的 patch 版本。保留原标签，避免同一版本对应不同代码。
