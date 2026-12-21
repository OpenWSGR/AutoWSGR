# 调度器与 HTTP 服务

> 返回 [架构概述](README.md)

本文档描述 AutoWSGR 的两种运行模式：脚本直接调度 (Scheduler) 和 HTTP 服务 (Server)。

---

## 启动器 (Launcher)

**文件**: `autowsgr/scheduler/launcher.py`

Launcher 是系统的 "零到就绪" 引导器，将配置加载、设备连接、OCR 初始化和游戏启动串成一条流水线。

### 启动链

```
load_config()       → UserConfig (YAML → Pydantic)
    ↓
connect()           → ScrcpyController (ADB + scrcpy 连接)
    ↓
create_ocr()        → FastOCREngine (模型加载)
    ↓
build_context()     → GameContext(ctrl, config, ocr)
    ↓
ensure_ready(ctx)   → 确保游戏运行并在主页面
```

### 配置查找顺序

1. 显式传入的 `config_path` → 直接加载
2. `config_path=None` → `ConfigManager` 自动检测当前目录下 `usersettings.yaml`
3. 以上均不存在 → 内置默认值

### 便捷函数

```python
from autowsgr.scheduler.launcher import launch

# 只需连接设备时，传入 ensure_game=False。
ctx = launch('usersettings.yaml')
try:
    print(ctx.ctrl.resolution)
finally:
    ctx.ctrl.disconnect()
```

`Launcher.launch()` 在连接、构造上下文或检查游戏就绪的过程中失败时，会尝试断开本次创建的控制器，清理失败也会保留原始启动异常。启动成功后，调用方负责在使用完毕时断开控制器。

### Launcher 分步使用

```python
from autowsgr.scheduler.launcher import Launcher

launcher = Launcher(config_path='usersettings.yaml')
launcher.load_config()
ctrl = launcher.connect()
try:
    ctx = launcher.build_context()
    launcher.ensure_ready(ctx)
finally:
    ctrl.disconnect()
```

分步模式适合单元测试和自定义流程。

---

## 任务调度器 (TaskScheduler)

**文件**: `autowsgr/scheduler/scheduler.py`

面向脚本使用场景的简单顺序调度器。

### 基本用法

```python
from autowsgr.scheduler import launch, TaskScheduler, FightTask

ctx = launch('usersettings.yaml')

scheduler = TaskScheduler(ctx, expedition_interval=15 * 60)
scheduler.add(FightTask(runner=my_event_runner, times=30))
scheduler.add(FightTask(runner=my_normal_runner, times=5))
results = scheduler.run()  # → list[FightTask] (含结果)
```

### 调度逻辑

```
for task in tasks (FIFO):
    for round in range(task.times):
        maybe_collect_expedition()  # 检查间隔
        result = runner.run()
        if result.flag == DOCK_FULL:
            break  # 跳过该任务剩余轮次
print_summary()
```

1. 按提交顺序 (FIFO) 依次执行每个 `FightTask`
2. 每轮战斗前检查远征间隔，超时则插入 `collect_expedition()`
3. 遇到船坞满 (`DOCK_FULL`) 跳过当前任务剩余轮次
4. 全部完成后打印汇总

`run_daily()` 在触发器队列为空时检查主页面浮层，然后等待
`ctx.stop_event.wait(idle_sleep)`。超时后继续检查触发器。设置该上下文的
`stop_event` 可提前唤醒空闲调度器，正在执行的操作仍需到达协作停止点。

### FightRunnerProtocol

调度器通过协议 (`Protocol`) 定义 Runner 接口：

```python
@runtime_checkable
class FightRunnerProtocol(Protocol):
    def run(self) -> CombatResult: ...
```

- `NormalFightRunner` / `EventFightRunner` → 天然满足
- `CampaignRunner` / `ExerciseRunner` → 返回 `list[CombatResult]`，调度器自动使用 `BatchRunnerAdapter` 包装

### BatchRunnerAdapter

```python
class BatchRunnerAdapter:
    def run(self) -> CombatResult:
        results = self._inner.run()  # → list
        return results[-1] if results else CombatResult(flag=OPERATION_SUCCESS)
```

将返回列表的 Runner 适配为单次协议。

### FightTask 数据类

```python
@dataclass
class FightTask:
    runner: object        # Runner 实例
    times: int = 1        # 执行次数
    name: str = ''        # 任务名称 (日志用)
    # 运行时状态
    completed: int        # 已完成轮次
    results: list[CombatResult]  # 每轮结果
```

### 远征自动检查

- `expedition_interval`: 检查间隔 (秒)，默认 900 (15 分钟)
- 设为 0 或负数禁用
- 使用 `time.monotonic()` 计时，不受系统时钟调整影响

---

## HTTP 服务 (Server)

**文件**: `autowsgr/server/main.py`

