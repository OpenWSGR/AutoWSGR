---
name: autowsgr-expedition
description: 离线计算战舰少女 R 远征的单次、过夜或定时循环收益，按油弹钢铝库存、在途队、编成和加成推荐不重复的地图组合，也可核对 NGA 远征 Excel 原件并更新本地路线表。不连接设备、不派遣。
---

# 远征收益与选图

核对来源、直接读取本地 xlsx 或 ZIP、换用新版时，按[原件校验与换表](references/workbook.md)操作。日常估算将原件生成的[基础数值](references/routes.yaml)与另行核实的[编队条件及国服修正](references/conditions.yaml)合并，无需下载附件。

1. 确认已开放的章节或地图、可用的第 5 至 8 队、在途地图、多久收一次和总时长。均衡选图还需要本轮油弹钢铝库存。**面板容量是自然生产停止线**，库存超过它仍可收远征。只填经核实的远征入库硬上限，未知就不截断。只比较给定假设就明确标注，别假设主力舰可调。
2. 按[输入与算法](references/calculation.md)整理本轮方案。只用已确认的技能、装备和工程局等级。没有编队可先列带条件的候选。核对版本、加成和不同资料的差异时查[信源索引](../autowsgr-usage/references/sources.md)。
3. 在已安装项目依赖的仓库根目录运行[计算器](scripts/expedition_income.py)。下例使用[合成数据](references/example.json)。实际计算从标准输入传 JSON（文件名换成 `-`），或读用户指定的本地文件。省略 `--all` 只显示推荐。

```sh
uv run --offline --no-sync python .agents/skills/autowsgr-expedition/scripts/expedition_income.py .agents/skills/autowsgr-expedition/references/example.json --all
```

4. 报告时间窗口、收取方式、保留的在途队、库存权重、每队地图和可收次数、预计油弹钢铝及合计。说清等待、溢出和待核门槛。需要量化补缺代价时，在相同条件下再用 `balance=0` 比较。下轮用**收取后的实际库存**重算。

只输出方案。不要读账号配置、调用调度器或换船。用户另行要求收取和重派时，按[游戏任务](../autowsgr-usage/SKILL.md)核对范围，已有重派入口不会自动套用此方案。
