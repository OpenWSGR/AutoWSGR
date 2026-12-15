# 舰种契约与 Native 升级

[AutoWSGR-Native](https://github.com/OpenWSGR/AutoWSGR-Native) 把定位、敌方舰种和地图字母识别编译为 Python 扩展。需要原生编译的部分单独发布 wheel，AutoWSGR 的 Python 逻辑和资源可以独立更新。Native 通过 NumPy 数组收发图像数据，主仓使用 `opencv-python-headless` 处理图像。

## 从截图到用户计划

1. [战斗识别](../../autowsgr/combat/recognition.py) 切出有序的六个灰度图块。[ApiDll](../../autowsgr/vision/api_dll.py) 调用 Native，保留识别原码和空槽 `NO`。
2. [主仓舰种表](../../autowsgr/contracts/vessel_types.py) 声明允许的 22 个普通舰种和 5 个敌方专属条目。加载时校验 Native 代码和中文含义。Native 新增属性不会自行进入编队范围。节点推断与校准使用同一张表，未知代码和 `NO` 在槽位观察中都代表缺失证据，日志仍保留原码。
3. [编队入口](../../autowsgr/combat/fleet.py) 和[旧规则解析器](../../autowsgr/combat/rules.py) 分别处理用户别名。下表中的列不能互换。

| 名称 | 识别原码 | 舰队 API | 旧规则 | Python 枚举 |
| --- | --- | --- | --- | --- |
| 大巡 | `BG` | `bg`、旧别名 `cbg` | `CBG` | `ShipType.CBG` |
| 导战 | `BBG` | `bbg` | `BBG` | `ShipType.BG` |
| 补给 | `AP` | `ap` | `NAP` | `ShipType.NAP` |
| 防战 | 尚无已验证模板 | 未开放 | 未开放 | `ShipType.AABG`，仅 OCR |

旧规则拒绝有歧义的裸 `BG`。舰队 API 中的 `bg` 继续表示大巡。

## 导出舰队契约

在仓库根目录执行以下命令，可将输出与 GUI 使用的快照比较。

```sh
uv run --frozen python -m autowsgr.contracts.vessel_types
```

v1 保留历史字段 `source`、排序和小写代号。增加可选舰种时，要同时审核领域映射、旧计划、HTTP 校验和 GUI 兼容性。启用新的敌舰识别还需要 Native 模板、带真值的裁图和节点回放。仅增加中文名称不能证明模型能识别图像。

## 升级 Native

- 在独立测试环境安装候选 wheel，使用 `uv run --no-sync` 避免锁文件替换候选。核对契约导出、识别样本、舰队规则、节点校准与决战地图。Native CI 还会用固定的 AutoWSGR 提交回归，升级基准时同步复核测试路径。
- 正式 wheel 发布后再更新主仓版本和 `uv.lock`。单独审核 Native 升级，确认新装和[旧环境更新](../usage/usage_quickstart.md)都只安装 headless。运行 `uv run --extra dev --frozen pytest` 与 `uv run --extra dev --frozen pre-commit run --all-files`。
- 合入前记录双方提交、包版本和契约版本。发现不兼容时保留旧版锁文件。已发布的 wheel 通过新补丁更正。

## 自动核对舰 R 百科

[舰船类型](https://www.zjsnrwiki.com/wiki/舰船类型)是外部玩家百科。需要更新参考数据时，在主仓运行一次命令。普通构建、安装和游戏运行都不会访问百科。

```sh
uv run --extra dev --frozen python -m tools.check_vessel_types --list
```

工具调用 MediaWiki API，按“全称、二字简称、字母缩写”识别玩家表和敌方专属表，处理全角与已知的同形字母。它会列出新条目、缺失项、缩写和所属表变化。百科缩写大巡 `CBG`、防战 `BG` 和调谐 `?` 已单独登记，不改变识别结果和用户计划。

用 `--save` 可把通过结构校验的原始响应写入新文件。保留页面版本号和快照，便于审核时重放同一次抓取。已有文件不会被覆盖。

```sh
uv run --extra dev --frozen python -m tools.check_vessel_types --save vessels.json
uv run --extra dev --frozen python -m tools.check_vessel_types --input vessels.json --list
```

退出码 `0` 表示主仓关注的简称、缩写和分类一致，`1` 表示有待审核的差异，`2` 表示下载、解析或文件操作失败。表头变化、缺列、缩写冲突或无法识别的字符都会阻止写入。快照只作本地核对，不提交整页响应。

如需检查全称变化，把同一快照传给 AutoWSGR-Native 主线的离线工具，在 Native 仓库根目录运行以下命令。

```sh
cargo run --locked -p vessel_type --example compare_wiki -- /path/to/vessels.json
```

核对工具不会改写代码。采纳差异前应确认它是百科文字修订、游戏数据变化，还是识别协议的实际变化。后两种情况需分别更新数据或模板和回归样本，保留既有识别代号的含义。
