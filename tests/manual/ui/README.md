# UI 控制器手动测试

[离线 UI 用例](../../unit/ui/) 由 pytest 执行。这里的脚本会连接设备并点击游戏界面。
在仓库根目录运行，先确认 `usersettings.yaml`、当前账号和设备序列号。

## 运行单个页面

```bash
uv run --extra dev --frozen python tests/manual/ui/main_page/e2e.py --help
uv run --extra dev --frozen python tests/manual/ui/main_page/e2e.py
uv run --extra dev --frozen python tests/manual/ui/map_page/e2e.py emulator-5554 --auto --debug --pause 2
```

脚本先识别页面，必要时尝试自动导航。交互模式下可手动切换页面，按 Enter 执行、`s` 跳过、
`q` 中止。使用 `--auto` 时无法到达目标页面会退出。出征准备页还支持 `--chapter` 和
`--map-node`。可用 `--help` 查看范围和前置条件。

## 批量运行

批量入口按目录名排序，依次在独立进程中执行每个 `*/e2e.py`。所有脚本使用同一设备和
`--auto` 模式。某一页面失败后继续运行其他页面，最终任一页面失败时返回非零退出码。

```bash
uv run --extra dev --frozen python tests/manual/ui/run_all_e2e.py --serial emulator-5554 --pause 2
```

PowerShell 下也可运行以下命令。

```powershell
.\tests\manual\ui\run_all_e2e.ps1 -Serial emulator-5554 -Debug -Pause 2
```

| 输出 | 位置 |
|---|---|
| 每页的步骤与截图路径 | `logs/e2e/<page>/e2e_report_<page>.json` |
| 批量运行的标准输出与错误 | `logs/e2e_all/<page>/stdout.log`、`stderr.log` |
| 汇总 | `logs/e2e_summary.json`，可用 `--output` 或 `-Output` 指定 |

未生成本轮页面报告时，汇总中的 `report_file` 为空。

## 各控制器覆盖范围

| 脚本 | 前置页面 | 测试步骤概要 |
|---|---|---|
| `main_page/e2e.py` | 主页面（母港） | 验证识别 → 读状态 → 跳转地图/任务/侧边栏/后院并返回 |
| `map_page/e2e.py` | 地图选择页（出征面板） | 验证识别 → 读状态 → 5个面板切换 → 章节前进/后退 → 返回主页面 |
| `sidebar_page/e2e.py` | 侧边栏 | 验证识别 → 进入建造（4标签）→ 进入强化（3标签）→ 进入好友 → 关闭返回主页面 |
| `backyard_page/e2e.py` | 后院 | 验证识别 → 进浴室并返回 → 进食堂并返回 → 返回主页面 |
| `mission_page/e2e.py` | 任务页面 | 验证识别 → 返回主页面 |
| `build_page/e2e.py` | 建造页面（侧边栏进入） | 验证识别 → 读当前标签 → 4标签切换 → 返回侧边栏 |
| `intensify_page/e2e.py` | 强化页面（侧边栏进入） | 验证识别 → 读当前标签 → 3标签切换 → 返回侧边栏 |
| `friend_page/e2e.py` | 好友页面（侧边栏进入） | 验证识别 → 返回侧边栏 |
| `bath_page/e2e.py` | 浴室（后院进入） | 验证识别 → 读修理状态 → 返回后院 |
| `canteen_page/e2e.py` | 食堂（后院进入） | 验证识别 → 返回后院 |
| `battle_preparation/e2e.py` | 出征准备页面 | 队伍、面板与自动补给状态 |
| `decisive_battle_page/e2e.py` | 决战总览页面 | 页面与决战状态识别 |
| `event_page/e2e.py` | 活动地图页面 | 活动入口、地图识别与页面返回 |

## 添加页面

在新的子目录中创建 `e2e.py`，通过 [公共框架](_framework.py) 的
`parse_e2e_args` 和 `run_page_test` 统一处理参数、导航、报告与设备释放。
将测试步骤放在 `run_test(runner)`，只有直接运行脚本时才调用 `main()`。
