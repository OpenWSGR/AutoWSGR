"""在已登录的母港或决战总览，按个人配置执行决战。

从仓库根目录运行 uv run --no-sync python examples/decisive.py --config local.yaml。
章节、轮数、阵容和重置授权取自配置。仅续打时将 allow_reset 设为 false。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from autowsgr.ops import DecisiveController, DecisiveResult
from autowsgr.scheduler import launch


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True, help='已预览的个人配置')
    args = parser.parse_args()
    if not args.config.is_file():
        parser.error('未找到指定的个人配置')

    ctx = launch(args.config, ensure_game=False)
    try:
        config = ctx.config.decisive_battle
        if config is None:
            parser.error('未配置 decisive_battle')
        # 示例只执行决战，不在节点间或等待维修时穿插日常任务。
        settings = ctx.config.model_copy(update={'daily_automation': None})
        controller = DecisiveController(ctx, config, user_config=settings)
        results = controller.run_for_times(config.decisive_rounds)
        print(f'决战结果 {[r.value for r in results]}')
        return int(results != [DecisiveResult.CHAPTER_CLEAR] * config.decisive_rounds)
    finally:
        ctx.ctrl.disconnect()


if __name__ == '__main__':
    raise SystemExit(main())
