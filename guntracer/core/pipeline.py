# -*- coding: utf-8 -*-
"""流水线：着弹图 → 逐发偏移 → 分段 → 宏 JSON + 标注图 + CSV + 报告 + 自校验。"""

import csv
import json
import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

from . import detect as detect_mod
from . import macro as macro_mod
from .gain import Gain
from .detect import Detection, Dot


@dataclass
class BuildPlan:
    """一条弹道的「配方」：逐发像素位移 + 时间轴参数。

    有了它就能在**任意缩放**下重算出与第一页一模一样的宏——因为计数是从像素乘缩放
    再累计取整得来的，而不是拿旧计数去乘缩放比（后者会叠加截断误差，
    小缩放时甚至把段值全部抹成同一个数）。
    """

    deltas: List[Tuple[float, float]]
    rpm: float
    segments: int
    min_wait: float = macro_mod.DEFAULT_MIN_WAIT
    cap: int = macro_mod.DEFAULT_MAX_SEGMENTS
    trigger_vk: int = 1

    def as_dict(self) -> dict:
        return {"deltas": [[round(dx, 6), round(dy, 6)] for dx, dy in self.deltas],
                "rpm": self.rpm, "segments": self.segments,
                "min_wait": self.min_wait, "cap": self.cap,
                "trigger_vk": self.trigger_vk}

    @classmethod
    def from_dict(cls, data: dict) -> "BuildPlan":
        deltas = [(float(a), float(b)) for a, b in data.get("deltas", [])]
        if len(deltas) < 1:
            raise ValueError("配方里没有像素位移")
        return cls(deltas=deltas, rpm=float(data["rpm"]),
                   segments=int(data["segments"]),
                   min_wait=float(data.get("min_wait", macro_mod.DEFAULT_MIN_WAIT)),
                   cap=int(data.get("cap", macro_mod.DEFAULT_MAX_SEGMENTS)),
                   trigger_vk=int(data.get("trigger_vk", 1)))


def build_from_plan(plan: BuildPlan, scale_x: float, scale_y: float, name: str) -> macro_mod.MacroBuild:
    """按配方与给定缩放重算宏（第一页生成与引擎实时调参共用这一条路径）。

    计数用 ``fit_counts`` 换算：能精确可达时与 ``cum_round`` 逐位一致；
    缩放 >1 导致可达计数稀疏、某发凑不出时取最近可达值并把误差累计扩散到下一发，
    绝不因「拆 N 段无解」让生成或实时调参失败。
    """
    if scale_x <= 0 or scale_y <= 0:
        raise ValueError("缩放必须大于 0")
    px = [dx for dx, _ in plan.deltas]
    py = [dy for _, dy in plan.deltas]
    cx = macro_mod.fit_counts(px, scale_x, plan.segments)
    cy = macro_mod.fit_counts(py, scale_y, plan.segments)
    build = macro_mod.build_macro(cx, cy, name, plan.rpm, scale_x, scale_y,
                                 plan.segments, plan.min_wait, plan.cap)
    macro_mod.verify_macro(build, len(plan.deltas) + 1)
    build.macro["key"] = int(plan.trigger_vk)
    build.macro["key1"] = int(plan.trigger_vk)

    raw_x = macro_mod.cum_round([v * scale_x for v in px])
    raw_y = macro_mod.cum_round([v * scale_y for v in py])
    fit_x = sum(1 for a, b in zip(cx, raw_x) if a != b)
    fit_y = sum(1 for a, b in zip(cy, raw_y) if a != b)
    if fit_x or fit_y:
        build.notes.append(
            f"缩放 X={scale_x:g} / Y={scale_y:g} 下可达计数稀疏："
            f"{fit_x} 处 X 计数、{fit_y} 处 Y 计数无精确分段，"
            f"已取最近可达值并逐发累计扩散（总量不漂移）")
    return build


@dataclass
class Options:
    rpm: float = 700.0
    name: str = ""
    scale_x: float = 1.0
    scale_y: float = 1.0
    segments: Optional[int] = None       # None = 按射速自动
    min_wait: float = macro_mod.DEFAULT_MIN_WAIT
    cap: int = macro_mod.DEFAULT_MAX_SEGMENTS
    detection_mode: str = "green"
    expected: int = 0                    # 0 = 自动
    prune: bool = True
    trigger_vk: int = 1
    gain: Gain = field(default_factory=Gain)