基于 FastAPI 的 HTTP/WebSocket 接口，供前端 UI 调用。

### 启动

```bash
uvicorn autowsgr.server.main:app --host 0.0.0.0 --port 8000
```

### 路由结构

```
POST /api/system/start    → 启动系统 (加载配置+连接模拟器)
POST /api/system/stop     → 停止系统

POST /api/task/start       → 启动任务
POST /api/task/stop        → 请求停止当前任务
GET  /api/task/status      → 查询任务进度或最终结果
GET  /api/game/*           → 游戏状态查询

POST /api/expedition/*     → 远征操作
POST /api/build/*          → 建造操作

GET  /api/health           → 健康检查

WS   /ws/logs              → 实时日志流
WS   /ws/task              → 任务状态更新
```

路由按功能拆分到子模块：

| 模块               | 前缀               | 职责           |
|--------------------|---------------------|----------------|
| `routes/system.py` | `/api/system/*`     | 系统管理       |
| `routes/task.py`   | `/api/task/*`       | 任务执行       |
| `routes/game.py`   | `/api/game/*`       | 游戏状态查询   |
| `routes/ops.py`    | `/api/expedition/*` | 操作类接口     |
| `routes/health.py` | `/api/health`       | 健康检查       |

### 设备操作互斥

系统启动、远征收取等直接操作设备的接口与后台战斗任务共用一个设备令牌。
设备被占用时，新的设备操作返回 HTTP 409。

取消请求时，调用方仍会收到 `CancelledError`。由于 `asyncio.to_thread` 中已运行的线程会继续执行，
`exclusive_device_operation` 让已开始的路由处理函数执行完毕，在清理结束后释放令牌。
例如，远征收取期间调用 `/api/system/stop` 会返回 HTTP 409 并保留当前上下文。
系统启动期间，停止请求会等待启动流程退出，再处理启动结果。

### 全局上下文管理

```python
_ctx: Any = None  # 全局 GameContext

def get_context() -> Any:
    if _ctx is None:
        raise RuntimeError('系统未启动')
    return _ctx
```

HTTP 服务使用全局 `_ctx` 保存 `GameContext`。通过 `POST /api/system/start` 初始化。

`config_path` 可选择服务工作目录内的 YAML 或 GUI 用户数据目录下的 `usersettings.yaml`。
服务端可在启动前设置 `AUTOWSGR_CONFIG_DIR` 额外允许一个受信任的本机配置目录。
请限制这些目录的写入权限。开启模拟器自动重启的配置可以指定本机厂商管理工具的位置。
HTTP 接口拒绝越出允许目录的链接和网络共享，Windows 还要求配置与自动重启工具位于本机固定磁盘。
直接调用 Python 的 `launch()` 不受 HTTP 配置目录限制。

### 生命周期

服务启动时将事件循环交给 `TaskManager`。调用 `POST /api/system/stop` 和退出 FastAPI 的 `lifespan` 时，都会通过 `shutdown_system()` 回收上下文。

1. 如有运行中的任务，先请求停止。即使任务已报告终态，仍调用 `wait_for_completion()` 等待执行线程实际退出，最多等待 30 秒。
2. 在生命周期锁内取得设备独占权后，在线程中调用控制器的 `disconnect()`，回收 scrcpy 解码线程和连接。此时取消停止请求也会等断开操作结束才释放设备。
3. 断开成功后清空 `_ctx`。重复停止返回成功，不会再次断开。

任务等待超时或断开失败时，停止接口返回 `success=false`。其他操作占用设备时立即返回 HTTP 409。这些情况下均保留上下文，待操作结束或故障排除后可重试停止。

服务退出时，等待生命周期锁、任务线程和设备空闲共用 30 秒期限。其他操作占用设备时会先让出生命周期锁再重试，使已取得设备的启动操作也能完成。超时后记录错误并保留上下文，不强制断开使用中的设备。已开始的断开操作会执行完毕。

---

## 任务管理器 (TaskManager)

**文件**: `autowsgr/server/task_manager.py`

处理 HTTP 任务请求的异步执行层，独立于脚本模式的 `TaskScheduler`。

### 状态机

```
IDLE → RUNNING ─┬→ COMPLETED
                ├→ FAILED
                └→ STOPPING ─┬→ STOPPED
                             └→ FAILED
```

### 请求停止与确认结束

| 阶段 | `POST /api/task/stop` | `GET /api/task/status` |
|------|----------------------|------------------------|
| 运行中或正在停止 | 成功受理，`data` 包含同一个 `task_id` 和 `status="stopping"` | 受理后返回 `status="running"` 和 `stop_requested=true`，保留进度，`result` 为 `null` |
| 已退出或空闲 | 成功返回「没有正在运行的任务」，不改变终态 | 已退出时返回 `stopped`、`completed` 或 `failed` 及结果摘要，未启动过任务时返回 `idle` |

