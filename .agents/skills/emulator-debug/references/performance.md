# 测量连接、取图和 ADB 耗时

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
