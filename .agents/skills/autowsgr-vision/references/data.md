# 舰种与舰名数据

## 舰种快照与导出

[核对工具](../scripts/check_vessel_types.py)比较[舰种定义](../../../../docs/developer/vessel-types.md#核对百科与导出)和百科的全称、简称、缩写与所属表。已有 JSON 时只运行第一条。第二条联网，写入全新的快照文件。第三条只导出本地编队契约到标准输出。

```sh
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_vessel_types.py --input vessels.json --list
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/check_vessel_types.py --save vessels-new.json --list
uv run --no-sync python -m autowsgr.contracts.vessel_types
```

`--list` 列出识别项。核对退出码 0 表示一致，1 表示有差异，2 表示抓取、校验或文件操作失败。工具不改枚举。记录修订号与差异，区分百科内部代码、玩家舰种和敌方专属舰种，核对全角及同形字母。变更定义时一并复核编队导出、筛选与敌情模板。

## 舰名库

个人改名或错字只修改[用户规则](../../autowsgr-usage/references/recognition.md#舰名纠错和别名)。用户要求检查公共图鉴更新时使用[舰名更新工具](../scripts/update_shipnames.py)。

```sh
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/update_shipnames.py --dry-run
```

- 这条命令仍会联网，只预览统计和开头若干行。`--cache` 会写入 HTML 文件，即使在预览模式下也会覆盖同名文件。代理地址会显示在输出中，避免传入带凭据的地址。
- 确认需要更新且无待保留的本地改动后，保护已有 `autowsgr/data/shipnames.yaml.old`，去掉 `--dry-run` 重新抓取。默认先备份到该路径，再写入 [shipnames.yaml](../../../../autowsgr/data/shipnames.yaml)。保留备份，不将其提交。
- 查看 `git diff -- autowsgr/data/shipnames.yaml`，核对新增、改造、特殊舰和异常删除。确认数据来源与覆盖范围，运行 `uv run --extra dev --frozen pytest -q tests/unit/tools/test_update_shipnames.py tests/unit/tools/test_check_vessel_types.py`，报告变更和待审核项。
