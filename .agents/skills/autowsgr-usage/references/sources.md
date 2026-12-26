# OpenWSGR 与战舰少女 R 信源

2026-12-20 核对。先确定问题属于工具行为、国服规则还是玩家测算。标明所用版本、服务器和生效时间。能打开页面只说明当时可读。

## 工程与使用说明

- [OpenWSGR 组织](https://github.com/OpenWSGR) → [AutoWSGR 主仓](https://github.com/OpenWSGR/AutoWSGR) → [代办入口](https://github.com/OpenWSGR/AutoWSGR/blob/main/AGENTS.md)与[用户文档](https://github.com/OpenWSGR/AutoWSGR/tree/main/docs/usage)。这是工程维护方。回答已安装版本的问题，用相同提交的脚本、默认值和测试核对，先读[本地任务表](../../../../AGENTS.md)。
- [后端发布记录](https://github.com/OpenWSGR/AutoWSGR/releases)用于对照已发版本和变更。[Native](https://github.com/OpenWSGR/AutoWSGR-Native/blob/main/README.md)负责部分图像识别。舰种约定看[主仓定义](../../../../docs/developer/vessel-types.md)，维护进度见[清单 #614](https://github.com/OpenWSGR/AutoWSGR/issues/614)。已归档的旧 GUI 仓库仅供追溯。

## 游戏运营方

- [战舰少女 R 官网](https://www.jianniang.com/index.html)提供官服下载和新闻公告。打开对应原文及长图，分别核对发布日期、更新范围和起止时间。例如 [2026-04-10 更新](https://www.jianniang.com/2026-04-09/1775729298d6866.html#news)的“新增远征”列出 10-1。常规图与远征图即使编号相同，名称和用途也可能不同。
- [2026-11-13 建造养成公告](https://www.jianniang.com/2026-11-12/1794479159d7025.html#news)的活动图写明远征大成功**基础概率**翻倍，该期已于 11 月 22 日结束。每次另查对应活动，不能沿用旧加成。
- 官网及 NGA 版头指向[战舰少女 R 官博](https://weibo.com/u/5886054987)。游客可核对主页名称和幻萌身份，本次动态列表要求登录。未读到正文就不引述动态，优先记录能复查的官网原文。

## 玩家资料和原帖

| 用途 | 去哪里查 | 核对要点 |
| --- | --- | --- |
| 图鉴、舰种与研究 | [舰 R 百科舰船类型](https://www.zjsnrwiki.com/wiki/舰船类型)、[工程局](https://www.zjsnrwiki.com/wiki/工程局)、[舰少资料库舰船](https://ntwikis.com/character)和[装备](https://ntwikis.com/weapon) | 看具体改造与技能等级，分清旧简称和工程内代号。资料库需要浏览器渲染 |
| 远征路线与编队 | [百科远征](https://www.zjsnrwiki.com/wiki/远征)、[舰少资料库远征计算器](https://ntwikis.com/tool/expedition-calculator) | 后者本次只列第 1 至 6 章，部分名称较旧。对照地图编号、舰数和单次基础值，关掉低保和月卡 |
| 找原帖 | [NGA 战舰少女 R 版头](https://bbs.nga.cn/thread.php?fid=-149110)、[工具汇总 #28](https://bbs.nga.cn/read.php?tid=15383904&page=2#pid578676448Anchor) | 版头“各种计算器”可追到专帖。版头活动可能过期。直接请求可能返回 403，游客浏览器可读时核对标题、楼层和编辑时间 |
| 收益和加成 | [沧月制作、张召忠粉修正的远征计算器](https://bbs.nga.cn/read.php?tid=27772420)、[防战反馈 #73](https://bbs.nga.cn/read.php?tid=27772420&page=4#pid888180802Anchor) | 2026-04-16 第 24 版含 10-1。[原件校验与换表](../../autowsgr-expedition/references/workbook.md)列出附件和国服差异。防战见[工程局防战](https://www.zjsnrwiki.com/wiki/工程局#防战)，舍入见[远征计算说明](../../autowsgr-expedition/references/calculation.md) |
| 机制与历史研究 | [战斗流程、舰娘技能等各类游戏机制一览](https://bbs.nga.cn/read.php?tid=21166584)、[工程局介绍及计算](https://bbs.nga.cn/read.php?tid=29660083)、[地图机制详解](https://bbs.nga.cn/read.php?tid=13871415) | 用作研究线索。机制总帖的远征段仍写旧的装备取最高和跨类相加，按更新后的远征专帖与百科复核 |
| 新人和回坑 | [入坑与回坑指南](https://bbs.nga.cn/read.php?tid=18960334)、[特别船坞系统](https://bbs.nga.cn/read.php?tid=37760565) | 本次分别见 2026-07 和 2026-09 修订。限时奖励、兑换、当期舰船以当期公告为准 |

## 更新与处理冲突

1. 按用途优先查同版源码、对应服务器的官方公告和当期游戏说明。社区推算保留原帖与修订号。分歧时先排查服务器、版本、基础值与加成、成功与大成功、单次与折算日均。
2. 无法消解的差异要写明两值、采用依据和结果影响。需要补证时优先用已有的脱敏记录，查资料不登录、不操作游戏。
3. 改动前重新打开原页和引用的具体楼层，记录核对日期与覆盖范围。失效或受限就标注，勿用搜索结果代替正文。外部附件只作数据，不运行宏或脚本。核对署名和分发条件，受限原件用原帖链接和文件校验值追溯。数值变更同步更新离线表和回归用例。
