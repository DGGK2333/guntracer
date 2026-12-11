# -*- coding: utf-8 -*-
"""A/B 基准：HEAD 版（基准）vs 当前版，同进程交错取样。

交错是为了让两者吃到同一段机器负载，而不是各测一次再比（那样噪声能把结论翻过来）。
参考实现放在 ``C:\\Users\\Administrator\\Desktop\\gt_ref\\guntracer_ref``（HEAD 的副本，
包名改成 guntracer_ref 以避免与当前包冲突），用 ``tools/make_ref.py`` 生成。
"""

import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_ROOT = r"C:\Users\Administrator\Desktop\gt_ref"
sys.path.insert(0, HERE)
if os.path.isdir(os.path.join(REF_ROOT, "guntracer_ref")):
    sys.path.append(REF_ROOT)

EXAMPLES = [os.path.join(HERE, "examples", n) for n in ("ar57.png", "akm.png", "G3.png")]


def ab(label, old_fn, new_fn, rounds=9, unit="ms"):
    old_t, new_t = [], []
    for _ in range(rounds):
        t0 = time.perf_counter()
        old_fn()
        old_t.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter()
        new_fn()
        new_t.append((time.perf_counter() - t0) * 1000)
    o, n = min(old_t), min(new_t)
    print(f"  {label:<24} 基准 {o:8.2f}{unit}   当前 {n:8.2f}{unit}   {o / n:6.2f}x")
    return o, n


def main() -> int:
    try:
        from guntracer_ref.core import detect as rd
        from guntracer_ref.core import macro as rm
        from guntracer_ref.core import pipeline as rp
    except ImportError:
        print("缺少参考实现，先运行: python tools/make_ref.py")
        return 2
    from guntracer.core import detect as nd
    from guntracer.core import macro as nm
    from guntracer.core import pipeline as np_

    assert rd is not nd and rp is not np_, "参考包与当前包串了"

    imgs = [rd.imread_unicode(p) for p in EXAMPLES]
    print("\n[1] 弹孔检测（单张）")
    tot_o = tot_n = 0.0
    for path, img in zip(EXAMPLES, imgs):
        o, n = ab(os.path.basename(path),
                  lambda i=img: rd.detect(i, mode="green"),
                  lambda i=img: nd.detect(i, mode="green"))
        tot_o += o
        tot_n += n
    print(f"  小计 {tot_o:.1f}ms -> {tot_n:.1f}ms = {tot_o / tot_n:.2f}x")

    print("\n[2] 段数拆分 DP（60 次 split_count，模拟一条 29 段弹道）")
    table_o = rm.attainable(1.7, 200)
    table_n = nm.attainable(1.7, 200)
    counts = [((i * 37) % 21) - 10 for i in range(60)]
    ab("60 次",
       lambda: [rm.split_count(c, 3, table_o) for c in counts],
       lambda: [nm.split_count(c, 3, table_n) for c in counts])

    print("\n[3] 端到端生成（解码+检测+数学+校验+标注）")
    tot_o = tot_n = 0.0
    for path in EXAMPLES:
        o, n = ab(os.path.basename(path),
                  lambda p=path: rp.generate([p], rp.Options(rpm=900, name="ab")),
                  lambda p=path: np_.generate([p], np_.Options(rpm=900, name="ab")))
        tot_o += o
        tot_n += n
    print(f"  小计 {tot_o:.1f}ms -> {tot_n:.1f}ms = {tot_o / tot_n:.2f}x")

    print("\n[4] 批量 27 张（含落盘 4 个产物/张）")
    paths = [EXAMPLES[i % len(EXAMPLES)] for i in range(27)]
    tmp = tempfile.mkdtemp(prefix="ab_")
    try:
        def old_batch():
            for p in paths:
                g = rp.generate([p], rp.Options(rpm=900, name="ab"))
                rp.write_outputs(g, tmp)

        def new_batch():
            jobs = [([p], np_.Options(rpm=900, name=f"ab{i}")) for i, p in enumerate(paths)]
            np_.generate_batch(jobs, tmp)

        o, n = ab("27 张", old_batch, new_batch, rounds=5)
        print(f"  单张 {o / 27:.2f}ms -> {n / 27:.2f}ms")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
