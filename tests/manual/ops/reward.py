"""领取任务奖励手动测试。"""

import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from autowsgr.ops.reward import collect_rewards

from tests.manual.ops._framework import operation_parser, run_operation


def main() -> None:
    args = operation_parser('领取任务奖励').parse_args()
    run_operation('reward', '领取任务奖励', collect_rewards, args.serial)


if __name__ == '__main__':
    main()
