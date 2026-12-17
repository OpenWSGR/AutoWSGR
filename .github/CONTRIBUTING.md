# 贡献到 AutoWSGR

我们欢迎对 [AutoWSGR](https://github.com/OpenWSGR/AutoWSGR) 的贡献！在贡献之前，请阅读以下指南。

技术规范（开发环境、代码风格、测试、约定式提交等）详见项目根目录的 [`AGENTS.md`](../AGENTS.md)。

------

## 开发设置 Development Setup

1. 克隆仓库。

    ```bash
    git clone git@github.com:OpenWSGR/AutoWSGR.git
    cd AutoWSGR
    ```
2. 安装开发依赖和提交钩子。若要沿用已有的 Python 3.13 或 3.14 环境，先按[复用已有环境](../.agents/skills/autowsgr-setup/references/environment.md#复用已有环境)设置 `UV_PYTHON`。

    ```bash
    uv sync --extra dev
    uv run --extra dev --frozen pre-commit install
    ```

------

## 合并请求指导 Pull Request Guidelines

### 原则 Principles

1. **小的变更 Small Changes**: 做出小的、增量的变更，这些变更易于审查。
2. **清晰的提交信息 Clear Commit Messages**: 编写清晰、简洁的提交信息来解释变更。我们推荐使用 [Semantic Commit Messages](https://www.conventionalcommits.org/zh-hans/v1.0.0/) 格式。
3. **PR 描述 PR Description**: 在合并请求中提供变更的清晰描述。
4. **代码审查 Code Review**: 在创建合并请求之前审查自己的代码。在合并之前，获得至少一个其他团队成员的批准（不包括你自己）。
5. **测试 Testing**: 确保在创建合并请求之前本地测试代码，并确保在合并之前 CI/CD 流水线中的测试通过。

### 如何贡献 How to Contribute

1. 为你的特性或错误修复创建一个新的分支。
   1. 如果你不是项目管理者：从 GitHub 仓库 (<https://github.com/OpenWSGR/AutoWSGR>) 创建一个 Fork 仓库，随后克隆并创建自己的功能分支。

        ```bash
        git clone https://github.com/<yourname>/AutoWSGR
        cd AutoWSGR
        git checkout -b <my-feature-branch>
        ```

    2. 如果你是项目管理员：可以不用 Fork，转为在主仓库创建一个分支。

        ```bash
        git fetch --all
        git checkout main
        git checkout -b <my-feature-branch>
        ```

2. 做出你的变更并将它们提交到分支。提交前不要忘记运行 `pre-commit` 检查。

3. 将你的变更推送到远程仓库并创建一个合并请求。

    ```bash
    git push -u origin <my-feature-branch>
    ```

4. 转到 GitHub 仓库 (<https://github.com/OpenWSGR/AutoWSGR>) 并创建一个新的合并请求。

5. 将合并请求分配给至少一个团队成员进行审查。在获得至少一个批准之前，**不要合并** 请求！

   在审查过程中，你可能需要根据反馈对代码进行更改。保持分支与 `main` 分支保持最新。

    ```bash
    git fetch --all
    git rebase -i origin/main
    ```

6. 合并请求获得批准后，压缩并将其合并到 `main` 分支中。

------

## 测试 Testing

在仓库根目录运行与 CI 相同的代码检查和单元测试。

```bash
uv run --extra dev --frozen pre-commit run --all-files
uv run --extra dev --frozen pytest
```

需要连接模拟器做端到端验证时，先核对个人配置和任务，再运行 [`examples`](../examples) 中对应的脚本。

------

## 文档 Documentation

改动安装、配置、操作或工具行为时，请同步更新[对应技能](../AGENTS.md#代办用户请求)、示例和测试。技能入口保持简短，详细步骤与参数放入各自的 `references/`。用户能做的事、注意事项或预期结果有变化时，再更新[用户文档](../docs/usage/README.md)中的说明和对话示例。设计依据留在[架构说明](../docs/architecture/README.md)和代码注释中。

------

如果你有任何问题或需要帮助，请通过[用户社群](../README.md#用户社群)联系团队。
