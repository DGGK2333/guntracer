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
    table: Dict[int, int] = {}
    for p in range(0, int(upto) + 2):
        c = int(p * scale)
        if c not in table:
            table[c] = p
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
    cap = min(A, int(math.ceil(target * 2)) + 2)
    cands = [k for k in table if k <= cap]
    cands.sort()
    if not cands:
        raise RuntimeError(f"计数 {c} 无可行候选")

    INF = float("inf")
    maxc = cands[-1]
    dp = {0: 0.0}
    pars: List[Dict[int, Tuple[int, int]]] = []
    for i in range(n):
        ndp: Dict[int, float] = {}
        par: Dict[int, Tuple[int, int]] = {}
        left = n - i - 1
        for s, base in dp.items():
            for k in cands:
                ns = s + k
                if ns > A:
                    break
                if A - ns > left * maxc:
                    continue
                cost = base + (k - target) ** 2
                if cost < ndp.get(ns, INF) - 1e-12:
                    ndp[ns] = cost
                    par[ns] = (s, k)
        if not ndp:
            raise RuntimeError(f"计数 {c} 拆 {n} 段无解（候选上限 {cap}）")
        dp, pars = ndp, pars + [par]

    if A not in dp:
        raise RuntimeError(f"计数 {c} 拆 {n} 段凑不齐")

    counts: List[int] = []
    s = A
    for i in range(n - 1, -1, -1):
        ps, k = pars[i][s]
        counts.append(k)
        s = ps
    counts.reverse()

    parts = [(sign * k, sign * table[k]) for k in counts]
    return order_linear(parts, sign * c / float(n))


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

    tx = attainable(scale_x, max([abs(v) for v in cx] + [0]) + 8)
    ty = attainable(scale_y, max([abs(v) for v in cy] + [0]) + 8)

    macro = copy.deepcopy(TEMPLATE)
    macro["name"] = name
    macro["speed"] = speed
    macro["moveScaleX"] = float(scale_x)
    macro["moveScaleY"] = float(scale_y)
    macro["actions"] = []

    rows: List[BlockRow] = []
    for idx, (cxi, cyi) in enumerate(zip(cx, cy), 1):
        sxp = split_count(int(cxi), segments, tx)
        syp = split_count(int(cyi), segments, ty)
        body: List[dict] = [{"max": waits[0], "min": waits[0], "type": WAIT_TYPE}]
        for k in range(segments):
            body.append({"move": True, "type": MOVE_TYPE, "x": int(sxp[k][1]), "y": int(syp[k][1])})
            body.append({"max": waits[k + 1], "min": waits[k + 1], "type": WAIT_TYPE})
        macro["actions"].append({"max": 1, "min": 1, "next": body, "type": BLOCK_TYPE})
        rows.append(BlockRow(
            idx=idx, cx=int(cxi), cy=int(cyi),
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
