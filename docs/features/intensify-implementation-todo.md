# 自动强化分批实施 TODO

## 目标

按“素材优先、一次扫描、理论位置回放、逐目标滚动执行”的最小方案实现自动强化：

```text
主页面
→ 强化首页
→ 素材选择页
→ 全量扫描素材
→ 返回强化首页（不回主页面）
→ 目标选择页
→ 全量扫描目标
→ 生成规划
→ 按目标逐批选择素材并强化
→ 从内存素材快照删除已消耗 occurrence
→ 从列表顶部按新索引定位剩余素材
```

## 已确认前提

以下条件作为当前产品前提，不在本任务中重复证明：

- 素材和目标列表排序在一次执行期间稳定；
- 筛选条件、列数、卡片布局和分辨率保持不变；
- 强化期间不存在其他库存写入方；
- 每次定位前可以可靠回到列表顶部；
- 删除已消耗素材后，剩余素材按原有相对顺序前移；
- 当前排序下的理论位置可以由剩余有序 occurrence 列表的索引计算；
- 视觉完全等价的同名 occurrence 可按有序资源实例处理，不要求追踪跨 revision 的物理卡身份。

## 状态约定

- `TODO`：尚未开始；
- `IN PROGRESS`：当前批次正在开发；
- `DONE`：代码、专项测试和批次验收均完成；
- `BLOCKED`：依赖未满足或验收失败；
- 每批必须保持仓库可测试、可审查、可回滚，不允许依赖后续批次修复当前已知损坏。

## 批次依赖图

```text
B1 导航到素材页
  ↓
B2 素材全量扫描
  ↓
B3 素材页切换到目标页
  ↓
B4 目标全量扫描
  ├──────────────┐
  ↓              ↓
B6 执行器 ← B5 纯规划器
  ↓
B7 动态快照维护与连续执行
  ↓
B8 API/GUI 接线与实机验收
```

`B5` 只依赖现有快照和强化数据语义，可以与 `B1`～`B4` 并发开发。

---

## B1：从主页面进入强化素材页

**状态：DONE（已通过实机验证）**

### 范围

- 从已验证主页面进入侧栏；
- 打开强化子菜单；
- 进入强化首页；
- 在未选择目标的情况下打开素材选择页；
- 每一步点击后验证目标页面。

### 非目标

- 不扫描库存；
- 不选择目标或素材；
- 不点击素材页“确定”；
- 不执行强化。

### 主要实现

- `autowsgr/ui/material_first_intensify.py`
- `tests/unit/ui/test_material_first_intensify.py`

### 验收

- 唯一起点必须是主页面；
- 页面不确定时不得继续点击；
- 最终稳定状态必须是 `MATERIAL_SELECTOR`；
- 不要求临时选择目标。

---

## B2：全量扫描强化素材库

**状态：DONE（已通过实机验证）**

### 输出契约

生成不可变、有序的素材快照：

```text
MaterialInventorySnapshot
- revision
- total
- names
- ship_ids
- refs
- ordered occurrences
```

每个 occurrence 至少保留：

- revision-bound ref；
- 舰船身份；
- 全局有序 index；
- 权威强化贡献；
- 权威星级。

### 主要实现

- `autowsgr/ui/material_inventory_scanner.py`
- `autowsgr/ui/intensify_inventory_semantics.py`

### 验收

- 从列表顶部开始；
- 相邻视口连续重叠；
- 滚动条和内容底部均得到证明；
- 只记录完整卡片；
- 同名卡片不去重；
- 任一身份、贡献或星级缺失时不声明完整可规划快照。

---

## B3：扫描素材后直接进入目标选择页

**状态：DONE（已通过实机验证）**

### 范围

实现以下连续路径：

```text
MATERIAL_SELECTOR
→ 点击游戏内返回箭头
→ INTENSIFY_HOME
→ 点击目标槽
→ TARGET_SELECTOR
```

“不回到首页”指不返回游戏主页面；允许并要求经过强化首页。

### 验收

- 素材扫描完成前不得打开目标页；
- 关闭素材页后必须稳定识别强化首页；
- 不得使用 Android Back；
- 不得重新经过主页面或侧栏；
- 目标页打开失败时停止，不开始目标扫描；
- 素材扫描失败时执行素材页清理，但不打开目标页。

---

## B4：全量扫描强化目标页

**状态：IN PROGRESS（滚动性能优化与周期识别已实现并通过单测）**

### 当前进展与设计约束

