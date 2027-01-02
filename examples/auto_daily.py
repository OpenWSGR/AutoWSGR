"""兼容原日常启动方式。"""

from autowsgr.daily import main


if __name__ == '__main__':
    raise SystemExit(main())
