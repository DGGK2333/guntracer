# -*- coding: utf-8 -*-
"""弹道数学 → QuickInput 宏 JSON。

移植自作者的 ``qi_macro.py``（算法与阈值完全保留），只做了结构化包装：

关键约束（来自 QuickInput 2026-6-8 源码语义）：

  * 移动动作 ``type=4``：执行 ``(int)(数值 × moveScaleX/Y)``，**向零截断**。
    所以「把一发拆成 n 段」不能简单除以 n，必须按“真实鼠标计数”求解，
    保证每段小段截断后的计数之和 == 该发目标计数（否则 29 发累计会丢高度）。
  * 等待动作 ``type=2``：实际时长 = 等待值 / speed。
    所以等待总和 W 与 speed 反解：``W = round(60000/rpm)``，``speed = W /(60000/rpm)``，
    使 W / speed 精确等于一发周期，射速零误差。
  * 段数不能贪多：每多发一次事件就多一次定时器调用，射速越快单发周期越短，
    段数一多等待就被压到 1~3ms，宏引擎吃不下（触发键输入被吞）。
"""

import copy
from bisect import bisect_left, bisect_right
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# ---------------- 射速 -> 段数 策略 ----------------
SEGMENT_TABLE = (
    (550.0, 6),
    (700.0, 5),
    (830.0, 4),
    (1000.0, 3),
    (1e9, 2),
)

DEFAULT_MIN_WAIT = 8.0
DEFAULT_MAX_SEGMENTS = 8

# 模板：字段与软件一致，只覆盖 name/speed/moveScale/actions
TEMPLATE = {
    "actions": [],
    "actionsEnding": [],
    "app": "QuickInput",
    "count": 0,
    "curBlock": False,
    "document_charset": "UTF8",
    "key": 1,
    "key1": 1,
    "key2": 0,
    "keyBlock": False,
    "mode": 1,
    "moveScaleX": 1.0,
    "moveScaleY": 0.7,
    "name": "",
    "posScaleX": 0,
    "posScaleY": 0,
    "script": "",
    "speed": 1.0,
    "state": False,
    "timer": False,
    "timerEnd": 0,
    "timerStart": 0,
    "type": "QuickInputMacro",
    "ver": "2026-6-8",
    "wndChild": False,
    "wndClass": "",
    "wndMatch": False,
    "wndMatchClass": "",
    "wndMatchName": "",
    "wndMatchProc": "",
    "wndName": "",
    "wndProc": "",
    "wndState": False,
}

OVERRIDABLE = {"actions", "name", "speed", "moveScaleX", "moveScaleY"}

MOVE_TYPE = 4
WAIT_TYPE = 2
BLOCK_TYPE = 7
END_TYPE = 1


# ---------------------------------------------------------------- 计数换算


def cum_round(vals: Sequence[float]) -> List[int]:
    """累计取整：前缀和误差 <= 0.5，总位移不漂移。"""
    out: List[int] = []
    af, ai = 0.0, 0
    for v in vals:
        af += v
        t = int(round(af))
        out.append(t - ai)
        ai = t
    return out


def attainable(scale: float, upto: int) -> Dict[int, int]:
    """count -> 反查用的整数数值 p（保证 p 尽量是本来像素量）。"""
    return _attainable(float(scale), int(upto))


_ATTAINABLE_CACHE: Dict[Tuple[float, int], Dict[int, int]] = {}


def _attainable(scale: float, upto: int) -> Dict[int, int]:
    # 键用原始 float（不四舍五入）：int(p*scale) 对 scale 的末位敏感，改一点点就会换结果
    key = (scale, upto)
    cached = _ATTAINABLE_CACHE.get(key)
    if cached is not None:
        return cached
    table: Dict[int, int] = {}
    for p in range(0, upto + 2):
        c = int(p * scale)
        if c not in table:
            table[c] = p
    if len(_ATTAINABLE_CACHE) > 256:      # 缓存只做复用，不追求无限命中
        _ATTAINABLE_CACHE.clear()
    _ATTAINABLE_CACHE[key] = table
    return table


