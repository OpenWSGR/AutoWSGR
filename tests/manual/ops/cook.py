"""食堂做菜手动测试。"""

import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from autowsgr.ops.cook import cook

from tests.manual.ops._framework import operation_parser, run_operation


def main() -> None:
    parser = operation_parser('食堂做菜')
    parser.add_argument('recipe', type=int, nargs='?', choices=(1, 2, 3), help='菜谱编号')
    args = parser.parse_args()
    # 保留只传菜谱编号的旧用法。
    if args.recipe is None and args.serial and args.serial.isdecimal():
        args.recipe, args.serial = int(args.serial), None
        if args.recipe not in (1, 2, 3):
            parser.error('菜谱编号须为 1、2 或 3')
    recipe = args.recipe or 1
    run_operation(
        'cook',
        f'食堂做菜，菜谱 {recipe}',
        lambda ctx: cook(ctx, position=recipe, force_cook=False),
        args.serial,
    )


if __name__ == '__main__':
    main()
