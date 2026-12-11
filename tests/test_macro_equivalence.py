# -*- coding: utf-8 -*-
"""宏级等价性（宽覆盖）：参考实现 vs 当前实现，全部实测图 × 多个射速。

检测层面的坐标若有亚像素漂移（例如把距离计算展开成代数恒等式会丢精度），
只要宏 JSON 逐字节不变，物理上就没有区别。这个测试就是用来裁决「漂移是否可接受」的：
**任何一条宏不一致，就说明漂移已经过界。**

需要先运行 ``python tools/make_ref.py``；图片来自原作者目录，换环境改 SRC。
"""

import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_ROOT = r"C:\Users\Administrator\Desktop\gt_ref"
SRC = r"C:\Users\Administrator\Desktop\guntracer"
sys.path.insert(0, HERE)
sys.path.append(REF_ROOT)

RPMS = (500, 600, 700, 800, 900, 1000)
# 显式指定基准缩放：比的是「算法等价」，不是两边各自的默认值（默认值会随版本变）
BASE_SX, BASE_SY = 1.7, 0.7


def main() -> int:
    try:
        from guntracer_ref.core import pipeline as rp
    except ImportError:
        print("缺少参考实现，先运行: python tools/make_ref.py")
        return 2
    from guntracer.core import pipeline as np_

    if not os.path.isdir(SRC):
        print(f"找不到实测图目录 {SRC}")
        return 2

    images = [n for n in sorted(os.listdir(SRC)) if n.lower().endswith(".png")]
    tmp = tempfile.mkdtemp(prefix="maceq_")
    fails = []
    checked = 0
    try:
        for name in images:
            path = os.path.join(SRC, name)
            for rpm in RPMS:
                name_tag = f"{os.path.splitext(name)[0].replace(' ', '_')}_{rpm}"
                try:
                    ro = rp.Options(rpm=float(rpm), name=name_tag,
                                    scale_x=BASE_SX, scale_y=BASE_SY)
                    ref = rp.generate([path], ro)
                    rp.write_outputs(ref, tmp)
                    ref_macro = ref.macro
                except Exception as exc:  # noqa: BLE001
                    ref, ref_err = None, str(exc)

                try:
                    no = np_.Options(rpm=float(rpm), name=name_tag,
                                    scale_x=BASE_SX, scale_y=BASE_SY)
                    new = np_.generate([path], no)
                    new_macro = new.macro
                except Exception as exc:  # noqa: BLE001
                    new, new_err = None, str(exc)

                checked += 1
                if (ref is None) != (new is None):
                    fails.append(f"{name}@{rpm}: 一边成功一边失败 {ref_err} / {new_err}")
                    continue
                if ref is None:
                    continue

                a = json.dumps(ref_macro, sort_keys=True, ensure_ascii=False)
                b = json.dumps(new_macro, sort_keys=True, ensure_ascii=False)
                if a != b:
                    where = "长度不同" if len(ref_macro["actions"]) != len(new_macro["actions"]) else ""
                    if not where:
                        for i, (x, y) in enumerate(zip(ref_macro["actions"], new_macro["actions"])):
                            if x != y:
                                where = f"actions[{i}] 不同"
                                break
                    fails.append(f"{name}@{rpm}: 宏不一致（{where}）")
            print(f"  {name:<18} {len(RPMS)} 个射速比对完成")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n比对 {checked} 个宏 · 不一致 {len(fails)}")
    for f in fails[:15]:
        print("  FAIL", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
