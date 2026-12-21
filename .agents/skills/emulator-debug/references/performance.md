# 测量连接、取图和 ADB 耗时

## 设置视频流帧率上限

在现有配置的 `emulator` 下添加 `max_fps: 30` 即可试用。该字段只接受非负整数，
省略或设为 `0` 时不限帧。用[离线预览](../../autowsgr-usage/SKILL.md#先离线核对)
检查 `emulator_max_fps`。下次按该配置创建控制器时生效，不会热更新正在执行的任务。

上限只影响 scrcpy 推流。游戏本身帧率、分辨率和码率不变。静止画面可能没有新帧。
对比时保持相同实例、场景和分辨率，检查进程 CPU、操作反馈延迟和短暂弹窗识别。
若反馈变慢或出现漏识别，恢复 `0` 并重新建立控制器。下方单独运行的测速脚本
直接构造控制器，不读取用户配置。

## 无触控测速

1. 先按[连接检查](../SKILL.md#2-核对-adb-连接)核实设备。测试会推送并启动 scrcpy 服务、读取当前画面、执行 `echo ok` 并断开。避开有其他控制任务的实例。无需登录、发出触控或存图。
2. 在仓库根目录运行[测速脚本](../scripts/measure.py)，替换示例序列号。多开横评时逐台测试，统一分辨率、CPU、内存、前台场景和预热状态，记录系统版本、渲染模式与样本量。

```sh
uv run --no-sync python .agents/skills/emulator-debug/scripts/measure.py --serial emulator-5578 --samples 20
```

3. 读取标准输出 JSON。`connect_ms` 是一次建连到首帧的耗时。`screenshot` 是读取最近解码帧的耗时，同一帧可能读多次。`shell_rtt` 是 ADB 往返。后两项均排除预热，比较 `n`、`p50_ms` 和 `p90_ms`，多轮复测后说明波动。标准错误中的底层日志可能含设备信息。
4. 不用取图耗时推算游戏 FPS。评估新帧可记录 `capture_frame().sequence` 随时间的变化。评估实际操作完成时间需要用户允许具体页面切换，记录发起操作至目标页首次稳定识别的耗时，失败与超时单列。

## 需要触控时

[触控基准程序](../scripts/benchmark_emulator.py)的默认动作包括反复点击中心和横滑，次数设为零也有预热。禁止在游戏界面用它模拟单次页面切换。只有用户允许触控压测、目标是安全的测试画布时才启用相应项。示例仅在已核实的测试画布上运行。

```sh
uv run --no-sync python .agents/skills/emulator-debug/scripts/benchmark_emulator.py --serial emulator-5578 --clicks 5 --swipes 3 --skip burst
```

实际另有 3 次预热点击、2 次预热滑动。控制器耗时包含内置延迟。原程序的 `--json` 会写入设备标识并覆盖同名文件，先指定私有新路径，分享前脱敏。
