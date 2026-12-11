# -*- coding: utf-8 -*-
"""弹孔检测。

两条路径：

``green``（默认）
    绿色标记着弹点。主算法逐行移植自作者的 ``qi_macro.py``，未改任何阈值：
    色相带 → 距离变换 → 局部极大 → **半径一致性闸门** → NMS → 加权 Voronoi/Lloyd 亚像素。
    这套参数在全部 27 张实测图上验证过，因此本工具只做包装，不动内核。

``blackhat``（靶纸黑孔）
    灰度 → 高斯 → 形态学黑帽 → 多分位阈值扫描 → 轮廓圆度/尺寸筛选 → 近邻合并。
    思路参考 Camvanaa/recoil-studio（CC BY-NC 4.0）的靶纸模式，代码为独立实现。

两条路径之后都过同一套清洗：近邻剔除、按目标发数收敛、弹道合理性检查。
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

DEFAULT_HSV_LO = (32, 35, 30)
DEFAULT_HSV_HI = (92, 255, 255)


@dataclass
class Dot:
    """一个弹孔。坐标系为图片像素，x 右增、y 下增。"""

    x: float
    y: float
    r: float = 0.0
    area: int = 0
    score: float = 0.0

    def as_tuple(self) -> Tuple[float, float, float, int]:
        return (self.x, self.y, self.r, self.area)


@dataclass
class Detection:
    dots: List[Dot] = field(default_factory=list)
    mask: Optional[np.ndarray] = None
    mode: str = "green"
    warnings: List[str] = field(default_factory=list)
    dropped: List[Dot] = field(default_factory=list)
    width: int = 0
    height: int = 0

    @property
    def count(self) -> int:
        return len(self.dots)

    @property
    def blocks(self) -> int:
        """补偿段数 = 相邻两发一段 = n-1。"""
        return max(0, len(self.dots) - 1)

    def points(self) -> List[Tuple[float, float]]:
        return [(d.x, d.y) for d in self.dots]


# ---------------------------------------------------------------- 基础工具


def imread_unicode(path: str) -> Optional[np.ndarray]:
    """cv2.imread 不认中文路径，走 fromfile + imdecode。"""
    data = np.fromfile(path, dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path: str, image: np.ndarray, compression: int = 1) -> bool:
    ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ".png"
    params = []
    if ext in (".png",):
        # 默认压缩级别 3 对一张标注图毫无必要，级别 1 快一倍多、肉眼无差
        params = [cv2.IMWRITE_PNG_COMPRESSION, compression]
    ok, buf = cv2.imencode(ext, image, params)
    if not ok:
        return False
    buf.tofile(path)
    return True


def radius_consensus(radii: Sequence[float], tol: float = 0.35) -> Tuple[float, float]:
    """同一张着弹图上所有弹孔大小几乎一致 → 取成员最多的半径簇作为参考带。

    不写死像素半径：sr3m 的孔只有 4.0，别的枪 5~6，绝对阈值必然误伤某一类。
    """
    rs = sorted(radii)
    if not rs:
        return (0.0, 0.0)
    arr = np.asarray(rs, dtype=np.float64)
    # |rᵢ − rⱼ| ≤ 0.35·max(rᵢ, ε) 的簇大小；取第一个最大簇（与原逐个种子、严格大于的比较等价）
    close = np.abs(arr[:, None] - arr[None, :]) <= tol * np.maximum(arr[:, None], 1e-6)
    sizes = close.sum(axis=1)
    best = close[int(np.argmax(sizes))]
    grp = arr[best]
    return (float(grp[0]), float(grp[-1]))


def _sort_bottom_up(dots: List[Dot]) -> List[Dot]:
    """第 1 发在最下面（y 最大），向上递增。"""
    dots.sort(key=lambda d: (-d.y, d.x))
    return dots


# ---------------------------------------------------------------- 绿点模式


def detect_green(
    img: np.ndarray,
    min_peak: float = 2.5,
    nms_k: float = 1.3,
    hsv_lo: Tuple[int, int, int] = DEFAULT_HSV_LO,
    hsv_hi: Tuple[int, int, int] = DEFAULT_HSV_HI,
    dropped_out: Optional[List[Dot]] = None,
) -> Tuple[np.ndarray, List[Dot]]:
    """绿色着弹点 → 亚像素质心列表（从下往上）。

    hsv_hi 的色相上限是 92 而不是 100：着弹点亮绿在 OpenCV 色相 77~88（全库 27 张图实测
    p2~p98 都在这个带），靶场背景暗褐灰是 98~107。放到 100 时背景会漏进掩膜糊成一片，
    距离变换在片里造出半径 14 的假峰，弹道就多点、横跳。
    """
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(hsv_lo, np.uint8), np.array(hsv_hi, np.uint8))
    if int(mask.sum()) == 0:
        raise RuntimeError("绿色掩膜为空：图里没有弹孔，或颜色阈值不符")

    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    if dist.max() <= 0:
        raise RuntimeError("距离变换全 0，掩膜退化了")

    k = np.ones((9, 9), np.uint8)
    localmax = (dist == cv2.dilate(dist, k)) & (dist >= min_peak)
    n, _, _, cents = cv2.connectedComponentsWithStats(localmax.astype(np.uint8), 8)
    cand: List[Tuple[float, float, float]] = []
    for i in range(1, n):
        cx, cy = float(cents[i][0]), float(cents[i][1])
        cand.append((cx, cy, float(dist[int(round(cy)), int(round(cx))])))
    if not cand:
        raise RuntimeError(f"没有峰值（min_peak={min_peak} 太高？）")

    # 尺寸一致性闸门：同一次射击打的孔半径几乎相同，糊块/焰光/贴边残影不是。
    # 少了这步，抹布状的绿糊块会在距离变换里造出 2.4 倍大的峰；这种峰一旦混进弹道，
    # 就是「多出来的点」加「左右横跳」。
    ref_lo, ref_hi = radius_consensus([c[2] for c in cand])
    keep_lo, keep_hi = ref_lo * 0.6, ref_hi * 1.55
    dropped = [c for c in cand if not (keep_lo <= c[2] <= keep_hi)]
    cand = [c for c in cand if keep_lo <= c[2] <= keep_hi]
    if dropped_out is not None:
        dropped_out.extend(Dot(x=c[0], y=c[1], r=c[2]) for c in dropped)
    if not cand:
        raise RuntimeError(
            f"尺寸一致性闸门把 {len(dropped)} 个峰全剔除了，参考半径 {ref_lo:.1f}~{ref_hi:.1f}；"
            f"检查图的配色/裁剪"
        )

    # 非极大值抑制：粘连的孔只留最强的峰
    cand.sort(key=lambda t: -t[2])
    med_r = float(np.median([c[2] for c in cand]))
    min_d = max(4.0, med_r * nms_k)
    peaks: List[Tuple[float, float, float]] = []
    for c in cand:
        if all((c[0] - p[0]) ** 2 + (c[1] - p[1]) ** 2 >= min_d ** 2 for p in peaks):
            peaks.append(c)

    # Voronoi + 加权 Lloyd 迭代做亚像素质心（粘连点也不互相拽偏）。
    # 归属半径必须设上限：糊块/文字形的几百个像素若都算给最近的孔，质心会被拖走 2~4 像素。
    #
    # 实现上的关键：**按中心逐个布尔索引再 sum** 会退化成 O(中心数 × 迭代数) 次小数组调用，
    # 实测 9370 次 sum 占了 60% 的时间（全是调用开销，不是计算）。
    # 这里改成一次 argmin + bincount 分组：语义完全相同（同一批像素、同一组权重、
    # 同样的 >=15 门限），但是 O(迭代数) 次向量化调用。
    ys, xs = np.nonzero(mask)
    P = np.stack([xs, ys], axis=1).astype(np.float64)
    # 只对掩膜内的像素算权重（原式对整幅图乘完再索引，白算 12 万像素）
    w_all = (hsv[ys, xs, 2].astype(np.float64) * (hsv[ys, xs, 1].astype(np.float64) / 255.0))
    n_pix = len(P)
    centers = np.array([[p[0], p[1]] for p in peaks], dtype=np.float64)
    n_center = len(centers)
    cap2 = max(keep_hi * 1.6, 6.0) ** 2
    row = np.arange(n_pix)
    lab = np.full(n_pix, -1, dtype=np.int32)
    prev_lab = None
    d2 = np.empty((n_pix, n_center), dtype=np.float64)
    tmp = np.empty((n_pix, n_center), dtype=np.float64)

    for _ in range(6):
        # 必须保留「先减再平方」的直接形式：展开成 |p|²−2p·c+|c|² 虽然少一层临时数组，
        # 但 P_sq 量级达 3×10⁵，与相邻中心的距离差只有 ~1，抵消误差会把边界像素判给邻居
        # （实测 sr3m1 的第 11、12 点簇面积各差 1 个像素，坐标漂 0.034px）。
        # dx² + dy² 逐元素相加，与 ((P−C)**2).sum(axis=2) 逐位相同
        # （2 个元素求和没有重排空间），但省掉 (N,k,2) 的三维临时数组。
        np.subtract(P[:, 0:1], centers[None, :, 0], out=d2)
        d2 *= d2
        np.subtract(P[:, 1:2], centers[None, :, 1], out=tmp)
        tmp *= tmp
        d2 += tmp
        nearest = d2.argmin(axis=1)
        keep = d2[row, nearest] <= cap2
        lab = np.where(keep, nearest, -1)

        # 质心用「按标签稳定排序 + 连续切片求和」：
        #   * 稳定排序保证组内像素顺序与原始布尔索引完全一致
        #   * 连续切片的 .sum() 与原来的 P[sel].sum() 走同一条成对求和路径 → 逐位相同
        #     （改用 bincount 会因累加顺序不同，实测让 sr3m1 的第 10 点漂 0.034px）
        order = np.argsort(lab, kind="stable")
        lab_sorted = lab[order]
        w_sorted = w_all[order]
        x_sorted = P[order, 0]
        y_sorted = P[order, 1]
        counts = np.bincount(lab_sorted[lab_sorted >= 0], minlength=n_center)
        # 排序后 -1（被丢弃的像素）在最前，组起点要整体后移这么多位
        neg = int(n_pix - int(counts.sum()))
        starts = neg + np.concatenate(([0], np.cumsum(counts)[:-1]))
        new_centers = centers.copy()
        for j in range(n_center):
            cnt = int(counts[j])
            if cnt < 15:
                continue
            lo = int(starts[j])
            hi = lo + cnt
            ww = w_sorted[lo:hi]
            new_centers[j, 0] = (x_sorted[lo:hi] * ww).sum() / ww.sum()
            new_centers[j, 1] = (y_sorted[lo:hi] * ww).sum() / ww.sum()

        # 标签分配一旦不变，质心就是同一个不动点，后续迭代可以证明结果相同，直接停
        if prev_lab is not None and np.array_equal(lab, prev_lab):
            centers = new_centers
            break
        prev_lab = lab
        centers = new_centers

    areas = np.bincount(lab[lab >= 0], minlength=n_center) if n_pix else np.zeros(n_center, int)
    dots: List[Dot] = []
    for j in range(n_center):
        area = int(areas[j])
        r = float(np.sqrt(area / math.pi)) if area > 0 else 0.0
        dots.append(Dot(x=float(centers[j][0]), y=float(centers[j][1]), r=r, area=area))

    # 终筛仍以弹孔参考带为准，不用被污染过的中位数
    dots = [d for d in dots
            if d.area >= 20 and ref_lo * 0.5 <= d.r <= ref_hi * 1.4]

    return mask, _sort_bottom_up(dots)


# ---------------------------------------------------------------- 黑孔模式


def detect_blackhat(
    img: np.ndarray,
    min_radius: float = 2.0,
    min_area: float = 8.0,
    max_area: float = 2000.0,
    circularity: float = 0.45,
    merge_dist: float = 6.0,
) -> Tuple[np.ndarray, List[Dot]]:
    """靶纸黑孔：形态学黑帽把「比周围暗的小块」抬出来。

    单阈值永远落在某个象限里：定高了漏孔，定低了把靶环线也吃进来。所以扫 5 个分位，
    把各阈值下的候选全部合并，再由圆度/尺寸/近邻合并筛掉环线与污渍。
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    blackhat = cv2.morphologyEx(blur, cv2.MORPH_BLACKHAT, kernel)
    if float(blackhat.max()) <= 0:
        raise RuntimeError("黑帽响应全 0：图里没有暗孔，或分辨率/对比度太低")

    k3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    combined = np.zeros(gray.shape, np.uint8)
    cands: List[Dot] = []

    for pct in (99.4, 99.1, 98.8, 98.4, 98.0):
        thr = max(16, int(np.percentile(blackhat, pct)))
        _, m = cv2.threshold(blackhat, thr, 255, cv2.THRESH_BINARY)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k3)
        m = cv2.dilate(m, k3, iterations=1)
        combined = cv2.max(combined, m)

        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in cnts:
            area = float(cv2.contourArea(c))
            if area < min_area or area > max_area:
                continue
            per = float(cv2.arcLength(c, True))
            if per <= 0:
                continue
            circ = 4.0 * math.pi * area / (per * per)
            if circ < circularity:
                continue
            (cx, cy), rad = cv2.minEnclosingCircle(c)
            if rad < min_radius:
                continue
            mom = cv2.moments(c)
            if mom["m00"] > 0:
                cx = mom["m10"] / mom["m00"]
                cy = mom["m01"] / mom["m00"]
            cands.append(Dot(x=float(cx), y=float(cy), r=float(rad),
                             area=int(area), score=circ * area))

    if not cands:
        raise RuntimeError("黑帽模式没找到合格圆孔；换个占比/裁剪，或改用绿点模式")

    # 近邻合并：同一个孔在 5 个阈值里会重复出现，留响应最强（圆度×面积）的那个
    cands.sort(key=lambda d: -d.score)
    merged: List[Dot] = []
    for d in cands:
        if any(math.hypot(m.x - d.x, m.y - d.y) < merge_dist for m in merged):
            continue
        merged.append(d)

    return combined, _sort_bottom_up(merged)


