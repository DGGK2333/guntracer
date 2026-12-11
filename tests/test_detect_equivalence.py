# -*- coding: utf-8 -*-
"""检测等价性：优化后的检测必须与参考实现给出**完全相同的弹孔坐标**。

比对到 1e-9。坐标差一点，`cum_round` 就可能翻到另一个整数，宏就变了——
所以这里不容忍任何数值漂移，不是「差不多」。

需要先运行 ``python tools/make_ref.py`` 生成参考实现。
"""

import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_ROOT = r"C:\Users\Administrator\Desktop\gt_ref"
SRC_IMAGES = r"C:\Users\Administrator\Desktop\guntracer"
sys.path.insert(0, HERE)
sys.path.append(REF_ROOT)

TOL = 1e-9


def main() -> int:
    try:
        from guntracer_ref.core import detect as rd
    except ImportError:
        print("缺少参考实现，先运行: python tools/make_ref.py")
        return 2
    from guntracer.core import detect as nd

    images = []
    for directory in (os.path.join(HERE, "examples"), SRC_IMAGES):
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            if name.lower().endswith((".png", ".jpg", ".bmp")):
                path = os.path.join(directory, name)
                if path not in images:
                    images.append(path)
    if not images:
        print("找不到着弹图")
        return 2

    fails = []
    checked = 0
    for path in images:
        img = nd.imread_unicode(path)
        if img is None:
            continue
        name = os.path.basename(path)
        for mode in ("green", "blackhat", "auto"):
            try:
                ref = rd.detect(img, mode=mode)
                ref_err = None
            except Exception as exc:  # noqa: BLE001
                ref, ref_err = None, f"{type(exc).__name__}: {exc}"
            try:
                new = nd.detect(img, mode=mode)
                new_err = None
            except Exception as exc:  # noqa: BLE001
                new, new_err = None, f"{type(exc).__name__}: {exc}"

            checked += 1
            if (ref is None) != (new is None):
                fails.append(f"{name}[{mode}] 一个成功一个失败: ref={ref_err} new={new_err}")
                continue
            if ref is None:
                continue

            if len(ref.dots) != len(new.dots):
                fails.append(f"{name}[{mode}] 点数 {len(ref.dots)} vs {len(new.dots)}")
                continue
            worst = 0.0
            for i, (a, b) in enumerate(zip(ref.dots, new.dots)):
                d = max(abs(a.x - b.x), abs(a.y - b.y))
                worst = max(worst, d)
                if d > TOL:
                    fails.append(f"{name}[{mode}] 第{i + 1}点差 {d:.3e} "
                                 f"({a.x:.6f},{a.y:.6f}) vs ({b.x:.6f},{b.y:.6f})")
                    break
            if not fails or not fails[-1].startswith(f"{name}[{mode}]"):
                print(f"  ok  {name:<16} [{mode:<8}] {len(ref.dots):>2} 点  最大差 {worst:.1e}")

    print(f"\n比对 {checked} 组 · 不一致 {len(fails)}")
    for f in fails[:12]:
        print("  FAIL", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