- 舰船身份唯一由 **WSG-NCC** 判定（支持普通模式与遮罩重试），禁止 OCR 舰名或立绘匹配兜底。
- **OCR 仅限读取四项强化等级数值**，且仅在逻辑视口确立后延迟读取一次，禁止在微滚动阶段调用。
- 目标页微滚动阶段不完整卡片直接丢弃，不调用模型。
- 增加了输入脉冲补偿以跨越模拟器/游戏渲染死区，并在连续若干次相同完整卡片数时主动触发一次 WSG-NCC 周期性识别，保证 7 卡片视口演进与位移能被准确捕获。

失败后已返回强化首页，设备门禁已删除，没有选择舰船或修改库存。下一步只诊断目标页
滚动输入与首个有效 overlap 的反馈，不修改素材扫描和页面切换语义。

### 输出契约

生成不可变、有序的目标快照：

```text
TargetInventorySnapshot
- revision
- total
- ordered target occurrences
```

每个 occurrence 至少保留：

- revision-bound ref；
- ship ID 和身份；
- occurrence 序号；
- 当前强化属性；
- 权威属性上限；
- 原始有序位置。

### 验收

- 目标扫描必须发生在完整素材扫描之后；
- 使用目标页专用小滚轮和 overlap 规则；
- 不复用素材页滚动条拖动；
- 扫描成功或失败后均尝试返回强化首页；
- 双库存都成功后才能向调用方返回完整扫描对。

---

## B5：纯强化规划器

**状态：DONE（离线测试通过，等待完整实机目标快照输入）**

### 输入

- 完整、有序的素材 observation；
- 完整、有序的目标 observation；
- 每个目标当前属性和上限；
- 每种素材的强化贡献和星级；
- 允许使用的素材身份或保护规则；
- 默认最高允许星级；
- 单次强化最大素材数量。

### 输出

按执行顺序生成批次：

```text
IntensifyPlanBatch
- target_ref
- material_refs
- expected contribution/gains
- material revision
- target revision
```

同时返回未分配素材的原始相对顺序，供后续理论位置计算。

### 规则

- 规划器是纯逻辑，不截图、不点击、不访问 API；
- 每个素材 occurrence 最多分配一次；
- 满属性目标不分配素材；
- 默认排除高星、受保护、贡献为零和语义不完整素材；
- 单批不超过游戏素材选择上限；
- 一个目标所需素材不超过上限时，一次性放入同一批；
- 超过单批上限时才为同一目标拆分多个批次；
- 优先减少无效属性贡献和明显溢出；
- 相同评分时按目标和素材原始 occurrence 顺序稳定决策；
- 相同输入必须产生相同输出；
- 不依赖或修改页面坐标。

### 验收测试

- 同名多 occurrence 不丢失、不重复分配；
- 高星和受保护素材不进入计划；
- 满属性目标不生成批次；
- 单批容量正确；
- 只有超过容量时才拆批；
- tie-break 稳定；
- 未分配素材保持原始相对顺序；
- 所有批次中的素材 ref 全局唯一。

---

## B6：按规划结果选择目标和整批素材

**状态：TODO**

### 范围

对一个 `IntensifyPlanBatch`：

```text
强化首页
→ 打开目标页
→ 回到目标列表顶部
→ 按当前目标有序 index 定位
→ 选择并返回强化首页
→ 打开素材页
→ 回到素材列表顶部
→ 按当前剩余素材列表索引定位本批全部素材
→ 一次性确认素材选择
→ 返回强化首页
→ 执行一次强化
```

### 定位原则

- 坐标只由当前有序列表索引临时派生；
- 有序 occurrence 列表是唯一状态源；
- 每次进入选择页后先恢复到列表顶部；
- 一次性选中本批全部素材，不逐素材执行强化；
- 单个目标若有多个批次，完成前一批并更新状态后再进入下一批。

### 最低点击前检查

- 当前处于预期选择页；
- 已返回顶部；
- 理论行列在有效范围内；
- 当前可见卡片身份与计划期望一致；
- 已选素材数与批次大小一致。

### 失败规则

任一步骤无法确认时停止整个执行序列；不得猜测、自动点击强化重试或继续下一个目标。

---

## B7：动态维护素材快照并滚动重规划

**状态：TODO**

### 权威状态

执行期间只维护：

```text
remaining_materials: ordered list[MaterialOccurrence]
current_targets: ordered list[TargetOccurrence]
```

不维护第二套可写坐标表。

### 每批成功后的更新