@dataclass
class Generation:
    name: str
    rpm: float
    options: Options
    detection: Detection
    dots: List[Dot]
    build: macro_mod.MacroBuild
    images: List[str]
    warnings: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    preview: Optional[np.ndarray] = None          # BGR 标注图
    paths: dict = field(default_factory=dict)
    plan: Optional[BuildPlan] = None              # 逐发像素位移，供任意缩放重算

    @property
    def macro(self) -> dict:
        return self.build.macro


def _validate(opts: Options) -> None:
    if opts.rpm <= 0:
        raise ValueError("射速必须大于 0")
    if opts.scale_x <= 0 or opts.scale_y <= 0:
        raise ValueError("移动缩放必须大于 0（X/Y 是“鼠标计数/像素”）")
    opts.gain.validate(opts.scale_x, opts.scale_y)
    if opts.min_wait <= 0:
        raise ValueError("最小等待必须大于 0")
    if opts.cap < 2:
        raise ValueError("段数上限至少为 2")


def compute_offsets(dots: Sequence[Dot], scale_x: float, scale_y: float) -> Tuple[List[int], List[int], List[Tuple[float, float]]]:
    """相邻两发的像素差（下→上）× 灵敏度，跨发累计取整。"""
    px = [(dots[i].x - dots[i + 1].x, dots[i].y - dots[i + 1].y) for i in range(len(dots) - 1)]
    cx = macro_mod.cum_round([p[0] * scale_x for p in px])
    cy = macro_mod.cum_round([p[1] * scale_y for p in px])
    return cx, cy, px