def split_count(c: int, n: int, table: Dict[int, int]) -> List[Tuple[int, int]]:
    """把整数计数 c 拆成 n 段（每段都是截断后真实可达的计数），均分且前缀线性。

    返回 ``[(count, p), ...]``，满足 ``sum(int(p*scale)) == c``。
    """
    if n == 1:
        if abs(c) not in table:
            raise RuntimeError(f"计数 {c} 在本次缩放下无法用单次移动表示；段数至少 2")
        return [(c, table[abs(c)] * (1 if c >= 0 else -1))] if c else [(0, 0)]

    sign = 1 if c >= 0 else -1
    A = abs(c)
    if A == 0:
        return [(0, 0)] * n

    target = A / float(n)
    narrow = min(A, int(math.ceil(target * 2)) + 2)

    # 先在「窄候选」（每段不超过约 2 倍均值）里求解，段值会比较均衡。
    # 缩放 >1 时可达计数是稀疏的（int(p×2.263) = 0,2,4,6,9…），窄候选里可能凑不出目标，
    # 而放宽到全部可达计数就凑得出——只是某一段会偏大。宁可给一条不均衡但正确的弹道，
    # 也不该让整个宏生成失败。
    counts = None
    for cap in (narrow, A):
        cands = sorted(k for k in table if k <= cap)
        if not cands:
            continue
        counts = _dp_counts(A, n, cands, target)
        if counts is not None:
            break
    if counts is None:
        raise RuntimeError(
            f"计数 {c} 拆 {n} 段无解：缩放 {_scale_of(table)} 下可达位移是稀疏的，"
            f"{n} 个可达值凑不出 {A}。调大段数，或把灵敏度/缩放改成更细的档位")
    parts = [(sign * k, sign * table[k]) for k in counts]
    return order_linear(parts, sign * c / float(n))


def _table_upto(scale: float, max_count: int) -> int:
    """可达表要生成到「能表示出 max_count」为止。

    原来传的是 ``max_count + 8``，那是把 upto 当成计数上界用的——对缩放 ≥1 恰好够，
    但缩放 <1 时 ``int(p×scale)`` 增长更慢，表的最大计数只有 ``int((max_count+9)×scale)``。
    缩放 0.385、需要 97 计数、拆 2 段时，表顶只到 40，两个可达值凑不满 97，
    整条宏生成失败——而实际上 97 是能凑出来的，只是表里没给。
    这里按缩放反推需要的 p 上界，问题整类消失。
    """
    if scale <= 0:
        return max_count + 2
    return int(math.ceil(max_count / scale)) + 2


# ---------------------------------------------------------------- 可达和兜底


_SUM_MASK_CACHE: Dict[Tuple[float, int, int], int] = {}


def _reachable_sum_mask(scale: float, n: int, limit: int) -> int:
    """n 段可达计数之和的位图：第 k 位为 1 ⇔ k 能由 n 个可达计数精确凑出。

    可达集在缩放 >1 时是稀疏的，某些计数用 n 段根本凑不出（例如 scale≈2.44、
    n=3 时的 1/3/5）。这里一次性算出所有可达和，供 ``fit_counts`` 取最近值。
    """
    key = (float(scale), int(n), int(limit))
    cached = _SUM_MASK_CACHE.get(key)
    if cached is not None:
        return cached
    table = _attainable(float(scale), _table_upto(float(scale), int(limit)))
    cands = sorted(k for k in table if 0 <= k <= limit)
    mask = 1
    cap_mask = (1 << (limit + 1)) - 1
    for _ in range(n):
        nxt = 0
        for k in cands:
            nxt |= mask << k
        mask = nxt & cap_mask
    if len(_SUM_MASK_CACHE) > 128:
        _SUM_MASK_CACHE.clear()
    _SUM_MASK_CACHE[key] = mask
    return mask


def _nearest_bit(mask: int, value: float) -> int:
    """位图里离实数值 value 最近的置位位置（同距取较大值，保住该发在方向上的位移）。"""
    value = max(0.0, float(value))
    floor_v = int(math.floor(value))
    low_bits = mask & ((1 << (floor_v + 1)) - 1)
    best = None
    best_dist = float("inf")
    if low_bits:
        low = low_bits.bit_length() - 1
        best, best_dist = low, value - low
    ceil_v = int(math.ceil(value))
    high_bits = mask >> ceil_v
    if high_bits:
        high = ceil_v + ((high_bits & -high_bits).bit_length() - 1)
        dist = high - value
        if dist <= best_dist:
            best = high
    return int(best if best is not None else 0)


