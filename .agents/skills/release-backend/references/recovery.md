# 发布检查、补发与撤回

## 本地失败

按 [pre-commit 配置](../../../../.pre-commit-config.yaml)找到首个失败项。用 `uv run --extra dev --frozen pre-commit run ty --all-files` 单查类型，将 `ty` 换成 `ruff-check` 或 `ruff-format` 复查对应钩子。按 [AGENTS.md](../../../../AGENTS.md)处理类型错误。含 shebang 且确实需要直接运行的脚本用 `git add --chmod=+x 文件` 标记。确认换行、格式和自动修复未波及无关改动，再做完整检查。

## 查中断位置

用原 Actions 运行、目标提交和构建产物定位。[工作流](../../../../.github/workflows/release.yml)直接调用 uv 构建和上传，[发布脚本](../scripts/release_backend.py)核对状态并完成 GitHub Release。本地 `notes` 只预览正文。上传和 `finalize` 都可能产生外部写入。勿在本地模拟令牌，日志和报告不含密钥。

| 阶段 | 成功信号 | 失败时检查 |
| --- | --- | --- |
| `uv build`、`uv publish --dry-run`、`prepare` | wheel 和 sdist 通过预检，隔离安装后版本与源码一致，已收集正文 | 目标是否在 main 历史上、`changelog/vX.Y.Z.md` 是否匹配且非空、构建依赖与包内版本 |
| `check` | 正文和两个发行文件的 SHA-256 与构建输出一致，GitHub 和 PyPI 无冲突 | 标签目标、草稿或预发布、同名文件哈希和撤回状态 |
| `uv publish --check-url` | 只补传缺失文件。两个文件都已核验时跳过整个上传步骤 | PyPI 索引、网络和下方的发布授权 |
| `finalize` | 确认 PyPI 两个文件都可见且一致后，用 `gh release create --target` 创建 Release 和标签。已有 Release 时仅补缺失标签 | PyPI 可见性、标签目标、原始正文与 GitHub 写权限 |

只读核对时，在临时目录下载原运行的构建产物，逐个计算 SHA-256，对照 `https://pypi.org/pypi/autowsgr/X.Y.Z/json` 中 `urls` 的文件名、`digests.sha256` 和 `yanked`。核对标签用 `git ls-remote --tags origin "refs/tags/vX.Y.Z" "refs/tags/vX.Y.Z^{}"`，先确保 origin 指向上游。附注标签看解引用后的提交。查询失败无法证明远端缺失。

## PyPI 发布授权

1. 在 [GitHub Environments](https://github.com/OpenWSGR/AutoWSGR/settings/environments) 核对 `pypi`，只允许 `main` 分支部署。手动补发也从 `main` 运行，通过 `commit` 选择历史源码。
2. 在 PyPI 的 [autowsgr 发布设置](https://pypi.org/manage/project/autowsgr/settings/publishing/)核对 [GitHub Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/)。所有者、仓库、工作流文件名、环境依次为 `OpenWSGR`、`AutoWSGR`、`release.yml`、`pypi`。工作流文件名不含目录。
3. 只有 `release` 任务声明 `environment: pypi` 和 `id-token: write`。上传用 `uv publish --trusted-publishing always`，OIDC 授权失败时停止，修复配置后再重试。构建任务的 `--dry-run` 不申请凭据。

首次启用或变更授权后，在下一次计划发布中确认上传步骤实际执行成功，并按[发布与验收](../SKILL.md#发布与验收)核对产物。预检和跳过上传的重试都无法验证 OIDC。

## 恢复同一版本

- 在已授权补发的范围内，原运行已用 Trusted Publishing 且构建产物尚在时，优先选 **Re-run failed jobs** 复用已验证产物。上传响应丢失也会重新核对远端。已有标签或 Release 时仍要检查 PyPI。
- 若原运行依赖已移除的 `PYPI_API_TOKEN`，按下方历史版本补发流程从 `main` 启动新运行，使用当前工作流取得发布授权。
- 构建失败或产物过期时可重跑全部作业。历史版本补发用 **Release & Publish → Run workflow**，选择 `main`，`commit` 填原发布提交的完整 40 位 SHA。留空会构建本次工作流对应的主线提交。重新构建后仍需匹配已上传文件的哈希。
- 始终使用原提交的日志。仅当指定的历史提交尚无 `changelog/` 目录时，缺失的 GitHub Release 沿用 GitHub 自动生成的说明。已有 Release 的正文不会被重写。
- 若标签指向别处、同名文件哈希不同、文件已撤回、草稿或预发布冲突，停止写入并报告具体差异。保留原标签和已上传文件，不绕开校验。恢复后回到[发布验收](../SKILL.md#发布与验收)。

## 已发布版本有缺陷

先说明受影响版本、影响范围和替代版本。撤回 PyPI 版本或修改公开发布说明需要明确授权。按需标记为已撤回并补充 GitHub Release 说明，修复后发布新的补丁版本，保留原标签。