def render_annotation(image: np.ndarray, dots: Sequence[Dot],
                      show_dropped: bool = True, dropped: Sequence[Dot] = ()) -> np.ndarray:
    """红色圆点 + 序号 + 弹道连线（从下往上 1..n）。"""
    anno = image.copy()
    pts = [(int(round(d.x)), int(round(d.y))) for d in dots]
    for i in range(len(pts) - 1):
        cv2.line(anno, pts[i], pts[i + 1], (0, 200, 255), 1, cv2.LINE_AA)
    for i, (x, y) in enumerate(pts):
        cv2.circle(anno, (x, y), 4, (0, 0, 255), -1, cv2.LINE_AA)
        cv2.circle(anno, (x, y), 5, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(anno, str(i + 1), (x + 8, y - 3), cv2.FONT_HERSHEY_SIMPLEX,
                    0.38, (255, 255, 255), 1, cv2.LINE_AA)
    if show_dropped:
        for d in dropped:
            cv2.drawMarker(anno, (int(round(d.x)), int(round(d.y))),
                           (255, 0, 255), cv2.MARKER_TILTED_CROSS, 8, 1, cv2.LINE_AA)
    return anno


def generate(images: Sequence[str], opts: Options,
             override_dots: Optional[Sequence[Dot]] = None) -> Generation:
    """检测 + 数学 + 宏构建 + 自校验。不写盘。

    ``override_dots``：界面上人工修正过的点。给了就直接用，不再走检测——
    人眼看过的结论优先于任何阈值。
    """
    _validate(opts)
    if not images:
        raise ValueError("没有输入图片")

    images = list(images)
    detections: List[Detection] = []
    first_image: Optional[np.ndarray] = None

    if override_dots is not None:
        # 人工修正过的点优先，直接跳过检测：用户已经看过的图不必再猜一次
        first_image = detect_mod.imread_unicode(images[0])
        if first_image is None:
            raise RuntimeError(f"无法读取图片: {images[0]}")
        height, width = first_image.shape[:2]
        dots = [Dot(x=float(d[0]), y=float(d[1]), r=float(d[2]) if len(d) > 2 else 0.0)
                for d in override_dots]
        base = detect_mod.Detection(dots=dots, mode="manual",
                                    warnings=detect_mod.check_dots(dots, width, height),
                                    width=width, height=height)
        extra_warns = ["使用人工修正后的弹孔位置"]
    else:
        for path in images:
            img = first_image if first_image is not None else detect_mod.imread_unicode(path)
            if img is None:
                raise RuntimeError(f"无法读取图片: {path}")
            if first_image is None:
                first_image = img          # 解码一次就够，后面渲染标注图直接复用
            detections.append(detect_mod.detect(
                img, mode=opts.detection_mode, expected=opts.expected, prune=opts.prune))

        base = detections[0]
        if len(detections) == 1:
            dots = list(base.dots)
            extra_warns = []
        else:
            dots, extra_warns = detect_mod.average_detections(detections)
            base = detect_mod.Detection(dots=dots, mask=base.mask, mode=base.mode,
                                        warnings=base.warnings, dropped=base.dropped,
                                        width=base.width, height=base.height)


    if len(dots) < 2:
        raise RuntimeError(f"只检出 {len(dots)} 个点，无法计算弹道")

    interval = 60000.0 / opts.rpm
    auto_seg = macro_mod.choose_segments(opts.rpm, opts.min_wait, opts.cap)
    seg = auto_seg if opts.segments is None else max(2, min(int(opts.segments), opts.cap))

    # 倍率折进缩放，而不是回放时再乘：这样 DP 会按新缩放重解段值，
    # Σint(值×缩放) == 该发计数 依旧逐发精确；回放时再乘会累积截断误差。
    scale_x, scale_y = opts.gain.effective(opts.scale_x, opts.scale_y)
    name = opts.name.strip() or _default_name(images[0], opts.rpm)

    # 逐发像素位移 = 配方；计数从这里按缩放重算，引擎实时调参也用同一份配方
    px = [(dots[i].x - dots[i + 1].x, dots[i].y - dots[i + 1].y) for i in range(len(dots) - 1)]
    plan = BuildPlan(deltas=px, rpm=opts.rpm, segments=seg, min_wait=opts.min_wait,
                     cap=opts.cap, trigger_vk=opts.trigger_vk)
    build = build_from_plan(plan, scale_x, scale_y, name)

    notes = list(build.notes)
    notes.append(f"射速 {opts.rpm:g} / 周期 {interval:.3f}ms → 段数 {seg}"
                 f"{'（自动）' if opts.segments is None else '（手动指定）'}")
    if not opts.gain.is_identity():
        notes.append(f"倍率 Y×{opts.gain.y_factor:g}"
                     f"{' · 比例锁定 ' + format(opts.gain.resolved_ratio(opts.scale_x, opts.scale_y), '.4g') if opts.gain.lock else ' X×' + format(opts.gain.x_factor, 'g')}"
                     f" → {opts.gain.summary(opts.scale_x, opts.scale_y)}")

    warnings = list(base.warnings) + extra_warns
    if first_image is not None:
        preview = render_annotation(first_image, dots, dropped=base.dropped)
    else:                                    # 只有人工点路径会走到这里
        preview = None

    return Generation(
        name=name, rpm=opts.rpm, options=opts, detection=base, dots=dots,
        build=build, images=list(images), warnings=warnings, notes=notes,
        preview=preview, plan=plan,
    )


def _default_name(image: str, rpm: float) -> str:
    stem = os.path.splitext(os.path.basename(image))[0].replace(" ", "_")
    return f"{stem}_{rpm:g}"


# ---------------------------------------------------------------- 落盘


def write_outputs(gen: Generation, outdir: str) -> dict:
    os.makedirs(outdir, exist_ok=True)
    paths = {
        "json": os.path.join(outdir, gen.name + ".json"),
        "csv": os.path.join(outdir, gen.name + "_intervals.csv"),
        "report": os.path.join(outdir, gen.name + "_report.md"),
        "png": os.path.join(outdir, gen.name + "_annotated.png"),
    }
    with open(paths["json"], "w", encoding="utf-8", newline="\n") as f:
        json.dump(gen.macro, f, ensure_ascii=False, separators=(",", ":"))
    write_csv(paths["csv"], gen.build)
    write_report(paths["report"], gen)
    if gen.preview is not None:
        detect_mod.imwrite_unicode(paths["png"], gen.preview)
    gen.paths = paths
    return paths


def _batch_worker(job) -> dict:
    """进程池任务：生成 + 落盘，只回一个小字典（不回传图像，避免 pickling 大数组）。"""
    images, opts, outdir = job
    try:
        gen = generate(images, opts)
        written = write_outputs(gen, outdir)
        return {
            "ok": True, "name": gen.name, "rpm": gen.build.real_rpm,
            "blocks": len(gen.build.rows), "segments": gen.build.segments,
            "json": written["json"], "warnings": list(gen.warnings),
            "image": os.path.basename(images[0]),
        }
    except Exception as exc:  # noqa: BLE001  单条失败不能带走整批
        return {"ok": False, "name": os.path.basename(images[0]), "error": str(exc)}


def generate_batch(jobs: Sequence[Sequence], outdir: str,
                   workers: Optional[int] = None) -> List[dict]:
    """并发批量生成。``jobs`` 是 ``(images, Options)`` 序列。

    **用线程而不是进程**：单张只要 ~4ms，进程池的 spawn + pickling 开销能把并行收益全吃掉
    （实测 27 张：串行 217ms，8 进程反而 237ms）。而检测的重活全在 OpenCV/NumPy 里，
    这些调用会释放 GIL，所以线程池能真并行（实测 4 线程 89ms）。
    实测超过 4 线程不再有收益，多的线程只剩 GIL 争用。
    """
    os.makedirs(outdir, exist_ok=True)
    payload = [(list(images), opts, outdir) for images, opts in jobs]
    if not payload:
        return []
    if workers is None:
        workers = min(8, max(1, (os.cpu_count() or 4) // 2), len(payload))
    # 任务太少时线程启动开销比收益大，直接串行
    if workers <= 1 or len(payload) <= 4:
        return [_batch_worker(item) for item in payload]

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_batch_worker, payload))


def write_csv(path: str, build: macro_mod.MacroBuild) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        wr = csv.writer(f)
        wr.writerow(["段号", "Cx(计数)", "Cy(计数)", "x段计数", "y段计数", "x段数值", "y段数值"])
        for r in build.rows:
            wr.writerow([r.idx, r.cx, r.cy,
                         " ".join(map(str, r.x_counts)), " ".join(map(str, r.y_counts)),
                         " ".join(map(str, r.x_vals)), " ".join(map(str, r.y_vals))])


def write_report(path: str, gen: Generation) -> None:
    build = gen.build
    dots = gen.dots
    lines = [
        f"# {gen.name} 压枪宏 生成报告",
        "",
        f"- 输入：`{', '.join(os.path.basename(p) for p in gen.images)}`，"
        f"检出弹孔 **{len(dots)} 个**（从下往上 = 第1发…第{len(dots)}发）",
        f"- 补偿段数：**{len(dots) - 1} 段**（相邻两发一段）",
        f"- 目标射速：**{gen.rpm:g} 发/分** → 每发 {build.interval:.4f} ms",
        f"- 时间轴：每段 {build.segments + 1} 个等待 `{build.waits}` 合计 {build.wait_total}ms，"
        f"speed={build.speed:.6f} → {build.real_interval_ms:.4f}ms → "
        f"**{build.real_rpm:.3f} 发/分**",
        f"- 每发 {build.segments} 段位移（射速分段表 + 最小等待钳制后的结果）",
        f"- 移动缩放：X={build.scale_x:g}、Y={build.scale_y:g}（= 计数/像素，宏内数值≈像素）",
        f"- 位移倍率：{gen.options.gain.summary(gen.options.scale_x, gen.options.scale_y)}"
        f"（基准 X={gen.options.scale_x:g} Y={gen.options.scale_y:g}）",
        f"- 总真实鼠标位移：x={build.total_x}、y={build.total_y} 计数",
        f"- 触发键：VK {gen.macro.get('key', 0)}",
        "",
        "## 逐段补偿（像素→计数→分段）",
        "",
        "| 段 | Cx | Cy | x段计数 | y段计数 | x段数值 | y段数值 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in build.rows:
        lines.append(f"| {r.idx} | {r.cx} | {r.cy} | {' '.join(map(str, r.x_counts))} | "
                     f"{' '.join(map(str, r.y_counts))} | {' '.join(map(str, r.x_vals))} | "
                     f"{' '.join(map(str, r.y_vals))} |")
    lines += ["", "- 每发各小段的 `(int)(数值×缩放)` 之和 == 该发目标计数（逐发校验通过）。"]
    if gen.warnings:
        lines += ["", "## 检测警告", ""] + [f"- {w}" for w in gen.warnings]
    if build.notes:
        lines += ["", "## 参数提示", ""] + [f"- {n}" for n in build.notes]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
