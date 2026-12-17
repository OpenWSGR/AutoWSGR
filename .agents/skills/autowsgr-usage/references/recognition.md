# 文字与舰船识别

## 通用 OCR

任务、章节和舰名共用内置 FastOCR（PP-OCRv6-small，CPU）。首次初始化会校验随包提供的模型与字典，无需另行下载。启动失败按[环境验收](../../autowsgr-setup/references/environment.md#离线验收)检查版本与模型覆盖路径。旧引擎只能在相应旧版本和锁文件中使用。

加载时会忽略 `ocr.engine`、`ocr.mirror` 和 `ocr.enhanced_ship_ocr` 等旧选项，保留原文件。清理旧依赖见[更新源码](../../autowsgr-setup/references/update.md#更新源码)。不要为提速给 FastOCR 开 GPU，`ocr.gpu` 和优先级更高的环境变量 `AUTOWSGR_OCR_GPU_MODE`（`cpu` 或 `cuda`）只控制 WSG-NCC 舰卡识别。

## 舰名纠错和别名

先核对实际使用的配置、横屏比例、文字遮挡、滚动与游戏内改名。优先用已有图片复现。识别错字用 `ship_name_corrections`，主动改名用 `ship_name_aliases`。将需要的条目合入同一个 `ocr` 段。左侧填具体错字或自定义名，右侧填标准舰名。

```yaml
ocr:
  ship_name_corrections:
    鳟盹: 鳞鲀
  ship_name_aliases:
    U-47·狼群: U-47
```

在本地独立进程运行下例，核对实际加载数和警告。[识别规则](../../../../autowsgr/vision/ocr_rules.py)会跳过无效目标及与标准舰名冲突的别名。纠错按子串匹配，避免过短的左值。`ocr.ship_name_match_confidence` 默认 0.65，越高越严格。先验证正反例，再考虑调整阈值。

```python
from autowsgr.infra import UserConfig
from autowsgr.vision.ocr_rules import set_user_ship_name_aliases, set_user_ship_name_corrections

ocr = UserConfig.from_yaml('local.yaml').ocr
print(set_user_ship_name_corrections(ocr.ship_name_corrections))
print(set_user_ship_name_aliases(ocr.ship_name_aliases))
```

## 舰船识别

自动强化的 WSG-NCC 用舰卡图像确定身份。换装卡按图库目录所属舰 ID 查询，例如 `65_2` 属于白雪（65），普通卡 `652` 属于俄亥俄（652）。换装编码与目录矛盾时会停止加载。查不到所属舰时该条目不提供身份。

不同舰船并列最高分时身份保持未知，同舰的不同图片并列仍可识别。仅在没有有效候选时用遮罩模式重试。身份不明时保留证据，不按候选顺序选船，不用更改文字纠错来处理舰卡图库问题。

需要定位具体误读、回放样本或核对公共数据时，按[视觉诊断](../../autowsgr-vision/SKILL.md)选择离线工具。
