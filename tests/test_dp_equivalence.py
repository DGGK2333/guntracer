# -*- coding: utf-8 -*-
"""DP 等价性验证：数组版 split_count 必须与「原字典版」逐位一致。

原字典版在这里作为**参考实现**保留一份（独立写出，便于对照），
新实现只是把 dict 换成定长数组，迭代顺序、比较的严格性、回溯路径都必须相同。
任何一例不等就是回归。
"""

import itertools
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guntracer.core import macro as M


def split_count_reference(c, n, table):
    """原实现（dict 版）——逐行照抄自移植前的代码。"""
    import math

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
    pars = []
    for i in range(n):
        ndp, par = {}, {}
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

    counts = []
    s = A
    for i in range(n - 1, -1, -1):
        ps, k = pars[i][s]
        counts.append(k)
        s = ps
    counts.reverse()

    parts = [(sign * k, sign * table[k]) for k in counts]
    return M.order_linear(parts, sign * c / float(n))


def both(c, n, table):
    try:
        ref = split_count_reference(c, n, table)
        ref_err = None
    except RuntimeError:
        ref, ref_err = None, True
    try:
        new = M.split_count(c, n, table)
        new_err = None
    except RuntimeError:
        new, new_err = None, True
    return (ref, ref_err), (new, new_err)


def check_case(c, n, table, scale_label: str):
    """返回不一致说明，或 None。

    容忍一种差异：新实现在「放宽候选上限」后能解出旧实现解不出的情况（这是修好的 bug）；
    但此时新结果必须自洽（段数、求和、每个值都是该计数的规范值）。
    """
    (ref, ref_err), (new, new_err) = both(c, n, table)
    if ref_err and not new_err:
        if len(new) != n or sum(p[0] for p in new) != c:
            return f"{scale_label} c={c} n={n}: 新解不自洽 {new!r}"
        for count, value in new:
            if count and table.get(abs(count)) != abs(value):
                return f"{scale_label} c={c} n={n}: 段值 {value} 非规范 {new!r}"
        return None
    if (ref, ref_err) != (new, new_err):
        return f"{scale_label} c={c} n={n}: ref={ref!r}/{ref_err} new={new!r}/{new_err}"
    return None


def main() -> int:
    fails = []
    checked = 0

    # 1 · 系统枚举：真实用到的缩放带（0.6~2.4）× 段数 2~8 × 计数 0~150
    for si in range(6, 25):
        scale = si / 10.0
        table = M.attainable(scale, 400)
        for c, n in itertools.product(range(0, 151), range(2, 9)):
            checked += 1
            problem = check_case(c, n, table, f"scale={scale}")
            if problem:
                fails.append(problem)

    # 2 · 负计数 + 极端缩放 + 稀疏可达表
    rnd = random.Random(20261211)
    for _ in range(4000):
        scale = rnd.uniform(0.25, 4.0)
        c = rnd.randint(-500, 500)
        n = rnd.randint(2, 8)
        table = M.attainable(scale, max(abs(c) + 8, 24))
        checked += 1
        problem = check_case(c, n, table, f"scale={scale:.4f}")
        if problem:
            fails.append(problem)

    # 3 · 无解路径也要一致（缩放 <1 时可达表会变稀疏）
    for scale in (0.11, 0.13, 0.17, 0.23):
        table = M.attainable(scale, 200)
        for c in range(0, 60):
            for n in (2, 3, 5):
                checked += 1
                problem = check_case(c, n, table, f"稀疏 scale={scale}")
                if problem:
                    fails.append(problem)

    print(f"比对 {checked} 例 · 不一致 {len(fails)}")
    for f in fails[:10]:
        print("  FAIL", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
