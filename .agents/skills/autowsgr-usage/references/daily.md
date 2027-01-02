# 日常调度

在仓库根目录运行 `uv run examples/auto_daily.py --config local.yaml`。请指定已核实的配置文件，避免同时启动多个实例。

周挂机在 `daily_automation.weekly_chapters` 下按章节号填写，例如 `1: {fleet_id: 3, ships: [舰名甲, 舰名乙]}`。替换为现场核实的舰队和有序舰名，关闭其他常规出击和满仓处理。每十分钟最多尝试一场，进度不变最多三场。只处理任务页明确读出的旗舰击破任务。领奖需开启 auto_gain_bonus。保留配置旁的 weekly.sqlite3，未决操作先核对。

`decisive_battle.disk_free_slots: 2` 配合 auto_decisive 每六小时检查一次，续打已有进度。仅 allow_reset 开启且能读出磁盘库存、容量和确认框实际消耗时才允许在预算内重置，不买盘。

## 先确定运行方式

- 只改配置或解释现有任务时，按[离线预览](../SKILL.md#先离线核对)检查后交付。只收一次奖励或远征用[单次操作](operations.md)，只出击一次用[战斗次数控制](combat.md#区分尝试与达标)。
- 需要持续检查、按优先级运行多种任务或跨日运行时，使用 [auto_daily.py](../../../../examples/auto_daily.py)。它会常驻，有限次数的出击做完后仍可能继续其他任务或等到次日。

## 写入实际配置

默认用安装工具生成的 `local.yaml`。下面是用户明确要求「只定时收取并重新派遣已有远征」时的最小完整示例。改成已核实的实例、渠道和序列号。WSL 还需指定可访问的 `emulator.path`。已有配置保留无关字段，合并修改，避免整份覆盖。

```yaml
emulator:
  type: MuMu
  serial: "127.0.0.1:16384"
account:
  game_app: 官服
dock_full_mode: 0
daily_automation:
  auto_expedition: true
  auto_gain_bonus: false
  auto_battle: false
  auto_exercise: false
  auto_normal_fight: false
  auto_bath_repair: false
```

存在 `daily_automation` 段时，下表六个开关**默认全开**。对目标清单显式写清开关，注意不能用空字典表示全部停用。按[调度优先级](../../../../autowsgr/scheduler/daily_plan.py)从上到下核对。

| 开关 | 执行范围 |
| --- | --- |
| `auto_expedition` | 收取并重新派遣已安排的远征。用户不允许重派时不要调用。 |
| `auto_gain_bonus` | 按远征检查周期尝试领奖，可独立开启。 |
| `auto_battle` | 战役按 `battle_type` 执行至次数耗尽，默认 `困难自动`。`auto_set_support` 默认关。 |
| `auto_exercise` | 分时段挑战可用对手，核对 `exercise_fleet_id`，未指定时使用第 1 舰队。 |
| `auto_normal_fight` | 按 `normal_fight_tasks` 执行常规或活动战，列表默认为空。 |
| `auto_bath_repair` | 空闲时尝试填满可用修理槽，用 `bath_repair_blacklist` 排除指定中文舰名。无限出击可能长期占用队列。 |

返回母港时会关闭误开的「提督信息」，确认弹窗消失后再检查远征和任务红点。战役、演习、常规出击各自记录操作失败（`action failed`）。连续失败时，重试间隔依次为 1、2、4、8、10 分钟，之后保持 10 分钟。常规和活动出击共用同一间隔，失败不扣次数。空闲时检查弹窗出错也按此规则独立重试。其他已启用任务仍可执行。

## 日常决战与重连

- 在 `examples/auto_daily.py` 使用 `daily_automation.auto_decisive: true` 时，另配 [决战](decisive.md) 的 `decisive_battle` 段，关闭常规战计划。每次启动按指定轮数运行，期间共享远征、奖励和维修等触发器。通关或暂离后继续日常，异常退出时先核对进度。不允许重置、快修或解装时，分别将 `allow_reset`、`use_quick_repair`、`full_destroy` 设为 false。
- 只有单账号、固定设备且关闭模拟器自动重启时，才可将 `daily_automation.remote_login_server` 设为选区显示的完整名称。默认为空。任务间发现顶号或退回标题页会等待一小时，取得同一视频流的新帧并核实提示或选区后才操作。再次顶号重新计时。仅母港弹层不触发冷却。
- 同一配置只开一个进程，保留配置旁的 `.session.sqlite3` 文件。取帧失败时保留未消费的等待记录。已发出输入但结果未明、任务中断或未确认回港时停下核对，勿删除记录或自动重放。重连不证明四队已续派，须核对游戏内的实际队伍、路线和计时。

## 日常战役

- `daily_automation.battle_quick_repair` 默认开启。禁止战役快修时设为 false，舰船受损或槽位识别不全时不出击。该选项只管战役。

- `困难自动` 和 `简单自动` 保留所选难度，首次执行时读取战役页的五种改造核心库存，选库存最少的舰种。并列时按驱逐、巡洋、战列、航母、潜艇的顺序取第一个。同一计划当天沿用该目标，跨过本地零点或重启计划后重新选择。
- 只有连续两帧确认全部库存才会选关。识别失败会暂缓战役，普通日常至少等 60 秒再试，决战等待维修期间至少等 10 分钟。离线预览只显示配置模式，实际选关查看运行日志。
- 旧配置明确写了 `困难潜艇` 等[固定战役](combat.md#战役与演习)时仍按原目标执行。用户要求自动选择时，修改已有的 `daily_automation.battle_type`，并确认 `auto_battle` 已开启。

## 日常演习

每次最多打一场。对手详情已显示「挑战结果」时，关闭详情并确认回到演习列表，再检查下一位。没有可挑战对手时等到下个时段。若选人后一直停留在列表且本轮未开战，普通日常至少等 60 秒再试，决战等待维修期间至少等 10 分钟。

## 日常出击

以下示例只让第 3 舰队执行一次计划，按脚本统计的当日掉船上限停刷。合并进已有配置时保留其他已确认任务。先按[战斗计划](combat.md)核实是否换船、评级、SL 和修理，再检查[满仓策略](operations.md#船坞满时)。

```yaml
daily_automation:
  auto_expedition: false
  auto_gain_bonus: false
  auto_battle: false
  auto_exercise: false
  auto_bath_repair: false
  auto_normal_fight: true
  stop_max_ship: true
  normal_fight_tasks:
    - name: 9-2速刷胖次
      fleet_id: 3
      times: 1
```

- 先按列表顺序完成有次数的计划，再轮换无限计划。只写计划名或省略 `times` 表示无限。计划解析失败时调度器可能跳过该项继续其他任务，启动前先逐个预览。旧版 `TaskRunner` 的轮换练级配置改用[位置和替补](combat.md#按位置设置备选舰船)。
- `stop_max_ship` 对应 500 艘，`stop_max_loot` 对应 50 个战利品。只限制该[触发器](../../../../autowsgr/scheduler/triggers.py)派发的常规和活动计划。开启任一上限后，每次出击前会到出征面板复核，达到上限就跳过，跨日重置。快速和慢速结算都只累计识别出的舰船；战利品以面板读数为准，不从掉落页面推断。
- 只要求读到已开启上限的计数。启动时读不到会禁用本次会话的出击触发器；运行中复核失败则按操作失败间隔重试，不会按零放行。其他任务仍可运行。请查 OCR 日志，重启前核对已完成进度。
- 当前快修操作未累计 `quick_repair_used`，不能以 `quick_repair_limit` 保证消耗上限。用户要求不动快修时，常规出击准备使用顶层 `repair_manually: true`，需要修理时会报错。日常可能继续调度，遇到此类错误及时停止。

## 启动、核验与停止

在[核对配置和授权](../SKILL.md)后启动。只有这个日常示例接受下列参数。

```sh
uv run --no-sync python examples/auto_daily.py --config local.yaml --expedition-interval 600
```

- 周期单位是秒，默认 600。保留这次运行的进程或终端句柄。核对日志里的实际配置文件、目标实例、注册的任务及首轮结果。远征、领奖和派修的异常可能只记录警告，不能仅看调度器返回值。
- 要停止时先向该实例对应的任务发送一次 Ctrl+C，等当前任务退出并核对进程。第二次会强制中断。超时、状态未知时先查日志和画面，避免重复派发或重启其他实例。
