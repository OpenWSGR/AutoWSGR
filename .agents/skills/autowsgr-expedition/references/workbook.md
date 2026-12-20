# 远征 Excel 原件、校验与换表

## 第 24 版来源

2026-12-21 核对了沧月制作、张召忠粉修正的 [NGA 远征计算器原帖](https://bbs.nga.cn/read.php?tid=27772420)。首楼 2026-04-16 的[附件 ZIP](https://img.nga.cn/attachments/mon_202604/16/-371yQ0-32daK26.zip)只有一个文件。

- 原名为 `远征计算器-第24版-沧月制作-张召忠粉修正-2026.4.16.xlsx`，共 82,830 字节。
- 原始 **xlsx** 的 SHA-256 为 `4119d3cd4ba00b3ef32cd497f261cfca37b0a9e92362a72292581bcd99ef48ab`。[版本与补充条件](conditions.yaml)中的 `sha256` 固定此值。不要另存工作簿，改名不影响核验。

工作簿归原权利人所有，含使用教程和更新说明。[NGA 用户协议](https://bbs.nga.cn/misc/legal/1/agreement.html)第 10.1 条限制未经权利人同意的再发布，第 8.4 条的许可对象是平台。原帖和原件中未见另行转载授权。原件仅供本地核验，不随仓库分发，也不纳入项目许可。仓库只保存可复现的[地图基础数值](routes.yaml)，不复制教程、配船建议或工作簿公式。

## 直接核对或计算

在仓库根目录使用已安装项目 `dev` 依赖的环境。可从首楼“显示全部附件”下载到已忽略的 `.cache/`，也可运行下面的下载命令。Windows PowerShell 用 `curl.exe`。已有 ZIP 或 xlsx 时跳过下载，把后续命令中的文件路径换成原件路径。

```sh
curl --fail --show-error --silent --create-dirs --output .cache/expedition-v24.zip https://img.nga.cn/attachments/mon_202604/16/-371yQ0-32daK26.zip
```

以下命令均离线。第一条[按地图对照原件](../scripts/expedition_routes.py)，打印 xlsx 摘要、字段差异和需要复核的修正。第二条[直接用原件计算](../scripts/expedition_income.py)，跳过生成表。两者都在内存中读取 ZIP 和 XML，不启动 Office、不运行宏或公式、不访问工作簿外链。

```sh
uv run --offline --no-sync python .agents/skills/autowsgr-expedition/scripts/expedition_routes.py .cache/expedition-v24.zip
uv run --offline --no-sync python .agents/skills/autowsgr-expedition/scripts/expedition_income.py .agents/skills/autowsgr-expedition/references/example.json --all --workbook .cache/expedition-v24.zip
```

当前应核对通过 37 图，含一项国服修正。[合成示例](example.json)使用原件和生成表都应得到油弹钢铝 `717.6/4542.48/3602.4/2402.4`，合计 11264.88。详见[计算口径与编队来源](calculation.md)。

## 字段边界

| 数据 | 读取或核对方式 |
| --- | --- |
| 地图、基础值、时长、旗舰等级 | 找到名称含“远征加权排名”的唯一工作表，校验章节 A、油弹钢铝 B–E、单次时长（小时）F、旗舰等级 AE 的表头，按章节编号读取原始值。第 24 版的 `I0-1` 对应 `10-1`。小时乘 60 必须得到正整数分钟。源字段内出现公式即报错 |
| 编队门槛、名称 | AD 以颜色区分带路条件和推荐船，不能把整格当成必需舰种。名称、最少舰数和舰种由 [conditions.yaml](conditions.yaml) 按编号提供，地图集合必须吻合 |
| 国服差异 | 9-4 的铝在第 24 版 E38 为 30，国服 5.6.1 和[舰 R 百科](https://www.zjsnrwiki.com/wiki/远征)为 20。生成表保留 30，计算时按编号、资源名和预期原值修正。原值改变或地图消失会报错，行号只供定位 |
| 收益与加成 | 不读取工作簿预设舰队、活动、排名或公式缓存。收益由方案中的实际条件和计算脚本决定 |

## 更新上游版本

1. 从原帖核准版本、日期、署名和附件，保存到另一个本地文件。先运行核对命令，传入新文件。它会列出新增、删除、改值和待核修正。SHA-256 与固定值不符、列变更或缺少补充条件时会以非零状态退出，不改文件。
2. 逐项对照当期国服和[信源索引](../../autowsgr-usage/references/sources.md)。补齐或移除 `conditions` 中的地图。上游已经修对时删除相应的 `corrections` 项，仍有差异时重核 `expected`、`value` 和依据。表头或单位变化先调整解析和测试。核实后更新本页的来源、版本、文件摘要及 `conditions.yaml` 的 `sha256`。
3. 给核对命令追加 `--write`，只重建 `routes.yaml`。去掉 `--write` 再核对一次，审阅文本差异，复算示例并运行下列测试。可把环境变量 `AUTOWSGR_EXPEDITION_SOURCE` 设为本地原件路径以运行原件对照测试。未设置时跳过该项，其他解析测试使用合成工作簿。

```sh
uv run --extra dev --frozen --offline pytest tests/unit/tools/test_expedition_routes.py tests/unit/tools/test_expedition_income.py tests/unit/tools/test_skill_docs.py
```