def fit_counts(deltas: Sequence[float], scale: float, segments: int) -> List[int]:
    """逐发像素位移 → 整数计数，且每个计数都保证能被 n 段精确凑出。

    可达计数稠密（缩放 ≤1）时，结果与 ``cum_round`` **逐位一致**；
    缩放 >1 时可达集稀疏，某发目标计数可能无精确解（scale≈2.44、3 段凑不出 5）。
    这时取最近的可达和，偏差以「累计残差」形式带到下一发——误差不随发数累积，
    也不会让整条宏生成/调参失败。每发内部仍由 ``split_count`` 精确凑出该计数。
    """
    n = max(2, int(segments))
    if not deltas:
        return []
    scale = float(scale)
    max_mag = max(abs(float(d)) for d in deltas) * scale
    tail = int(math.ceil(scale)) + 2
    limit = int(math.ceil(max_mag)) + tail * (n + 2) + 8
    mask = _reachable_sum_mask(scale, n, limit)

    counts: List[int] = []
    af = 0.0
    ai = 0
    for delta in deltas:
        af += float(delta) * scale
        exact = int(round(af)) - ai          # 与 cum_round 完全同一条路径
        if abs(exact) <= limit and (mask >> abs(exact)) & 1:
            c = exact
        else:
            desired = af - ai
            sign = 1 if desired >= 0 else -1
            reach = _nearest_bit(mask, min(abs(desired), float(limit)))
            c = sign * reach
        counts.append(c)
        ai += c
    return counts


def _scale_of(table: Dict[int, int]) -> str:
    """从可达表反推缩放（表里 count->p，取 p 最大那项的比值）。"""
    try:
        count, p = max(((c, q) for c, q in table.items() if q > 0), key=lambda kv: kv[1])
        return f"≈{count / p:.3f}"
    except (ValueError, ZeroDivisionError):
        return "?"


def _dp_counts(A: int, n: int, cands: List[int], target: float) -> Optional[List[int]]:
    """定长数组 DP：用 n 个候选值凑出 A，代价 Σ(k−target)²。无解返回 None。"""
    INF = float("inf")
    maxc = cands[-1]
    dp = [INF] * (A + 1)
    dp[0] = 0.0
    order = [0]
    back_sum: List[List[int]] = []
    back_k: List[List[int]] = []
    for i in range(n):
        left = n - i - 1
        ndp = [INF] * (A + 1)
        par = [-1] * (A + 1)
        pk = [-1] * (A + 1)
        next_order: List[int] = []
        span = left * maxc
        for s in order:
            hi = bisect_right(cands, A - s)
            lo = bisect_left(cands, A - s - span)
            for idx in range(lo, hi):
                k = cands[idx]
                ns = s + k
                cost = dp[s] + (k - target) ** 2
                if cost < ndp[ns] - 1e-12:
                    if ndp[ns] == INF:
                        next_order.append(ns)
                    ndp[ns] = cost
                    par[ns] = s
                    pk[ns] = k
        if not next_order:
            return None
        dp, order = ndp, next_order
        back_sum.append(par)
        back_k.append(pk)

    if dp[A] == INF:
        return None
    counts: List[int] = []
    s = A
    for i in range(n - 1, -1, -1):
        counts.append(back_k[i][s])
        s = back_sum[i][s]
    counts.reverse()
    return counts


def order_linear(parts: List[Tuple[int, int]], ideal: float) -> List[Tuple[int, int]]:
    """重排成前缀最接近线性的顺序（n<=8，子集 DP）。"""
    n = len(parts)
    if n <= 2:
        return parts
    states: Dict[int, Tuple[float, List[int]]] = {0: (0.0, [])}
    for _ in range(n):
        nxt: Dict[int, Tuple[float, List[int]]] = {}
        for mask, (dev, seq) in states.items():
            acc = sum(parts[j][0] for j in seq)
            for j in range(n):
                if mask >> j & 1:
                    continue
                nm = mask | (1 << j)
                ndev = max(dev, abs(acc + parts[j][0] - (len(seq) + 1) * ideal))
                if nm not in nxt or nxt[nm][0] > ndev:
                    nxt[nm] = (ndev, seq + [j])
        states = nxt
        if not states:
            break
    full = (1 << n) - 1
    if full not in states:
        return parts
    _, order = states[full]
    return [parts[j] for j in order]


# ---------------------------------------------------------------- 时间轴


def choose_segments(rpm: float, min_wait: float, cap: int) -> int:
    interval = 60000.0 / rpm
    base = next(seg for up, seg in SEGMENT_TABLE if rpm <= up)
    hard = int(math.floor(interval / min_wait)) - 1
    return max(2, min(base, hard, cap))


def make_waits(total: int, k: int) -> List[int]:
    q, r = divmod(int(total), k)
    return [q + (1 if i < r else 0) for i in range(k)]


