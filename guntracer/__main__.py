# -*- coding: utf-8 -*-
"""``python -m guntracer`` 入口。"""

import sys

from .ui.app import run


def main() -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
