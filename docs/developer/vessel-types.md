# 舰种定义与图像匹配

在 [autowsgr/types.py](../../autowsgr/types.py) 维护玩家舰种 `ShipType` 和敌方专属项 `EnemyOnlyType`。成员名用英文大写，值是中文简称，成员下的文档字符串供编辑器悬停查看。`full_name` 保存全称，`code` 返回百科缩写。玩家舰种的缩写就是成员名。敌方专属项保留百科的大小写和标点，例如 `EnemyOnlyType.AIRFIELD.code` 为 `Airfield`，`EnemyOnlyType.TUNER.code` 为 `?`。

[共享字典](../../autowsgr/contracts/vessel_types.py)从上述枚举派生。23 个玩家舰种用于编队、船卡、OCR 和舰种规则，另有 5 个敌方专属项用于敌情和地图。`ShipType.OTHER` 表示未分类。`NO` 表示槽位没有可用匹配，两者都不进入编队列表。

## 迁移现有配置

**旧的 `BG` 有多种含义。** 请按来源检查，避免全局替换。代码、计划、船卡资源和 GUI 导出都应使用新表，不再解析旧别名。

| 旧来源 | 旧写法 | 当前写法 | 含义 |
| --- | --- | --- | --- |
| Python 玩家舰种 | `ShipType.BG` | `ShipType.BBG` | 导战 |
| Python 玩家舰种 | `ShipType.AABG` | `ShipType.BG` | 防战 |
| Python 玩家舰种 | `ShipType.NAP`、`ShipType.Other` | `ShipType.AP`、`ShipType.OTHER` | 补给、其他 |
| 舰队、强化材料、船卡 | `bg` | `cbg` | 大巡 |
| 船卡或旧 GUI 数据 | `aabg` | `bg` | 防战 |
| 舰队旧别名 | `cf`、`cgaa`、`ddg`、`ddgaa` | `cv`、`cg`、`asdg`、`aadg` | 航母、防巡、导驱、防驱 |
| 敌舰规则或船卡 | `NAP`、`nap` | `AP`、`ap` | 补给 |
| Native 0.3 原始结果 | `BG`、`NotDef` | 主仓 `CBG`、`?` | 大巡、调谐 |

新版规则中 `CBG` 是大巡，`BBG` 是导战，`BG` 是防战。舰队 API 使用同一组缩写的小写形式。`ss_or_ssg` 仍是潜艇和导潜的组合条件。导入旧计划前备份原文件，尤其要检查强化材料和解装配置。旧日志的代号按当时记录的映射解释。

## 识别样本归主仓维护

[战斗识别](../../autowsgr/combat/recognition.py)按槽位切出 16×32 灰度图。[主仓适配器](../../autowsgr/vision/enemy_glyphs.py)首次使用时按文件名排序加载[样本](../../autowsgr/data/enemy_glyphs)，按首尾文字确定需要比较的区域。例如轻巡和重巡只比左半边。之后复用已预处理的匹配器。

[AutoWSGR-Native](https://github.com/OpenWSGR/AutoWSGR-Native) 0.4 的 `GlyphMatcher` 只接收像素和比较区域，按输入顺序返回从 0 开始的模板序号或 `None`。下标只在本次加载的模板集合中有效。主仓把命中项转为舰种代码，把空白、未匹配和“无”模板转为 `NO`。Native 不再导出 `VesselType` 或 `recognize_enemy`。业务调用使用 `ApiDll.recognize_enemy`。

现有 25 张模板和 21 张回归裁图分别迁自 [Native 的 TemplateData](https://github.com/OpenWSGR/AutoWSGR-Native/tree/a14d62268fff00dc9deb77bfeaa2e16b66491bca/TemplateData) 和[识别用例](https://github.com/OpenWSGR/AutoWSGR-Native/tree/a14d62268fff00dc9deb77bfeaa2e16b66491bca/tests/recognize_enemy)，保留[原许可](../../licenses/AutoWSGR-Native.LICENSE)。旧裁图文件名包含历史预测，回归测试只检验迁移前后行为。

- 新增模板用中文简称加数字和 `.png` 命名，例如 `大巡0.png`。补充独立的实机裁图和人工核对的预期结果，运行 `tests/unit/vision/test_enemy_glyphs.py`，确认没有改变其他类别的结果。
- 防战可以用于编队、OCR 和解装筛选。1280×720 解装页的舰种筛选最后一行依次是大巡、导战、防战。`OTHER` 没有独立按钮。新增舰种时按游戏画面核对坐标和 [筛选测试](../../tests/unit/ui/test_build_page.py)。
- 防战尚无已验证的敌舰模板。解装按钮的字体和背景与敌情界面不同，不能用它代替敌舰裁图。
- 修改名称、缩写、分类、比较区域或样本只需更新主仓。修改像素算法或原生接口才需要重新发布 Native。

## 核对百科与导出

舰种全称、简称和缩写统一以[舰 R 百科的舰船类型表](https://www.zjsnrwiki.com/wiki/舰船类型)为准。项目内只维护上面的两组枚举，其他模块从枚举派生数据。

[百科舰娘数据库](https://www.zjsnrwiki.com/wiki/模块:数据库/舰娘)可用于查询每艘船所属的舰种。它的内部代码有时与类型表不同。导入时应根据来源转换，例如数据库里的 `BBGAA` 对应防战 `BG`，`CG` 对应导巡 `KP`。不能把数据库代码注册为公共别名，否则会把类型表里的防巡 `CG` 误认成导巡。

普通构建、安装和运行不抓取页面。维护者在主仓执行以下命令保存快照、离线重放或导出编队列表。

```sh
uv run --extra dev --frozen python -m tools.check_vessel_types --save vessels.json --list
uv run --extra dev --frozen python -m tools.check_vessel_types --input vessels.json --list
uv run --frozen python -m autowsgr.contracts.vessel_types
```

核对工具比较全称、简称、缩写及所属表，处理全角和已知同形字母，包括导巡的西里尔字母 `КР` 到 ASCII `KP`。退出码 `0` 表示一致，`1` 表示有差异，`2` 表示抓取、校验或文件操作失败。快照保留修订号且不覆盖已有文件。工具不会改写枚举。发现变化时审核原页面、更新枚举与中文说明并补测试。[持续更新清单](https://github.com/OpenWSGR/AutoWSGR/issues/614)同时跟踪舰种和舰名。

编队导出使用 `schema_version=2`，`source=autowsgr.types.ShipType`。GUI 按后端版本消费 `ship_types` 里的小写 `code` 和中文 `label`，无需加载 Native。更新后端和快照时一并检查上表中的历史字段。

船卡和头像读取器会核对资料库的 `labels.ship_types`。旧清单若将 `bg` 标为大巡，读取器会中止并提示更新。请用配套 GUI 更新整份资料库，包括船只记录、标签和分组，避免仅修改标签后误认舰种。

## 升级 Native

1. 在独立环境安装候选 wheel，用 `uv run --no-sync` 回放识别样本并验证编队、规则、节点和决战。Native CI 在固定的 AutoWSGR 提交上安装候选 wheel 联测。
2. 正式包可用后再更新主仓的精确版本和 `uv.lock`。验证全新环境、[旧环境升级](../usage/usage_quickstart.md#更新)和打包后的模板资源。
3. 运行 `uv run --extra dev --frozen pytest` 和 `uv run --extra dev --frozen pre-commit run --all-files`。主仓合入后将 Native CI 的联测基准更新到正式提交。