# ---------------------------------------------------------------- 清洗


def prune_too_close(dots: List[Dot], hard_min: float = 4.0, ratio: float = 0.55) -> List[Dot]:
    """相邻两发间距明显小于常规时，删掉证据更弱的那个。

    漏检会让弹道出现一个「假空档」，误检会让两发贴在一起。后者才是这里要治的：
    真孔连发时相邻间距接近，突然只有常规间距的一半以下，必有一个不是孔。
    """
    cleaned = list(dots)
    while len(cleaned) >= 3:
        gaps = [cleaned[i].y - cleaned[i + 1].y for i in range(len(cleaned) - 1)]
        if not gaps:
            break
        typical = float(np.median(gaps))
        min_gap = max(hard_min, typical * ratio)
        smallest = min(gaps)
        if smallest >= min_gap:
            break
        idx = gaps.index(smallest)
        lower, upper = cleaned[idx], cleaned[idx + 1]
        cleaned.pop(idx if lower.area < upper.area else idx + 1)
    return cleaned


def trim_to_count(dots: List[Dot], target: int) -> Tuple[List[Dot], List[Dot]]:
    """把检出点数收敛到目标发数：删「最像假点」的。

    优先级 = 它与相邻点里的较小间距 − 0.35×横向偏离 − 贴顶加成（顶部那发常被裁切）。
    间距小、横飘远、又贴边的点排在最前面被删——这正是假点的三个特征。
    """
    trimmed = list(dots)
    removed: List[Dot] = []
    if target <= 0 or len(trimmed) <= target:
        return trimmed, removed

    while len(trimmed) > target:
        gaps = [trimmed[i].y - trimmed[i + 1].y for i in range(len(trimmed) - 1)]
        typical = float(np.median(gaps)) if gaps else 0.0
        med_x = float(np.median([d.x for d in trimmed]))

        best_index = len(trimmed) - 1
        best_priority = float("inf")
        for i, d in enumerate(trimmed):
            prev_gap = gaps[i - 1] if i > 0 else float("inf")
            next_gap = gaps[i] if i < len(gaps) else float("inf")
            close_gap = min(prev_gap, next_gap)
            x_dev = abs(d.x - med_x)
            top_bonus = 12.0 if d.y < 20 else 0.0
            priority = close_gap - x_dev * 0.35 - top_bonus
            if priority < best_priority or (
                math.isclose(priority, best_priority) and i > best_index
            ):
                best_priority = priority
                best_index = i
        removed.append(trimmed.pop(best_index))
    return trimmed, removed