@dataclass
class BlockRow:
    """一发（相邻两点之间）的补偿明细。"""

    idx: int
    cx: int
    cy: int
    x_counts: List[int]
    y_counts: List[int]
    x_vals: List[int]
    y_vals: List[int]


@dataclass
class MacroBuild:
    macro: dict
    rows: List[BlockRow]
    waits: List[int]
    wait_total: int
    speed: float
    interval: float
    segments: int
    scale_x: float
    scale_y: float
    rpm: float
    notes: List[str] = field(default_factory=list)

    @property
    def real_interval_ms(self) -> float:
        return self.wait_total / self.speed

    @property
    def real_rpm(self) -> float:
        return 60000.0 / self.real_interval_ms

    @property
    def total_x(self) -> int:
        return sum(r.cx for r in self.rows)

    @property
    def total_y(self) -> int:
        return sum(r.cy for r in self.rows)


def build_macro(
    cx: Sequence[int],
    cy: Sequence[int],
    name: str,
    rpm: float,
    scale_x: float,
    scale_y: float,
    segments: int,
    min_wait: float = DEFAULT_MIN_WAIT,
    cap: int = DEFAULT_MAX_SEGMENTS,
) -> MacroBuild:
    interval = 60000.0 / rpm
    n_wait = segments + 1
    wait_total = max(int(round(interval)), n_wait)
    speed = wait_total / interval
    waits = make_waits(wait_total, n_wait)
    notes: List[str] = []

    if wait_total / n_wait < min_wait - 0.5:
        real_min = wait_total / n_wait / speed
        notes.append(f"单次等待 {real_min:.1f}ms 低于下限 {min_wait}ms（段数已钳到 {segments}）")

    tx = attainable(scale_x, _table_upto(scale_x, max([abs(v) for v in cx] + [0])))
    ty = attainable(scale_y, _table_upto(scale_y, max([abs(v) for v in cy] + [0])))

    macro = copy.deepcopy(TEMPLATE)
    macro["name"] = name
    macro["speed"] = speed
    macro["moveScaleX"] = float(scale_x)
    macro["moveScaleY"] = float(scale_y)
    macro["actions"] = []

    # 同一条弹道上相邻两发的补偿量高度重复（同一把枪往往连续几发都是 ±2/±3），
    # 而 split_count 是这条链上最贵的一步。按 (axis, count) 记忆化，结果完全相同。
    cache_x: Dict[int, List[Tuple[int, int]]] = {}
    cache_y: Dict[int, List[Tuple[int, int]]] = {}

    rows: List[BlockRow] = []
    for idx, (cxi, cyi) in enumerate(zip(cx, cy), 1):
        key_x, key_y = int(cxi), int(cyi)
        sxp = cache_x.get(key_x)
        if sxp is None:
            sxp = split_count(key_x, segments, tx)
            cache_x[key_x] = sxp
        syp = cache_y.get(key_y)
        if syp is None:
            syp = split_count(key_y, segments, ty)
            cache_y[key_y] = syp
        body: List[dict] = [{"max": waits[0], "min": waits[0], "type": WAIT_TYPE}]
        for k in range(segments):
            body.append({"move": True, "type": MOVE_TYPE, "x": int(sxp[k][1]), "y": int(syp[k][1])})
            body.append({"max": waits[k + 1], "min": waits[k + 1], "type": WAIT_TYPE})
        macro["actions"].append({"max": 1, "min": 1, "next": body, "type": BLOCK_TYPE})
        rows.append(BlockRow(
            idx=idx, cx=key_x, cy=key_y,
            x_counts=[p[0] for p in sxp], y_counts=[p[0] for p in syp],
            x_vals=[p[1] for p in sxp], y_vals=[p[1] for p in syp],
        ))
    macro["actions"].append({"type": END_TYPE})

    return MacroBuild(macro=macro, rows=rows, waits=waits, wait_total=wait_total,
                      speed=speed, interval=interval, segments=segments,
                      scale_x=scale_x, scale_y=scale_y, rpm=rpm, notes=notes)


