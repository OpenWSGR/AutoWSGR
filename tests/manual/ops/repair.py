"""浴室修理手动测试。"""

import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from autowsgr.ops.repair import repair_in_bath

from tests.manual.ops._framework import operation_parser, run_operation


def main() -> None:
    args = operation_parser('浴室修理').parse_args()
    run_operation('repair', '浴室修理', repair_in_bath, args.serial)


if __name__ == '__main__':
    main()
