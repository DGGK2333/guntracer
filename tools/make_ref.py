# -*- coding: utf-8 -*-
"""生成参考实现（HEAD 版）用于 A/B 基准。

把 git HEAD 里的 guntracer 包导出、改名成 guntracer_ref，放到 REF_ROOT 下。
A/B 基准需要在同一进程里同时持有「优化前」和「优化后」两套实现，
直接按路径加载会破坏包内的相对导入，所以复制一份改名最省事。
"""

import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_ROOT = r"C:\Users\Administrator\Desktop\gt_ref"
REV = sys.argv[1] if len(sys.argv) > 1 else "0e333c9"  # 优化前的基准提交


def main() -> int:
    os.makedirs(REF_ROOT, exist_ok=True)
    zip_path = os.path.join(REF_ROOT, "ref.zip")
    try:
        subprocess.run(["git", "archive", REV, "--format=zip", "-o", zip_path],
                       cwd=HERE, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"git archive 失败: {exc}")
        return 1

    target = os.path.join(REF_ROOT, "guntracer_ref")
    shutil.rmtree(target, ignore_errors=True)
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            if name.startswith("guntracer/"):
                z.extract(name, REF_ROOT)
    shutil.move(os.path.join(REF_ROOT, "guntracer"), target)
    os.remove(zip_path)
    count = sum(1 for _, _, files in os.walk(target) for f in files if f.endswith(".py"))
    print(f"参考实现已生成: {target}（{count} 个 .py，来自 {REV}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
