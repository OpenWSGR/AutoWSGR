# 舰种与舰名数据

## 舰种快照与导出

[核对工具](../scripts/check_vessel_types.py)比较[舰种定义](../../../../docs/developer/vessel-types.md#核对百科与导出)和百科的全称、简称、缩写与所属表。已有 JSON 时只运行第一条。第二条联网，写入全新的快照文件。第三条只导出本地编队契约到标准输出。

```sh
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_vessel_types.py --input vessels.json --list
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_vessel_types.py --save vessels-new.json --list
uv run --no-sync python -m autowsgr.contracts.vessel_types
```

`--list` 列出识别项。核对退出码 0 表示一致，1 表示有差异，2 表示抓取、校验或文件操作失败。工具不改枚举。记录修订号与差异，区分百科内部代码、玩家舰种和敌方专属舰种，核对全角及同形字母。变更定义时一并复核编队导出、筛选与敌情模板。

## 公共数据周检

个人改名、错字走[用户规则](../../autowsgr-usage/references/recognition.md#舰名纠错和别名)。维护公共库时用[联合核对工具](../scripts/check_ship_metadata.py)。在仓库根目录运行，以下示例目录均为新建的本地私有目录。第一条只读联网，第二条联网留存快照，第三条只用同一批快照生成审核材料。选用所需步骤，避免重复抓取。

```sh
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_ship_metadata.py
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_ship_metadata.py --save private-snapshot
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_ship_metadata.py --input private-snapshot --output review
```

- 工具串行读取图鉴 HTML 及五页 revisions JSON，仅解析固定格式文本。快照含原文、页面修订和 SHA-256，回放核对批次摘要。原文不可信，勿打开为网页、执行 Lua 或提交快照。摘要可核对误改，不能证明来源可信。
- 退出 0 表示一致，无报告。退出 1 表示需审核。`candidate` 产出 `report.json` 和 `candidate.patch`，`conflict` 只产出报告，先核对改名、别名、舰种与来源冲突。退出 2 表示抓取、结构、缩量或文件失败，先查网络和快照，勿采用残留输出。仅指定 `--output` 时落报告，已有目录不覆盖。
- [周检工作流](../../../../.github/workflows/ship-metadata.yml)每周一 02:17 UTC 运行，也可在主仓 Actions 的 Ship metadata 选择 main 手动运行。默认和联网检查仅有读权限。相同补丁和冲突复用本工作流在主线生成的未过期成功报告，从任务摘要链接下载。报告保留 60 天，过期后若差异仍在会重新生成。仅换装、渲染时间或修订变化不触发通知。
- 只有主仓精确的 `main` 出现 `candidate` 时，[写入脚本](../scripts/publish_ship_metadata.py)才在独立作业使用内建 `GITHUB_TOKEN` 的 contents 和 pull-requests 写权限。无差异、冲突或检查失败均不动分支及已有 PR。使用 `--actions-base` 的检查会在审核目录另存 `pair.env`，仅把本次两份数据的 Base64 和绑定基底、报告及内容的摘要作为作业输出传递。不上传此文件或原页面，不执行补丁。即使复用旧报告，仍用本次数据重试。
- 写端从本次 main 提交构造一条只涉及这两个普通文件的提交。仅向 `automation/ship-metadata` 精确租约推送，核对 GitHub 推送者、分支头与 bot 自己向主仓 main 提交的 PR。基底和内容相同则保留原提交，有变化时更新同一 PR。人工关闭过的同一 bot 候选不会重开，关闭前改过目标分支也会核对提交。已合并或明确由他人创建并关闭的历史 PR 不占用分支名。若当前分支仍由他人占用，工作流会停止。请勿在此分支手工提交。工作流不自动批准或合并，也不关闭 PR。
- 若权限不足、推送记录缺失、分支占用、主线前进或无法确认 PR，查看失败提示及 check 作业的审核包，先核实分支与 PR 再在最新 main 手动运行。GitHub 按分支名创建 PR，最后一次核对后仍可能有人改动分支。即使报错，分支或 PR 也可能已写入，先核对 main、专用分支和 PR 头的提交。工作流不自动回滚或清理，重试会重新核验归属。仓库或组织需允许 Actions 创建 PR。按 [GitHub 触发规则](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)，自动创建或更新 PR 的 CI 可能等待有写权限的维护者检查后选择 **Approve workflows to run**。
- 核对时按编号绑定立绘、完整名、链接及舰种图标。普通卡链接必须唯一，改造目标与基础卡互证。以 YAML 消歧注释和修订 126490 中七条已核实的旧短名注释防止同名异舰错位。图标与数据库原码冲突、战例撞名均不得生成补丁。现有 JSON 格式、版本或编号异常时先修复输入。
- 消费模块按已审核的修订 127506 校验 `typeName` 表体之外的全文摘要。即使只是空白变化，也须先复核取船、舰种转换、改造关系和模块导出再更新摘要。
- 依据报告中的修订、来源摘要、原码和规范码核查[数据库与补丁](../scripts/ship_sources.py)及[编号与形态关系](../scripts/ship_metadata.py)。特殊编号、重名、改造换型和日系对照表候选需人工核实。不可把内部代码直接用作业务码，也不可从对照表自动启用 OCR 别名。对照表须保留至少 117 项及 42→豹、332→鹰、73→柿。低于下限或关键映射变化时仅出冲突报告，先复核来源和随包读取器的约束。
- 在与报告对应的干净提交上检查 `git apply --stat review/candidate.patch` 与 `git apply --check review/candidate.patch`，只允许 `autowsgr/data/shipnames.yaml` 和 `autowsgr/data/ship_metadata.json`。已有自动 PR 时核对其差异与报告一致。手动处理时在开发分支应用补丁并重放，预期退出 0。检查 `git diff --check` 和全仓单测。安装、游戏运行和打包只使用随仓数据。

## 单独核对舰名

[舰名工具](../scripts/update_shipnames.py)默认只读，也接受联合快照。只取图鉴时可联网 `--save` 新目录。下列命令不联网，第一条只读，第二条另存新文件。

```sh
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/update_shipnames.py --input private-snapshot --dry-run
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/update_shipnames.py --input private-snapshot --output candidate.yaml
```

沿用 0/1/2 含义。存在冲突时拒绝写候选或更新。两种工具的快照和另存目标都不能占用数据文件或备份位置。

**已有 `ship_metadata.json` 时，禁止单独替换舰名库。** 编号或首名不一致会使随包图鉴校验失败，停用掉落识别和计数。`--write` 会在备份前退出 2。请使用上面的联合核对工具生成并审核补丁，勿将单份候选复制回仓库。

仅在旧版独立舰名库获准更新且确认候选后，才可在同一 `--input` 上改用 `--write`，先独占创建 `shipnames.yaml.old`，再替换原件，退出码描述写入前差异。保护已有备份，勿提交。独立舰名库的同目录备份可能被打包，构建前请使用干净的仓库副本并检查 wheel 文件清单。已移除旧 `--cache` 和 `--no-backup`，代理参数不回显，避免在命令行传凭据。

```sh
uv run --extra dev --frozen pytest -q tests/unit/tools/test_update_shipnames.py tests/unit/tools/test_ship_metadata.py tests/unit/tools/test_ship_metadata_workflow.py tests/unit/tools/test_publish_ship_metadata.py tests/unit/tools/test_check_vessel_types.py
```