GUI v2.1.2 的[手动停止](https://github.com/yltx/AutoWSGR-GUI/blob/v2.1.2/src/model/scheduler/Scheduler.ts#L391-L415)
和[条件停止](https://github.com/yltx/AutoWSGR-GUI/blob/v2.1.2/src/model/scheduler/Scheduler.ts#L1027-L1058)
都将查询中的非 `running` 视为任务已退出。因此任务轮询接口默认将 `stopping` 映射为
`running` 加 `stop_requested=true`。新客户端可用 `GET /api/task/status?include_stopping=true`
直接获取 `status="stopping"`，与停止响应、系统状态、健康检查中的当前任务以及
WebSocket 的 `task_update.status` 一致。两种轮询方式都只在停止中返回 `stop_requested` 标志。

- 首次停止请求设置协作停止事件并推送进度。重复请求不重复触发通知。停止期间再次启动返回 HTTP 409。
- 线程退出后才提交终态并发送一次 `task_completed`。消息中的 `status` 区分三种终态，
  保留 `task_id`、`success`、`result` 和 `error`。只有 `completed` 的 `success` 为 `true`。
  如果通知未送达，仍可通过轮询确认同一任务 ID 的终态。
- 停止请求先被受理时，正常返回、未开始首轮或被中断且无明确错误的轮次归为 `stopped`。
  执行器抛出的异常、明确报告的任务或轮次错误归为 `failed`。异常没有消息时，`error` 使用异常类型名。
  已完成的轮次保留在 `result.details`。
  如果工作线程已经退出，迟到的停止请求不会改写结果。

### 执行模型

```python
task_manager.start_task(
    task_type='normal_fight',
    total_rounds=10,
    executor=my_executor_fn,  # Callable[[TaskInfo], TaskOutcome]
)
```

- 单任务串行: 同一时刻只允许一个运行中任务
- 后台线程: 战斗在独立线程执行，不阻塞 FastAPI 事件循环
- WebSocket 通知: 进度和完成状态通过 `ws_manager` 推送

### TaskInfo 数据类

```python
@dataclass
class TaskInfo:
    task_id: str              # UUID-based ID
    task_type: str            # 任务类型标识
    status: TaskStatus
    current_round: int        # 当前进度
    total_rounds: int         # 总轮次
    current_node: str | None  # 当前节点
    results: list[dict]       # 结果列表
    stop_requested: bool      # 停止请求标志
```

### 关键方法

| 方法                  | 调用方      | 说明                        |
|-----------------------|------------|-----------------------------|
| `start_task()`        | 路由层      | 创建任务并启动后台线程       |
| `request_stop()`      | 任务路由    | 在锁内受理停止并返回对应的任务 ID，无活动任务时返回 `None` |
| `stop_task()`         | 系统生命周期 | 请求停止，返回是否有任务在运行或停止中 |
| `wait_for_completion()` | 系统生命周期 | 在锁外等待工作线程退出，超时返回 `False` |
| `update_progress()`   | 执行线程    | 更新进度并推送 WebSocket     |
| `add_result()`        | 执行线程    | 添加一轮结果                 |
| `should_stop()`       | 执行线程    | 检查是否应停止               |

### 线程-事件循环桥接

工作线程返回结果并释放设备占用。事件循环在工作线程退出后确认终态，查询和等待方也能
完成同一次确认。进度和完成通知在任务锁内按顺序通过 `run_coroutine_threadsafe` 投递，
网络发送由事件循环异步处理。

---

## WebSocket 管理器

**文件**: `autowsgr/server/ws_manager.py`

管理 WebSocket 连接的多播广播器：

- `connect(ws)` / `disconnect(ws)`: 连接生命周期管理
- `send_task_update()`: 推送任务进度
- `send_task_completed()` 推送任务完成、失败或停止通知
- 心跳: 客户端发送 `{"type": "ping"}`，服务端回复 `{"type": "pong"}`

---

## 脚本模式 vs 服务模式

| 对比项        | 脚本模式 (`TaskScheduler`)   | 服务模式 (`Server`)           |
|---------------|------------------------------|-------------------------------|
| 调用方式      | Python 脚本直接调用          | HTTP/WebSocket 请求           |
| 任务执行      | 主线程同步顺序执行           | 后台线程异步执行              |
| 远征检查      | 内置定时检查                 | 手动触发                      |
| 进度查看      | 日志输出                     | WebSocket 实时推送            |
| 多任务        | 顺序执行多任务               | 单任务串行                    |
| 停止控制      | `ctx.stop_event.set()`       | `stop_task()` 协作停止        |

---

## 与其他模块的关系

- **下游**: [ops](ops.md) 的各类 Runner 和操作函数
- **下游**: [context-and-config](context-and-config.md) 的 GameContext 与 ConfigManager
- **下游**: [infra](infra.md) 的日志与配置系统