# ---------------------------------------------------------------- 弹道检查


def check_dots(dots: Sequence[Dot], w: int, h: int) -> List[str]:
    """贴边、纵向突变、左右横跳。都不是致命错，但要看标注图确认。"""
    warns: List[str] = []
    if len(dots) < 2:
        return warns

    for i, d in enumerate(dots):
        if not (4 <= d.x <= w - 5 and 4 <= d.y <= h - 5):
            warns.append(f"第{i + 1}点 ({d.x:.1f},{d.y:.1f}) 贴边，质心可能被裁")

    dys = [dots[i].y - dots[i + 1].y for i in range(len(dots) - 1)]
    med = float(np.median(dys)) if dys else 0.0
    if med > 0:
        for i, dy in enumerate(dys):
            if dy <= 0:
                warns.append(f"第{i + 1}发 dy={dy:.1f}<=0：纵向排序可疑")
            elif dy > med * 3 or dy < med * 0.3:
                warns.append(f"第{i + 1}发 dy={dy:.1f} 偏离中位数 {med:.1f}，疑似漏检/误检")

    # 左右横跳：假点插进弹道时，两侧的横向位移会一大正一大负地弹回来。
    # 单发横移本身不能设死阈值（SVTH 整条弹道每发横移 13px 是正常压枪），
    # 只抓「相邻两发都远超中位数且方向相反」这种来回。
    dxs = [dots[i].x - dots[i + 1].x for i in range(len(dots) - 1)]
    medx = float(np.median([abs(v) for v in dxs])) if dxs else 0.0
    lim = max(medx * 3.0, 6.0)
    for i in range(len(dxs) - 1):
        a, b = dxs[i], dxs[i + 1]
        if abs(a) > lim and abs(b) > lim and a * b < 0:
            warns.append(
                f"第{i + 2}发附近左右横跳（dx {a:+.1f}→{b:+.1f}，横向中位 {medx:.1f}）："
                f"疑似假点插进弹道，按标注图核对"
            )
    return warns


