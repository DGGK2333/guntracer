# -*- coding: utf-8 -*-
"""打包与直接运行的入口（PyInstaller 用这个，避免包内相对导入失效）。"""

import sys

from guntracer.ui.app import run

if __name__ == "__main__":
    sys.exit(run())
