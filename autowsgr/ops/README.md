# 操作层测试

[离线用例](../../tests/unit/ops/) 验证任务编排、状态变化和异常处理。运行某个模块时可指定测试文件。

```bash
uv run --extra dev --frozen pytest -n0 --no-cov tests/unit/ops/test_normal_fight.py
```

## 手动验证

[操作脚本](../../tests/manual/ops/) 会连接设备。运行前确认 `usersettings.yaml`、
设备序列号、账号、编队和资源。部分脚本启动后直接操作游戏，解装会移除舰船。

从仓库根目录运行，使用 `--help` 查看当前选项。第一个位置参数为可选的设备序列号。
计划可以传 YAML 路径，也可以传 `autowsgr/data/plan/` 下相应分类的计划名。

```bash
uv run --extra dev --frozen python tests/manual/ops/normal_fight.py --help
uv run --extra dev --frozen python tests/manual/ops/campaign.py --help
uv run --extra dev --frozen python tests/manual/ops/scheduler.py --help
```

| 脚本 | 验证内容 | 可选参数示例 |
|---|---|---|
| `startup.py` | 重启配置中的游戏并等待有效截图 | `--package` 临时覆盖包名 |
| `normal_fight.py` | 常规战 | `--plan 7-4周常` |
| `event_fight.py` | 活动战 | `--plan H5A夜战` |
| `scheduler.py` | 活动战与定时远征 | `--times 1 --expedition-interval 900` |
| `campaign.py` | 战役 | 设备号后接战役名和次数 |
| `decisive_battle.py` | 决战 | `--chapter 6 --times 1` |
| `exercise.py` | 演习 | `--fleet 1 --rival 3` |
| `expedition.py` | 收取远征 | |
| `build.py` | 收取已完成的建造 | |
| `repair.py` | 浴室修理 | |
| `destroy.py` | 解装舰船 | `--types` 限定舰种，确认前检查筛选范围 |
| `cook.py` | 食堂做菜 | 设备号后接菜谱编号 1 到 3 |
| `reward.py` | 领取任务奖励 | |

页面识别与导航可单独运行 [UI 测试](../../tests/manual/ui/README.md)。
