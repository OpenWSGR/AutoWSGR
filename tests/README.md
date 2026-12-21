# 测试指南

在仓库根目录运行以下命令。开发依赖由 `dev` extra 提供，CI 使用提交的 `uv.lock`。

```bash
uv sync --extra dev --frozen
uv run --extra dev --frozen pytest
uv run --extra dev --frozen pre-commit run --all-files
```

## 离线测试

CI 在 Ubuntu x64 上运行 Python 3.12、3.13 和 3.14，在 Windows x64 和 macOS ARM64 上运行
Python 3.12。五个组合均运行完整离线单测，仅 Ubuntu 3.12 上传覆盖率和测试结果到 Codecov。
Ubuntu 任务验证 WSL 所依赖的 Linux 环境中的基本行为，不覆盖真实 WSL 集成场景。

pytest 默认只收集 [unit/](unit/)，不连接模拟器。全量运行使用 xdist 并行执行，
覆盖率报告位于 `htmlcov/index.html`。调试单个模块时可以关闭并行和覆盖率。

```bash
uv run --extra dev --frozen pytest -n0 --no-cov tests/unit/ui/battle/fleet_change/
uv run --extra dev --frozen pytest -n0 --no-cov tests/unit/server/routes/test_ops.py
```

- 按实现模块放置用例，例如 `autowsgr/ops/repair.py` 对应 `unit/ops/test_repair.py`。
  同一功能的多种输入用参数化表达。跨层约定放在 [unit/contracts/](unit/contracts/)。
- 断言可观察的结果和副作用，覆盖正常路径及关键失败路径。设备、网络和耗时等待在边界处替换。
  用例共用的 fixture 放在最近的 `conftest.py`，生成文件用 `tmp_path`。
- [fixtures/](fixtures/) 保存可随仓库分发的小样本。使用 [images.py](images.py) 的
  `read_rgb` 加载截图。只依赖私有截图的用例在缺少样本时跳过，使用 `pytest -rs` 查看原因。

强化实测样本默认从 `tests/fixtures/live-intensify/` 读取，可通过
`AUTOWSGR_LIVE_FIXTURE_ROOT` 指向本机已有的样本根目录。另见[本地视觉回归图片库](../docs/developer/test_pkg.md)。

[WSG-NCC 真实 CPU 测试](unit/vision/test_ship_card_recognizer.py)用合成图片现场构建码本，
验证低分拒识和正确匹配。默认 `uv sync` 安装锁定的 `cascade-ncc`，缺少引擎会导致测试失败。
Ubuntu 3.12 还会从 sdist 构建 wheel，在隔离环境中用内置引擎重跑该测试。

## 手动验证

[操作脚本](../autowsgr/ops/README.md) 和 [UI 脚本](manual/ui/README.md) 会连接设备，
部分操作会消耗游戏资源或改变账号状态。先确认设备、账号和操作范围。
有 `usersettings.yaml` 时沿用其中的配置，命令行设备号优先。无配置时使用已运行的
ADB 设备，省略设备号时自动检测。以下命令只显示帮助。

```bash
uv run --extra dev --frozen python tests/manual/ops/normal_fight.py --help
uv run --extra dev --frozen python tests/manual/ui/main_page/e2e.py --help
```
