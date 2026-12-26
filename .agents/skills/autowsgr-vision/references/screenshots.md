# 截图、像素和 OCR

## 离线读图

先用 [debug_screenshot](../scripts/debug_screenshot.py) 处理用户给的原始截图。以下用仓库样图演示。替换输入和输出目录，`-o` 下的固定文件名会被覆盖。省略 `-i` 会连接设备，离线时始终显式传图。

```sh
uv run --no-sync python .agents/skills/autowsgr-vision/scripts/debug_screenshot.py -i tests/fixtures/intensify-navigation/cetus-intensify-home-empty.png -o logs/check-01 --check-page intensify --pixel 0.5,0.5 --roi 0.143,0.013,0.223,0.079
```

- 样图应匹配强化页面，左上角裁图可读到“强化”。`--pixel` 可重复给出相对横纵坐标，输出绝对位置和 RGB。`--roi` 依次是左、上、右、下边界，均在 0 到 1 之间，左小于右，上小于下。
- 检查 `screenshot.png`、`annotated.png`、`roi_crop.png`、`roi_crop_4x.png`，对比原图与放大后的文字、置信度。限制字符时追加 `--allowlist "0123456789Ex-"`，保留无限制组对照。通用 OCR 不会自动执行游戏业务层的舰名纠错。
- `--check-page` 接受[已注册页面](../../../../autowsgr/ui/__init__.py)的枚举名或中文显示名，例如 `event_map`、`decisive_battle`、`强化页面`。指定目标只检验该候选。去掉页面、像素和 ROI 参数可看全局识别的首选页面。浮层、候选范围或未注册的专用页面会影响结果。未命中时检查识别器异常日志。
- 仅当用户要求现场截图，按[实例核对](../../emulator-debug/SKILL.md#2-核对-adb-连接)确认实际配置后，用 `-c local.yaml` 替换 `-i 图片`。会启动 scrcpy 并保存整屏，取图后断开，不负责登录、导航或点击。只需看当前页面时可用[不保存截图的入口](../../autowsgr-usage/SKILL.md#连接与执行)。

若只需排查标签页误判（地图/建造/任务/强化/好友互相认错），可用 [detect_page.py](../../../../tools/detect_page.py)：传 `-i 图片路径` 离线读图（支持中文文件名，纯只读不写文件），不传 `-i` 则按 `-c 配置` 连接模拟器截一帧。输出标签栏探测、5 个候选在统一条带上的排序覆盖度与最终页面判定；用识别出的页面名与截图顶部标签核对结果。

## 校准签名和模板

使用多帧同尺寸 RGB 原图，先排除缩放、遮挡、发光动画和渲染差异。固定控件用稳定纯色点，移动图标用模板定位。下面用样图中心点验证坐标和通道，并演示决战入口模板的反例。单点仅用于调试。

```python
from autowsgr.image_resources import Templates
from autowsgr.vision import ImageChecker, MatchStrategy, PixelChecker, PixelRule, PixelSignature
from tests.images import FIXTURES, read_rgb

screen = read_rgb(FIXTURES / 'intensify-navigation/cetus-intensify-home-empty.png')
signature = PixelSignature(
    name='sample',
    rules=[PixelRule.of(0.5, 0.5, (36, 72, 106), tolerance=10)],
    strategy=MatchStrategy.ALL,
)
result = PixelChecker.check_signature(screen, signature, with_details=True)
print(result.matched, result.details)
print(ImageChecker.find_any(screen, Templates.Decisive.entry_status_templates(), confidence=0.8))
```

`MatchStrategy.ALL` 需要全部点命中，`ANY` 允许任一点命中。多个背景变体可用 `CompositePixelSignature.any_of('variants', a, b)`。记录各点颜色距离、模板坐标、分数和误报情况后再改容差。新增签名仍须通过实际页面识别器验证。

用户明确要交互标注且有桌面与 Tk 时才用 [pixel_marker](../../../../tools/pixel_marker.py)。`uv run --no-sync python -m tools.pixel_marker --image screenshot.png` 载入本地图，左键加点、右键删点、Ctrl+S 导出 YAML、Ctrl+C 复制代码。F5 会尝试连接设备刷新，只在获准时使用并传 `--serial` 指定目标。

## 离线测速

```sh
uv run --extra dev --frozen python .agents/skills/autowsgr-vision/scripts/benchmark_ocr.py --rounds 3
```

[OCR 基准](../scripts/benchmark_ocr.py)用 3 张固定图的 18 个标注区域。每种模式单独预热，对比 `recognize_line` 与 `recognize` 的命中数、误读、P50 和 P95。报告版本、硬件、模式和轮数，多轮复用相同样本，不据此推断整页准确率。