# ---------------------------------------------------------------- 总入口


def detect(
    img: np.ndarray,
    mode: str = "auto",
    expected: int = 0,
    prune: bool = True,
    min_peak: float = 2.5,
    nms_k: float = 1.3,
    hsv_lo: Tuple[int, int, int] = DEFAULT_HSV_LO,
    hsv_hi: Tuple[int, int, int] = DEFAULT_HSV_HI,
) -> Detection:
    """检测 + 清洗，返回完整结果（含警告与被剔除的点，供界面显示）。"""
    h, w = img.shape[:2]
    dropped: List[Dot] = []
    used = mode

    if mode in ("green", "auto"):
        try:
            mask, dots = detect_green(img, min_peak=min_peak, nms_k=nms_k,
                                      hsv_lo=hsv_lo, hsv_hi=hsv_hi, dropped_out=dropped)
            used = "green"
        except RuntimeError:
            if mode == "green":
                raise
            mask, dots = detect_blackhat(img)
            used = "blackhat"
    elif mode == "blackhat":
        mask, dots = detect_blackhat(img)
        used = "blackhat"
    else:
        raise ValueError(f"未知检测模式: {mode}")

    removed: List[Dot] = []
    if prune and len(dots) >= 3:
        dots = prune_too_close(dots)
    if expected and expected > 0:
        dots, removed = trim_to_count(dots, expected)

    dots = _sort_bottom_up(dots)
    return Detection(
        dots=dots, mask=mask, mode=used,
        warnings=check_dots(dots, w, h),
        dropped=dropped, width=w, height=h,
    )


