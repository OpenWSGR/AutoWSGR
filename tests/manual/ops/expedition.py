"""收取远征手动测试。"""

import sys
from pathlib import Path


if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from autowsgr.ops.expedition import collect_expedition

from tests.manual.ops._framework import operation_parser, run_operation


def main() -> None:
    args = operation_parser('收取远征').parse_args()
    run_operation('expedition', '收取远征', collect_expedition, args.serial)


if __name__ == '__main__':
    main()
