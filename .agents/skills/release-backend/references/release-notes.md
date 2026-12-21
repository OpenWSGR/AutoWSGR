# 撰写后端更新日志

在准备 Release PR 时由当前 Agent 撰写。平时合入功能 PR 无需新增日志片段。GitHub Runner 直接使用随版本提交的 Markdown，无需调用模型或传入个人登录凭据。

## 确认变更范围

1. 从上游最近一次成功的正式发布开始，核对 GitHub 正式版、标签指向和 PyPI 版本。若有未完成的发布，先按[恢复说明](recovery.md)核对状态。
2. 在仓库根目录确认 `origin` 指向 `OpenWSGR/AutoWSGR` 后，用以下命令查看待发布范围。保留基线 SHA 供 PR 审核。若标签不在主线历史上，先查清分支关系。

```sh
git fetch origin main --tags
previous=$(gh release view --repo OpenWSGR/AutoWSGR --json tagName --jq .tagName)
target=$(git rev-parse origin/main)
git merge-base --is-ancestor "$previous" "$target"
git log --oneline "$previous..$target"
git diff --stat "$previous" "$target"
```

3. 按功能核对关联 PR、配置、文档和测试，用两个端点间的实际差异确认最终行为。合并重复记录，剔除已回退或被后续实现取代的行为。内部重构、CI 和锁文件维护通常略过，影响安装或兼容性时写明影响。
4. 遵循用户指定的版本。需要自行选择时，按影响最大的变化决定升哪一位。修复升补丁位，兼容的新功能升次版本，破坏兼容升主版本。说明依据，核查版本未被占用。

## 一版一文件

按 Git 标签命名，新增 `changelog/vX.Y.Z.md`，例如 [v2.3.1.md](../../../../changelog/v2.3.1.md)。文件名与 `v` 加源码版本号严格一致。发版后保留文件，下一版另建文件。修改仓库日志不会自动改写已发布的 GitHub Release。

- 文件内容就是 GitHub Release 正文。用中文写清用户能做什么、行为有哪些变化、需要采取什么操作。标题由发布流程生成。
- 有破坏性变化时，先写「升级注意事项」，给出受影响的旧配置或接口、替代办法和可核验的迁移示例。按需补充「新功能」「修复与改进」等章节，省略空章节。
- 对性能数字和兼容性结论给出验证依据。引用重要 PR、文档或版本对比时使用完整链接，便于在 GitHub Releases 页面阅读。
- 预览时逐条对照最终代码，确保没有把中间方案、未合入的 PR 或后续计划写进本版。若重定版本，同步更名日志并更新链接。
