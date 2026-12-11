# -*- coding: utf-8 -*-
"""基准测试：量出热点，优化后再量。

用法：
    python tools/bench.py            # 全量
    python tools/bench.py detect     # 只量检测
"""

import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = [os.path.join(HERE, "examples", n) for n in ("ar57.png", "akm.png", "G3.png")]


def timed(fn, repeat=7):
    times = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000.0)
    return min(times), statistics.median(times)


def bench_detect():
    from guntracer.core import detect as D

    images = [D.imread_unicode(p) for p in EXAMPLES]
    print("\n[检测] 单张，单位 ms")
    for path, img in zip(EXAMPLES, images):
        best, med = timed(lambda i=img: D.detect(i, mode="green"))
        print(f"  {os.path.basename(path):<12} best {best:6.2f}  med {med:6.2f}")

    # 拆开看子步骤
    img = images[0]
    import cv2

    t_hsv, _ = timed(lambda: cv2.cvtColor(img, cv2.COLOR_BGR2HSV), 20)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array((32, 35, 30), np.uint8), np.array((92, 255, 255), np.uint8))
    t_dist, _ = timed(lambda: cv2.distanceTransform(mask, cv2.DIST_L2, 5), 20)
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    k = np.ones((9, 9), np.uint8)

    def dilate():
        return (dist == cv2.dilate(dist, k)) & (dist >= 2.5)

    t_peak, _ = timed(dilate, 20)
    t_nonzero, _ = timed(lambda: np.nonzero(mask), 20)
    ys, xs = np.nonzero(mask)
    t_full, _ = timed(lambda: D.detect_green(img), 20)
    print(f"  子步骤: hsv {t_hsv:.2f} · dist {t_dist:.2f} · 局部极大 {t_peak:.2f} "
          f"· nonzero {t_nonzero:.2f} · 全检测 {t_full:.2f} · 掩膜像素 {len(xs)}")


def bench_generate():
    from guntracer.core import pipeline

    print("\n[生成] 端到端（检测+数学+校验+标注图），单位 ms")
    for path in EXAMPLES:
        opts = pipeline.Options(rpm=900, name="bench")
        best, med = timed(lambda p=path: pipeline.generate([p], opts), 5)
        print(f"  {os.path.basename(path):<12} best {best:6.2f}  med {med:6.2f}")


def bench_write():
    import tempfile
    import shutil

    from guntracer.core import pipeline

    print("\n[落盘] JSON+CSV+报告+PNG，单位 ms")
    opts = pipeline.Options(rpm=900, name="bench")
    gen = pipeline.generate([EXAMPLES[0]], opts)
    tmp = tempfile.mkdtemp()
    try:
        best, med = timed(lambda: pipeline.write_outputs(gen, tmp), 5)
        print(f"  best {best:6.2f}  med {med:6.2f}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_batch():
    from guntracer.core import pipeline

    print("\n[批量] 27 张（示例图轮转），单位 ms")
    paths = [EXAMPLES[i % len(EXAMPLES)] for i in range(27)]

    def run():
        for path in paths:
            gen = pipeline.generate([path], pipeline.Options(rpm=900, name="bench"))
        return gen

    best, med = timed(run, 3)
    print(f"  best {best:8.2f}  med {med:8.2f}   单张 {best / len(paths):6.2f}")


def bench_redraw():
    """画布重绘：拖动一个点时每帧的开销（优化前 vs 缓存底图后）。"""
    import tkinter as tk

    from PIL import Image, ImageTk

    from guntracer.core import detect as D

    img = D.imread_unicode(EXAMPLES[0])
    pil = Image.fromarray(img[:, :, ::-1])
    root = tk.Tk()
    root.withdraw()
    canvas = tk.Canvas(root, width=800, height=600)
    canvas.pack()
    state = {"photo": None}

    def uncached():
        # 优化前：每帧重建缩放位图 + PhotoImage
        size = (int(pil.width * 2.0), int(pil.height * 2.0))
        scaled = pil.resize(size, Image.BILINEAR)
        state["photo"] = ImageTk.PhotoImage(scaled)
        canvas.delete("all")
        canvas.create_image(0, 0, image=state["photo"], anchor="nw")
        for i in range(30):
            canvas.create_oval(10 + i, 10 + i, 20 + i, 20 + i, fill="#e35d6a")

    # 先建立缓存（只做一次）
    size = (int(pil.width * 2.0), int(pil.height * 2.0))
    state["photo"] = ImageTk.PhotoImage(pil.resize(size, Image.BILINEAR))

    def cached():
        # 优化后：底图 PhotoImage 复用，只重画覆盖层
        canvas.delete("all")
        canvas.create_image(0, 0, image=state["photo"], anchor="nw")
        for i in range(30):
            canvas.create_oval(10 + i, 10 + i, 20 + i, 20 + i, fill="#e35d6a")

    # 预热
    for _ in range(3):
        uncached()
        cached()
    a, _ = timed(uncached, 20)
    b, _ = timed(cached, 20)
    print(f"\n[画布] 每帧重绘  未缓存 {a:6.2f}ms  缓存底图 {b:6.2f}ms   {a / b:6.1f}x")
    root.destroy()


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "detect"):
        bench_detect()
    if which in ("all", "generate"):
        bench_generate()
    if which in ("all", "write"):
        bench_write()
    if which in ("all", "batch"):
        bench_batch()
    if which in ("all", "redraw"):
        bench_redraw()
    return 0


if __name__ == "__main__":
    sys.exit(main())