def average_detections(detections: Sequence[Detection]) -> Tuple[List[Dot], List[str]]:
    """多张同枪着弹图按发次平均，压掉单张的抖动。

    只保证「每张图的第 i 发对应同一发」，所以张数不一致或点数不一致时不平均，
    直接把问题抛回去——静默对齐错位会生成一条谁也不认识的弹道。
    """
    if not detections:
        raise RuntimeError("没有可平均的检测结果")
    if len(detections) == 1:
        return list(detections[0].dots), []

    counts = [d.count for d in detections]
    if len(set(counts)) != 1:
        raise RuntimeError(f"样本弹孔数不一致 {counts}，无法按发次平均；请统一目标发数或换图")

    warns: List[str] = []
    out: List[Dot] = []
    for i in range(counts[0]):
        xs = [d.dots[i].x for d in detections]
        ys = [d.dots[i].y for d in detections]
        rs = [d.dots[i].r for d in detections]
        spread = float(np.std(ys))
        if spread > 6.0:
            warns.append(f"第{i + 1}发在 {len(detections)} 张样本间纵向标准差 {spread:.1f}px，样本差异偏大")
        out.append(Dot(x=float(np.mean(xs)), y=float(np.mean(ys)),
                       r=float(np.mean(rs)), area=int(np.mean([d.dots[i].area for d in detections]))))
    warns.append(f"已对 {len(detections)} 张样本按发次平均（每发 {counts[0]} 点）")
    return _sort_bottom_up(out), warns