def verify_macro(build: MacroBuild, dot_count: int) -> None:
    """逐条断言。任何一条不过就抛异常，绝不写出半成品宏。"""
    macro = build.macro
    for k, v in TEMPLATE.items():
        if k in OVERRIDABLE:
            continue
        assert macro[k] == v, f"模板字段被改动: {k}"

    blocks = [a for a in macro["actions"] if a.get("type") == BLOCK_TYPE]
    assert len(blocks) == dot_count - 1, "补偿段数 != 弹孔数-1"
    assert macro["actions"][-1].get("type") == END_TYPE, "末动作必须是 type=1"

    sx, sy = macro["moveScaleX"], macro["moveScaleY"]
    for i, (b, r) in enumerate(zip(blocks, build.rows)):
        body = b["next"]
        waits = [n for n in body if n.get("type") == WAIT_TYPE]
        moves = [n for n in body if n.get("type") == MOVE_TYPE]
        assert b["max"] == 1 and b["min"] == 1
        assert len(waits) == build.segments + 1 and len(moves) == build.segments
        assert all(w["min"] == w["max"] for w in waits)
        assert sum(w["min"] for w in waits) == build.wait_total, (i, "时间轴不一致")
        gx = sum(int(mv["x"] * sx) for mv in moves)
        gy = sum(int(mv["y"] * sy) for mv in moves)
        assert gx == r.cx, (i + 1, "x 计数不一致", gx, r.cx)
        assert gy == r.cy, (i + 1, "y 计数不一致", gy, r.cy)

    real = build.wait_total / macro["speed"]
    assert abs(real - build.interval) < 1e-9, ("射速偏差", real, build.interval)
    assert abs(60000.0 / real - build.rpm) < 1e-6


# ---------------------------------------------------------------- 回放视图


@dataclass
class ShotStep:
    """回放用的一步：先等 wait_ms，再相对移动 (dx, dy) 个鼠标计数。"""

    wait_ms: float
    dx: int
    dy: int


def playback_steps(macro: dict, scale_x: Optional[float] = None,
                   scale_y: Optional[float] = None,
                   rate: float = 1.0) -> List[List[ShotStep]]:
    """把宏 JSON 反解成逐发步骤，供内置引擎回放（语义与 QuickInput 一致）。

    - 等待值 / speed = 真实毫秒，再除以 rate（1.0 = 按原射速）
    - 移动值 × moveScale 向零截断 = 真实鼠标计数
    """
    sx = float(macro.get("moveScaleX", 1.0)) if scale_x is None else float(scale_x)
    sy = float(macro.get("moveScaleY", 1.0)) if scale_y is None else float(scale_y)
    speed = float(macro.get("speed", 1.0)) or 1.0
    rate = rate if rate and rate > 0 else 1.0

    shots: List[List[ShotStep]] = []
    for action in macro.get("actions", []):
        if action.get("type") != BLOCK_TYPE:
            continue
        steps: List[ShotStep] = []
        for node in action.get("next", []):
            node_type = node.get("type")
            if node_type == WAIT_TYPE:
                steps.append(ShotStep(wait_ms=float(node.get("min", 0)) / speed / rate, dx=0, dy=0))
            elif node_type == MOVE_TYPE:
                dx = int(node.get("x", 0) * sx)
                dy = int(node.get("y", 0) * sy)
                if steps:
                    steps[-1].dx += dx
                    steps[-1].dy += dy
                else:
                    steps.append(ShotStep(wait_ms=0.0, dx=dx, dy=dy))
        if steps:
            shots.append(steps)
    return shots


def macro_summary(macro: dict) -> Dict[str, object]:
    """从宏 JSON 里反推可读信息（给宏库列表和引擎面板用）。"""
    actions = macro.get("actions", [])
    blocks = [a for a in actions if a.get("type") == BLOCK_TYPE]
    speed = float(macro.get("speed", 1.0)) or 1.0
    waits: List[int] = []
    per_shot_moves = 0
    if blocks:
        body = blocks[0].get("next", [])
        waits = [int(n.get("min", 0)) for n in body if n.get("type") == WAIT_TYPE]
        per_shot_moves = sum(1 for n in body if n.get("type") == MOVE_TYPE)
    total_wait = sum(waits)
    interval = total_wait / speed if speed else 0.0
    return {
        "name": macro.get("name", ""),
        "shots": len(blocks),
        "speed": speed,
        "moves_per_shot": per_shot_moves,
        "wait_total": total_wait,
        "interval_ms": interval,
        "rpm": (60000.0 / interval) if interval else 0.0,
        "scale_x": float(macro.get("moveScaleX", 1.0)),
        "scale_y": float(macro.get("moveScaleY", 1.0)),
        "trigger_vk": int(macro.get("key", 0) or 0),
        "has_end": bool(actions and actions[-1].get("type") == END_TYPE),
    }