1. 确认本批强化已经完成；
2. 从 `remaining_materials` 删除本批使用的 occurrence；
3. 保持其余 occurrence 原始相对顺序；
4. 更新当前目标的属性；
5. 使用新列表 index 重新推导全部剩余素材理论位置；
6. 对剩余素材和目标重新运行纯规划器；
7. 执行新的首个批次。

### 理论位置

```text
row = index // column_count
column = index % column_count
```

实际滚动由目标 row 相对当前顶部可见行决定。任何位置均为派生值，不能反向修改有序列表。

### 成功判据

从内存快照删除素材前，至少确认：

- 强化操作流程已经结束；
- 素材选择状态已清空；
- 目标属性按预期方向变化。

结果不确定时：

- 不删除素材；
- 不更新目标；
- 不执行下一批；
- 整个序列停止并报告当前批次。

### 验收测试

- 删除首部、中部、尾部和多个 occurrence 后顺序正确；
- 同名 occurrence 删除数量正确；
- 理论 row/column 随 index 前移；
- 已消耗 ref 不会再次出现在规划中；
- 目标属性更新后会改变后续规划；
- 失败结果不会修改内存快照；
- 重规划保持确定性。

---

## B8：API、GUI 与实机验收

**状态：TODO**

### 依赖

必须在 B1～B7 均完成后开始。

### 范围

- 后端提供单次、串行的自动强化用例入口；
- GUI 只提交策略和用户明确启动意图，不提交伪造库存或坐标；
- 执行期间持有唯一设备 Lease；
- GUI 显示当前目标、批次进度、剩余素材数和停止原因；
- 不接入第二调度器；是否接入正式 Scheduler 另行确认。

### 实机验收顺序

1. 只执行导航验收；
2. 执行素材和目标完整扫描；
3. 只输出规划，不选择卡片；
4. 执行真实选择后取消，确认库存不变；
5. 经用户对新扫描和新规划明确授权后，执行一次低星 direct 批次；
6. 验证目标属性变化、素材减少和理论位置更新；
7. 再决定是否开放连续多目标执行。

---

## 当前并发开发安排

| 工作项 | 状态 | 范围 | 下游消费者 |
|---|---|---|---|
| P1 | DONE | B5 纯规划器与测试 | B6/B7 |
| N1 | DONE | B3/B4 素材优先扫描顺序与导航测试 | B5/B6 |
| 集成验收 | DONE | 合并 P1/N1、运行专项测试、更新本文状态 | 本轮交付 |

本轮集成验证：

```text
uv run --extra dev --frozen pytest -q tests/unit/ui/test_intensify_planner.py \
  tests/unit/ui/test_intensify_snapshot_scan.py \
  tests/unit/ui/test_material_first_intensify.py
24 passed

uv run --extra dev --frozen pre-commit run ruff-check --files autowsgr/ui/intensify_planner.py \
  autowsgr/ui/intensify_snapshot_scan.py \
  tests/unit/ui/test_intensify_planner.py \
  tests/unit/ui/test_intensify_snapshot_scan.py
All checks passed

uv run --extra dev --frozen pytest -q tests/unit/ui/test_intensify_inventory_semantics.py \
  tests/unit/ui/test_intensify_workflow.py \
  tests/unit/ui/test_intensify_planner.py \
  tests/unit/ui/test_intensify_snapshot_scan.py \
  tests/unit/ui/test_material_first_intensify.py
69 passed
```

## 2026-08-29 实机验收进度

| 用户批次 | 实机结果 |
|---|---|
| 1. 从首页进入强化素材页 | 通过 |
| 2. 全量扫描强化素材库 | 通过 |
| 3. 退出素材库并直接进入强化目标选择页 | 通过；经过强化首页，不返回游戏主页面 |
| 4. 全量扫描强化目标页 | 阻塞；目标列表滚动没有产生可观察变化 |
| 5. 自动规划素材匹配 | 离线实现和测试通过；因实机目标快照未完成，本轮未运行 |
| 6. 选择、强化和动态维护素材快照 | 尚未实现 |

本次实机测试只调用导航、只读扫描和纯规划器入口，不选择目标或素材，不点击强化。
失败清理后页面为强化首页，临时设备门禁不存在，未创建半成品扫描结果。

## 本轮禁止范围

- 不操作 Cetus 或其他设备；
- 不点击强化或确认；
- 不开放 `/api/intensify`；
- 不修改 GUI；
- 不接入 Scheduler；
- 不提交或推送 Git；
- 不改动无关代码和用户已有工作树内容。
