"""收取已完成的建造手动测试。"""

import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from autowsgr.ops.build import collect_built_ships

from tests.manual.ops._framework import operation_parser, run_operation


def main() -> None:
    args = operation_parser('收取已完成的建造').parse_args()
    run_operation(
        'build',
        '收取已完成的建造',
        lambda ctx: collect_built_ships(ctx, build_type='ship', allow_fast_build=False),
        args.serial,
    )


if __name__ == '__main__':
    main()
