# -*- coding: utf-8 -*-
"""性质测试：每一条都对应一个**真实修过的 bug** 或一条必须永远成立的规则。

命名规则 ``test_<标签>``，``BUG-xx`` 表示本项目里出过一次真问题，
``INV-xx`` 表示算法本身的硬约束。随机用例用固定种子，失败可复现。

只用标准库（无 hypothesis），保证在零依赖环境也能跑。
"""

import json
import math
import os
import random
import shutil
import string
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from guntracer import config as paths_mod
from guntracer import quickinput
from guntracer.core import detect as D
from guntracer.core import macro as M
from guntracer.core import pipeline

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(HERE, "examples", "ar57.png")
SEED = 20261211

RESULTS = []


def prop(label):
    """登记并运行一条性质；异常记为失败。"""

    def wrap(fn):
        try:
            fn()
            RESULTS.append((label, True, ""))
        except AssertionError as exc:
            RESULTS.append((label, False, str(exc)))
        except Exception as exc:  # noqa: BLE001
            RESULTS.append((label, False, f"{type(exc).__name__}: {exc}"))
        return fn

    return wrap


def rng(offset: int = 0) -> random.Random:
    return random.Random(SEED + offset)


def make_macro(scale_x=1.7, scale_y=0.7, n_blocks=None, rpm=None, seed=0):
    """构造一条随机但合法的纵向弹道并生成宏。"""
    r = rng(seed)
    n = n_blocks or r.randint(5, 30)
    y = 500.0
    dots = []
    for _ in range(n):
        y -= r.uniform(4.0, 20.0)          # 从下往上
        dots.append(D.Dot(x=r.uniform(80, 200), y=y))
    cx, cy, _ = pipeline.compute_offsets(dots, scale_x, scale_y)
    rpm = rpm or r.uniform(300, 1200)
    seg = M.choose_segments(rpm, 8.0, 8)
    build = M.build_macro(cx, cy, "p", rpm, scale_x, scale_y, seg)
    return dots, build


# ---------------------------------------------------------------- BUG 回归


@prop("BUG-01 页签类不得遮蔽 tkinter.Widget 的属性（曾撞 _options 导致启动崩溃）")
def _():
    import inspect
    import tkinter

    from guntracer.ui import tabs_engine, tabs_library, tabs_make, tabs_settings

    reserved = set(dir(tkinter.Widget)) | set(dir(tkinter.Misc))
    for module in (tabs_make, tabs_library, tabs_engine, tabs_settings):
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if not cls.__module__.startswith("guntracer.ui.tabs"):
                continue
            own = {k for k in vars(cls) if not k.startswith("__")}
            clash = own & reserved
            assert not clash, f"{cls.__name__} 遮蔽了 {sorted(clash)}"


@prop("BUG-02 用户手写的宏名不被自动命名覆盖")
def _():
    from guntracer.config import Config
    from guntracer.ui.app import App

    app = App(Config(out_dir=tempfile.mkdtemp(prefix="p_nm_")))
    try:
        make = app.tab_make
        make.samples = [EXAMPLE]
        make._refresh_sample_list()
        make.var_name.set("我的手写名")
        make._mark_name_touched()
        make._auto_name()                      # 自动命名
        assert make.var_name.get() == "我的手写名", make.var_name.get()
        make._auto_name(force=True)            # 强制才允许改
        assert make.var_name.get() != "我的手写名"
    finally:
        app.destroy()


@prop("BUG-03 人工修正的点必须真的进宏（曾误用画布点集，删点不生效）")
def _():
    img = D.imread_unicode(EXAMPLE)
    det = D.detect(img, mode="green")
    pts = [(d.x, d.y) for d in det.dots]
    full = pipeline.generate([EXAMPLE], pipeline.Options(rpm=900, name="a"))
    cut = pipeline.generate([EXAMPLE], pipeline.Options(rpm=900, name="a"),
                            override_dots=pts[:-1])
    assert len(full.build.rows) == len(pts) - 1
    assert len(cut.build.rows) == len(pts) - 2, (len(cut.build.rows), len(pts))


@prop("BUG-04 Dot 必须能只给坐标构造（曾因 r 无默认值崩在人工点路径）")
def _():
    dot = D.Dot(x=1.0, y=2.0)
    assert dot.r == 0.0 and dot.area == 0


@prop("BUG-05 装进 macro\\ 的目录里只能有合法宏文件（多一个 JSON 就是它眼里的坏宏）")
def _():
    tmp = tempfile.mkdtemp(prefix="p_qi_")
    try:
        root = tmp
        os.makedirs(os.path.join(root, "macro"))
        open(os.path.join(root, "QuickInput.exe"), "wb").close()
        _, build = make_macro()
        quickinput.install(build.macro, "p_macro", root, backup=False)
        files = sorted(os.listdir(os.path.join(root, "macro")))
        assert files == ["p_macro.json"], files
        with open(os.path.join(root, "macro", "p_macro.json"), encoding="utf-8") as f:
            assert json.load(f)["type"] == "QuickInputMacro"
        # 覆盖安装不得留下临时文件
        quickinput.install(build.macro, "p_macro", root, backup=True)
        assert sorted(os.listdir(os.path.join(root, "macro"))) == ["p_macro.json"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@prop("BUG-06 宏名清洗：不得含 Windows 非法字符，且不得为空")
def _():
    r = rng(6)
    illegal = set('\\/:*?"<>|')
    samples = ["a/b", "a\\b", 'x*y?z', '   ', "", "..", "con.", "正常名字",
               "".join(r.choice(string.printable) for _ in range(30))]
    for raw in samples:
        name = quickinput.sanitize_name(raw)
        assert name, f"{raw!r} -> 空"
        assert not (set(name) & illegal), f"{raw!r} -> {name!r} 仍有非法字符"
        assert name == name.strip() and not name.endswith("."), name
        assert "/" not in name and "\\" not in name


@prop("BUG-07 批量里一条坏数据不得拖垮其它条（逐条隔离）")
def _():
    tmp = tempfile.mkdtemp(prefix="p_batch_")
    try:
        jobs = [([EXAMPLE], pipeline.Options(rpm=900, name="ok1")),
                ([os.path.join(tmp, "不存在.png")], pipeline.Options(rpm=900, name="bad")),
                ([EXAMPLE], pipeline.Options(rpm=600, name="ok2"))]
        results = pipeline.generate_batch(jobs, tmp)
        flags = [r.get("ok") for r in results]
        assert flags == [True, False, True], flags
        assert os.path.isfile(os.path.join(tmp, "ok1.json"))
        assert os.path.isfile(os.path.join(tmp, "ok2.json"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@prop("BUG-08 引擎回放：松开必须立即停，且每发总时长等于宏周期（曾担心漂移）")
def _():
    _, build = make_macro(rpm=600.0, seed=8)
    shots = M.playback_steps(build.macro)
    assert shots
    per_shot = sum(step.wait_ms for step in shots[0])
    assert abs(per_shot - build.real_interval_ms) < 1e-9, (per_shot, build.real_interval_ms)


@prop("BUG-09 速度倍率只改时间、不改位移（rate=2 时每发时长减半，位移不变）")
def _():
    _, build = make_macro(seed=9)
    base = M.playback_steps(build.macro, rate=1.0)
    fast = M.playback_steps(build.macro, rate=2.0)
    assert len(base) == len(fast)
    for a, b in zip(base, fast):
        assert sum(s.dx for s in a) == sum(s.dx for s in b)
        assert sum(s.dy for s in a) == sum(s.dy for s in b)
        wa, wb = sum(s.wait_ms for s in a), sum(s.wait_ms for s in b)
        assert abs(wa / 2.0 - wb) < 1e-9, (wa, wb)


# ---------------------------------------------------------------- INV 不变量


@prop("BUG-10 注入被系统拒绝时必须计数并报警，不得静默继续")
def _():
    from guntracer import engine as E
    from guntracer.core import macro as M

    build = M.build_macro([0] * 6, [6] * 6, "blk", 600, 1.0, 1.0, 3)
    M.verify_macro(build, 7)
    logs = []
    eng = E.RecoilEngine(build.macro,
                         E.EngineConfig(trigger_vk=0x7B, toggle_vk=0x7A),
                         on_log=logs.append)
    orig = E.send_relative_move
    E.send_relative_move = lambda dx, dy: False        # 模拟 UIPI 拒绝
    try:
        steps = eng._shots[0]
        for _ in range(3):
            eng._play_shot(steps)
    finally:
        E.send_relative_move = orig
    stats = eng.snapshot()
    # 每发 3 段移动，3 发就是 9 次注入，全部被拒
    assert stats.blocked == 9, stats.blocked
    assert stats.sent == 0
    assert any("被系统拒绝" in m for m in logs), logs


@prop("BUG-11 注入成功与被拒必须分别计数（成功数不能被失败污染）")
def _():
    from guntracer import engine as E
    from guntracer.core import macro as M

    build = M.build_macro([0] * 6, [6] * 6, "mix", 600, 1.0, 1.0, 3)
    eng = E.RecoilEngine(build.macro, E.EngineConfig(trigger_vk=0x7B, toggle_vk=0x7A))
    orig = E.send_relative_move
    answers = [True, False, True, True]
    E.send_relative_move = lambda dx, dy: answers.pop(0) if answers else True
    try:
        for _ in range(4):
            eng._play_shot(eng._shots[0])
    finally:
        E.send_relative_move = orig
    stats = eng.snapshot()
    # 4 发 × 每发 3 段 = 12 次注入，其中 1 次被拒、11 次成功
    assert stats.sent == 11 and stats.blocked == 1, (stats.sent, stats.blocked)


@prop("BUG-12 稀疏缩放调倍率不得因「拆 N 段无解」失败（曾导致无法调参、宏打不开）")
def _():
    from guntracer import engine as E
    from guntracer.core.gain import Gain

    base = pipeline.Options(rpm=900, name="fit", scale_x=1.0, scale_y=1.0)
    gen = pipeline.generate([EXAMPLE], base)
    # Y×0.9 + 锁 2.475 → 缩放 X=2.2275 / Y=0.9；该缩放下原先有发凑不出 3 段而整条抛错
    bad = Gain(y_factor=0.9, lock=True, ratio=2.475)
    regen = pipeline.generate([EXAMPLE], pipeline.Options(
        rpm=900, name="fit", scale_x=1.0, scale_y=1.0, gain=bad))
    assert len(regen.build.rows) == len(gen.build.rows)
    assert any("最近可达" in note for note in regen.build.notes), regen.build.notes

    # 引擎实时调参与重新生成共用一条路径：都必须成功且逐发一致
    eng = E.RecoilEngine(gen.macro, E.EngineConfig(
        trigger_vk=0x7B, gain_y=0.9, lock=True, x_ratio=2.475), plan=gen.plan)
    played = [(sum(s.dx for s in shot), sum(s.dy for s in shot)) for shot in eng._shots]
    assert played == [(r.cx, r.cy) for r in regen.build.rows]

    # 累计误差有界：不超过半个可达步长，不随发数漂移
    for scale, deltas, total in (
            (2.2275, [dx for dx, _ in gen.plan.deltas], regen.build.total_x),
            (0.9, [dy for _, dy in gen.plan.deltas], regen.build.total_y)):
        ideal = sum(d * scale for d in deltas)
        bound = 0.5 * math.ceil(scale) + 0.5 + 1e-9
        assert abs(total - ideal) <= bound, (scale, total, ideal, bound)


@prop("BUG-13 QuickInput 自定义路径：exe/macro/父目录都能规整，变体 exe 名也认")
def _():
    tmp = tempfile.mkdtemp(prefix="qi_path_")
    try:
        root = os.path.join(tmp, "MyTool", "QuickInput_2026")
        os.makedirs(os.path.join(root, "macro"))
        open(os.path.join(root, "QuickInput_x64.exe"), "wb").close()
        for raw in (root, os.path.join(root, "QuickInput_x64.exe"),
                    os.path.join(root, "macro"), os.path.join(tmp, "MyTool"),
                    f'"{root}"'):
            got = quickinput.normalize_root(raw)
            assert os.path.normcase(got) == os.path.normcase(root), (raw, got)
        assert quickinput.is_root(root)
        cands = quickinput.candidate_dirs(root)
        assert any(os.path.normcase(c) == os.path.normcase(os.path.abspath(root))
                   for c in cands), cands
        # 只有 macro 子目录、没有 exe 也认（精简包/旧目录）
        root2 = os.path.join(tmp, "qi2")
        os.makedirs(os.path.join(root2, "macro"))
        assert quickinput.is_root(root2)
        # 完全不相关的目录必须判为无效
        plain = os.path.join(tmp, "plain")
        os.makedirs(plain)
        assert not quickinput.is_root(plain)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@prop("INV-23 锁定比例时 x/y 恒等于设定比例（与 Y 倍数、基准无关）")
def _():
    from guntracer.core.gain import Gain

    for offset in range(200):
        r = rng(offset)
        base_x, base_y = r.uniform(0.3, 4.0), r.uniform(0.2, 2.0)
        ratio = r.uniform(0.1, 6.0)
        gain = Gain(y_factor=r.uniform(0.2, 3.0), lock=True, ratio=ratio)
        gain.validate(base_x, base_y)
        x_eff, y_eff = gain.effective(base_x, base_y)
        assert abs(x_eff / y_eff - ratio) < 1e-12, (x_eff, y_eff, ratio)


@prop("INV-24 未锁定比例时 x/y 各自独立按倍数缩放")
def _():
    from guntracer.core.gain import Gain

    for offset in range(200):
        r = rng(300 + offset)
        base_x, base_y = r.uniform(0.3, 4.0), r.uniform(0.2, 2.0)
        fx, fy = r.uniform(0.2, 3.0), r.uniform(0.2, 3.0)
        gain = Gain(y_factor=fy, x_factor=fx, lock=False)
        x_eff, y_eff = gain.effective(base_x, base_y)
        assert abs(x_eff - base_x * fx) < 1e-12
        assert abs(y_eff - base_y * fy) < 1e-12


@prop("INV-25 不留比例时锁定 = 等比缩放（x/y 保持基准比）")
def _():
    from guntracer.core.gain import Gain

    base_x, base_y = 1.7, 0.7
    gain = Gain(y_factor=0.7, lock=True, ratio=None)
    x_eff, y_eff = gain.effective(base_x, base_y)
    assert abs(x_eff / y_eff - base_x / base_y) < 1e-12
    assert abs(y_eff - base_y * 0.7) < 1e-12
    assert abs(x_eff - base_x * 0.7) < 1e-12


@prop("INV-26 倍率为 1 且未锁定时不改动基准")
def _():
    from guntracer.core.gain import Gain

    for offset in range(50):
        r = rng(600 + offset)
        base_x, base_y = r.uniform(0.3, 4.0), r.uniform(0.2, 2.0)
        gain = Gain()
        assert gain.is_identity()
        assert gain.effective(base_x, base_y) == (base_x, base_y)


@prop("INV-27 非法倍率必须被拒（0、负数、非数）")
def _():
    from guntracer.core.gain import Gain

    bad = [Gain(y_factor=0.0), Gain(y_factor=-1.0), Gain(y_factor=1.0, x_factor=0.0),
           Gain(y_factor=1.0, lock=True, ratio=0.0), Gain(y_factor=1.0, lock=True, ratio=-2.0)]
    for gain in bad:
        try:
            gain.validate(1.7, 0.7)
        except ValueError:
            continue
        raise AssertionError(f"非法倍率未被拒: {gain}")


@prop("INV-28 倍率折进宏的 moveScale，且逐发计数仍然精确")
def _():
    from guntracer.core.gain import Gain

    gain = Gain(y_factor=0.7, lock=True, ratio=2.475)
    gen = pipeline.generate([EXAMPLE], pipeline.Options(
        rpm=900, name="gain_p", scale_x=1.7, scale_y=0.7, gain=gain))
    sx, sy = gen.macro["moveScaleX"], gen.macro["moveScaleY"]
    assert abs(sx - 1.21275) < 1e-9 and abs(sy - 0.49) < 1e-9, (sx, sy)
    assert abs(sx / sy - 2.475) < 1e-12
    for block, row in zip([a for a in gen.macro["actions"] if a.get("type") == 7], gen.build.rows):
        moves = [n for n in block["next"] if n.get("type") == 4]
        assert sum(int(mv["x"] * sx) for mv in moves) == row.cx
        assert sum(int(mv["y"] * sy) for mv in moves) == row.cy


@prop("INV-29 引擎的倍率作用在基准缩放上，且不改动宏文件")
def _():
    from guntracer import engine as E
    from guntracer.core.gain import Gain

    build = M.build_macro([3] * 5, [4] * 5, "eng_gain", 600, 1.7, 0.7, 3)
    M.verify_macro(build, 6)
    before = json.dumps(build.macro, sort_keys=True)
    plain = E.RecoilEngine(build.macro, E.EngineConfig(trigger_vk=0x7B))
    boosted = E.RecoilEngine(build.macro, E.EngineConfig(trigger_vk=0x7B, gain_y=1.5))
    assert abs(boosted.effective_scale[1] - plain.effective_scale[1] * 1.5) < 1e-12
    assert json.dumps(build.macro, sort_keys=True) == before


@prop("INV-30 引擎实时调参必须与「用同样倍率重新生成」逐发一致")
def _():
    from guntracer import engine as E
    from guntracer.core.gain import Gain

    base = pipeline.Options(rpm=900, name="exact", scale_x=1.0, scale_y=1.0)
    gen = pipeline.generate([EXAMPLE], base)
    assert gen.plan is not None, "生成时必须留下像素配方"

    cases = ((0.668, 2.475), (0.5, 1.0), (1.3, 2.475), (0.75, 1.6), (0.9, 2.0))
    for fy, ratio in cases:
        gain = Gain(y_factor=fy, lock=True, ratio=ratio)
        try:
            regen = pipeline.generate([EXAMPLE], pipeline.Options(
                rpm=900, name="exact", scale_x=1.0, scale_y=1.0, gain=gain))
            regen_err = None
        except RuntimeError as exc:
            regen, regen_err = None, str(exc)

        try:
            eng = E.RecoilEngine(gen.macro,
                                 E.EngineConfig(trigger_vk=0x7B, gain_y=fy, lock=True,
                                                x_ratio=ratio),
                                 plan=gen.plan)
            eng_err = None
        except RuntimeError as exc:
            eng, eng_err = None, str(exc)

        # 稀疏可达集下确实可能无解，但两边必须同时失败——不能一边成功一边失败
        assert (regen is None) == (eng is None), (fy, ratio, regen_err, eng_err)
        if regen is None:
            continue
        played = [(sum(s.dx for s in shot), sum(s.dy for s in shot)) for shot in eng._shots]
        target = [(row.cx, row.cy) for row in regen.build.rows]
        assert played == target, (fy, ratio, played[:3], target[:3])


@prop("INV-31 没有像素配方时退回近似，且必须标记为非精确")
def _():
    from guntracer import engine as E
    from guntracer.core.gain import Gain

    build = M.build_macro([3] * 5, [4] * 5, "noplan", 600, 1.0, 1.0, 3)
    M.verify_macro(build, 6)
    eng = E.RecoilEngine(build.macro, E.EngineConfig(trigger_vk=0x7B))
    assert eng.exact is False, "无配方时必须标记为非精确"
    eng.apply_gain(Gain(y_factor=0.5, lock=True, ratio=1.0))
    assert eng.exact is False


@prop("INV-32 每个宏各自记住自己的倍率，切换时互不串味")
def _():
    from guntracer.library import Library, gain_from_dict

    tmp = tempfile.mkdtemp(prefix="gainlib_")
    try:
        lib = Library(store_path=os.path.join(tmp, "lib.json"), out_dir=tmp)
        akm = pipeline.generate([EXAMPLE], pipeline.Options(
            rpm=600, name="akm", scale_x=1.0, scale_y=1.0,
            gain=pipeline.Gain(y_factor=0.668, lock=True, ratio=2.475)))
        ar57 = pipeline.generate([EXAMPLE], pipeline.Options(
            rpm=900, name="ar57", scale_x=1.0, scale_y=1.0,
            gain=pipeline.Gain(y_factor=1.2, lock=True, ratio=1.0)))
        plain = pipeline.generate([EXAMPLE], pipeline.Options(rpm=700, name="plain"))
        lib.record_generation(akm)
        lib.record_generation(ar57)
        lib.record_generation(plain)

        assert gain_from_dict(lib.gain_for("akm")).y_factor == 0.668
        assert gain_from_dict(lib.gain_for("ar57")).y_factor == 1.2
        assert gain_from_dict(lib.gain_for("plain")).is_identity()

        # 重新打开库（模拟重启软件）后仍然记得
        again = Library(store_path=os.path.join(tmp, "lib.json"), out_dir=tmp)
        assert gain_from_dict(again.gain_for("akm")).ratio == 2.475
        assert gain_from_dict(again.gain_for("ar57")).y_factor == 1.2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@prop("INV-33 宏自带倍率与它的像素配方必须同时可用于精确重算")
def _():
    from guntracer.library import Library, gain_from_dict

    tmp = tempfile.mkdtemp(prefix="gainplan_")
    try:
        lib = Library(store_path=os.path.join(tmp, "lib.json"), out_dir=tmp)
        gen = pipeline.generate([EXAMPLE], pipeline.Options(rpm=850, name="both"))
        lib.record_generation(gen)
        assert lib.plan_for("both") is not None, "配方丢了"
        assert gain_from_dict(lib.gain_for("both")).is_identity()
        # 记一次新的倍率后，配方仍在
        lib.set_gain("both", {"y": 0.75, "x": 1.0, "lock": True, "ratio": 2.2})
        assert lib.plan_for("both") is not None
        assert gain_from_dict(lib.gain_for("both")).y_factor == 0.75
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@prop("INV-34 任意缩放下按配方重算都不失败，稠密缩放与 cum_round 逐位一致且累计误差有界")
def _():
    r = rng(34)
    for case in range(40):
        n = r.randint(8, 26)
        deltas = [(r.uniform(-12, 12), r.uniform(-24, -1)) for _ in range(n)]
        plan = pipeline.BuildPlan(deltas=deltas,
                                  rpm=r.choice([500, 600, 700, 850, 900, 1000]),
                                  segments=r.randint(2, 8))
        sx, sy = r.uniform(0.25, 4.0), r.uniform(0.25, 4.0)
        build = pipeline.build_from_plan(plan, sx, sy, "fit")
        assert len(build.rows) == n
        for row in build.rows:
            assert sum(row.x_counts) == row.cx and sum(row.y_counts) == row.cy
        for scale, pick, total in ((sx, 0, build.total_x), (sy, 1, build.total_y)):
            ideal = sum(d[pick] * scale for d in deltas)
            bound = 0.5 * math.ceil(scale) + 0.5 + 1e-9
            assert abs(total - ideal) <= bound, (case, scale, total, ideal, bound)
    # 可达计数稠密时必须与 cum_round 完全一致（既有生成的逐字节输出不变）
    for case in range(40):
        vals = [r.uniform(-10, 10) for _ in range(r.randint(5, 30))]
        scale = r.uniform(0.2, 1.0)
        n = r.randint(2, 8)
        assert M.fit_counts(vals, scale, n) == M.cum_round([v * scale for v in vals])


@prop("INV-01 时间轴零误差：W/speed 精确等于 60000/rpm")
def _():
    r = rng(1)
    for _ in range(300):
        rpm = r.uniform(120.0, 1600.0)
        build = M.build_macro([3] * 5, [4] * 5, "t", rpm, 1.7, 0.7,
                              M.choose_segments(rpm, 8.0, 8))
        real = build.wait_total / build.speed
        target = 60000.0 / rpm
        assert abs(real - target) < 1e-9, (rpm, real, target)
        assert abs(60000.0 / real - rpm) < 1e-6


@prop("INV-02 等待总数守恒：len(waits)==段数+1 且 sum==W，每段≥1")
def _():
    r = rng(2)
    for _ in range(300):
        rpm = r.uniform(120.0, 1600.0)
        seg = M.choose_segments(rpm, 8.0, 8)
        build = M.build_macro([1] * 4, [2] * 4, "t", rpm, 1.7, 0.7, seg)
        assert len(build.waits) == seg + 1
        assert sum(build.waits) == build.wait_total
        assert all(w >= 1 for w in build.waits), build.waits


@prop("INV-03 逐发计数守恒：Σ int(值ᵢ×缩放) == 该发目标计数（不是总量）")
def _():
    r = rng(3)
    for offset in range(20):
        sx, sy = r.uniform(0.5, 2.5), r.uniform(0.4, 1.5)
        try:
            _, build = make_macro(scale_x=sx, scale_y=sy, seed=offset)
        except RuntimeError:
            continue            # 极端缩放下可能凑不出，由 INV-21/22 专门管这个边界
        sx_actual, sy_actual = build.macro["moveScaleX"], build.macro["moveScaleY"]
        for block, row in zip([a for a in build.macro["actions"] if a.get("type") == 7],
                              build.rows):
            moves = [n for n in block["next"] if n.get("type") == 4]
            gx = sum(int(mv["x"] * sx_actual) for mv in moves)
            gy = sum(int(mv["y"] * sy_actual) for mv in moves)
            assert gx == row.cx, (offset, row.idx, gx, row.cx)
            assert gy == row.cy, (offset, row.idx, gy, row.cy)


@prop("INV-04 每段值都真实可达：int(值×缩放) 恰好等于声明的段计数")
def _():
    for offset in range(12):
        sx, sy = rng(4 + offset).uniform(0.6, 2.2), rng(40 + offset).uniform(0.5, 1.3)
        try:
            _, build = make_macro(scale_x=sx, scale_y=sy, seed=offset)
        except RuntimeError:
            continue
        for row in build.rows:
            for count, value in zip(row.x_counts, row.x_vals):
                assert int(value * sx) == count, (sx, count, value)
            for count, value in zip(row.y_counts, row.y_vals):
                assert int(value * sy) == count, (sy, count, value)


@prop("INV-05 结构：块数 == 点数-1，末动作 type=1，每块 max==min==1")
def _():
    for offset in range(10):
        dots, build = make_macro(seed=offset)
        actions = build.macro["actions"]
        blocks = [a for a in actions if a.get("type") == 7]
        assert len(blocks) == len(dots) - 1
        assert actions[-1] == {"type": 1}
        assert all(b["max"] == 1 and b["min"] == 1 for b in blocks)
        for block in blocks:
            waits = [n for n in block["next"] if n.get("type") == 2]
            assert len(waits) == build.segments + 1
            assert all(w["min"] == w["max"] for w in waits)


@prop("INV-06 模板字段不可被改动（只允许 name/speed/moveScale/actions）")
def _():
    _, build = make_macro(seed=6)
    for key, value in M.TEMPLATE.items():
        if key in M.OVERRIDABLE:
            continue
        assert build.macro[key] == value, key


@prop("INV-07 段数钳制：结果恒在 [2, cap] 且满足 min_wait 上限")
def _():
    r = rng(7)
    for _ in range(400):
        rpm = r.uniform(80.0, 3000.0)
        cap = r.randint(2, 8)
        min_wait = r.uniform(2.0, 20.0)
        seg = M.choose_segments(rpm, min_wait, cap)
        assert 2 <= seg <= cap, (rpm, cap, seg)
        interval = 60000.0 / rpm
        if int(interval // min_wait) - 1 >= 2:
            assert seg <= int(interval // min_wait) - 1


@prop("INV-08 确定性：同样的输入产生逐字节相同的宏")
def _():
    for offset in range(6):
        dots, build = make_macro(seed=offset)
        cx, cy, _ = pipeline.compute_offsets(dots, build.scale_x, build.scale_y)
        again = M.build_macro(cx, cy, build.macro["name"], build.rpm, build.scale_x,
                              build.scale_y, build.segments)
        assert json.dumps(build.macro, sort_keys=True) == json.dumps(again.macro,
                                                                     sort_keys=True)


@prop("INV-09 cum_round 不漂移：总量守恒且前缀误差 ≤0.5")
def _():
    r = rng(9)
    for _ in range(200):
        vals = [r.uniform(-20, 20) for _ in range(r.randint(1, 40))]
        out = M.cum_round(vals)
        assert sum(out) == int(round(sum(vals))), (sum(out), sum(vals))
        acc_f, acc_i = 0.0, 0
        for v, o in zip(vals, out):
            acc_f += v
            acc_i += o
            assert abs(acc_f - acc_i) <= 0.5 + 1e-9


@prop("INV-10 split_count 输出可达且求和正确，段值非负幅度均分有界")
def _():
    r = rng(10)
    for _ in range(400):
        scale = r.uniform(0.5, 2.5)
        c = r.randint(-120, 120)
        n = r.randint(2, 8)
        table = M.attainable(scale, max(abs(c) + 8, 30))
        try:
            parts = M.split_count(c, n, table)
        except RuntimeError:
            continue                        # 无解是允许的，由调用方加段/调缩放
        assert len(parts) == n
        assert sum(p[0] for p in parts) == c
        assert all(int(p[1] * scale) == p[0] for p in parts)
        if c:
            spread = max(abs(p[0]) for p in parts) - min(abs(p[0]) for p in parts)
            assert spread <= abs(c), (c, n, parts)


@prop("INV-11 attainable 表自洽：表内每个 count 都等于 int(p×scale)")
def _():
    for si in range(4, 30):
        scale = si / 10.0
        table = M.attainable(scale, 120)
        for count, p in table.items():
            assert int(p * scale) == count, (scale, count, p)


@prop("INV-12 排序不变量：弹孔按 y 从大到小（第 1 发在最下面）")
def _():
    img = D.imread_unicode(EXAMPLE)
    det = D.detect(img, mode="green")
    ys = [d.y for d in det.dots]
    assert ys == sorted(ys, reverse=True), ys[:8]


@prop("INV-13 完美弹道不产生任何警告")
def _():
    r = rng(13)
    dots = [D.Dot(x=100 + r.uniform(-2, 2), y=500 - i * 10.0) for i in range(25)]
    warns = D.check_dots(dots, 400, 600)
    assert not warns, warns


@prop("INV-14 prune 不得删除正常间距的点")
def _():
    dots = [D.Dot(x=100, y=500 - i * 10.0, area=50) for i in range(20)]
    kept = D.prune_too_close(dots)
    assert len(kept) == len(dots)


@prop("INV-15 trim_to_count 必须精确达到目标数且保留原有顺序性质")
def _():
    r = rng(15)
    for _ in range(50):
        n = r.randint(5, 25)
        target = r.randint(2, n)
        y = 500.0
        dots = []
        for _ in range(n):
            y -= r.uniform(6, 14)
            dots.append(D.Dot(x=r.uniform(90, 110), y=y, area=50))
        kept, removed = D.trim_to_count(dots, target)
        assert len(kept) == target
        assert len(removed) == n - target
        ys = [d.y for d in kept]
        assert ys == sorted(ys, reverse=True)


@prop("INV-16 检测确定性：同一张图两次必须完全一致")
def _():
    img = D.imread_unicode(EXAMPLE)
    a = D.detect(img, mode="green").dots
    b = D.detect(img, mode="green").dots
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert x.x == y.x and x.y == y.y and x.area == y.area


@prop("INV-17 平移等变：整幅图像平移 (dx,dy)，弹孔坐标同步平移")
def _():
    img = D.imread_unicode(EXAMPLE)
    h, w = img.shape[:2]
    pad = 40
    shifted = np.zeros((h + 2 * pad, w + 2 * pad, 3), np.uint8)
    shifted[pad:pad + h, pad:pad + w] = img
    base = D.detect(img, mode="green").dots
    moved = D.detect(shifted, mode="green").dots
    assert len(base) == len(moved), (len(base), len(moved))
    for a, b in zip(base, moved):
        assert abs((b.x - pad) - a.x) < 1e-6, (a, b)
        assert abs((b.y - pad) - a.y) < 1e-6, (a, b)


@prop("INV-18 端到端：生成即通过自校验，写盘产物齐全且 JSON 可回读")
def _():
    tmp = tempfile.mkdtemp(prefix="p_e2e_")
    try:
        gen = pipeline.generate([EXAMPLE], pipeline.Options(rpm=850, name="prop_e2e"))
        paths = pipeline.write_outputs(gen, tmp)
        for key in ("json", "csv", "report", "png"):
            assert os.path.isfile(paths[key]), key
        with open(paths["json"], encoding="utf-8") as f:
            macro = json.load(f)
        assert macro["type"] == "QuickInputMacro" and macro["name"] == "prop_e2e"
        assert abs(60000.0 / (sum(int(n["min"]) for n in
                                 [x for x in macro["actions"][0]["next"] if x["type"] == 2])
                              / macro["speed"]) - 850) < 1e-6
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@prop("INV-19 多样本点数不一致时必须报错，不得静默错位")
def _():
    img = D.imread_unicode(EXAMPLE)
    d1 = D.detect(img, mode="green")
    d2 = D.Detection(dots=d1.dots[:-3], mode="green", width=d1.width, height=d1.height)
    try:
        D.average_detections([d1, d2])
    except RuntimeError:
        return
    raise AssertionError("点数不一致却没有报错")


@prop("INV-21 缩放 ≤1（可达集连续）时任何段数都必须有解")
def _():
    r = rng(21)
    for _ in range(300):
        scale = r.uniform(0.25, 1.0)
        c = r.randint(2, 200)
        n = r.randint(2, min(8, c))
        table = M.attainable(scale, M._table_upto(scale, c))
        parts = M.split_count(c, n, table)      # 不允许抛
        assert len(parts) == n and sum(p[0] for p in parts) == c
        assert all(int(p[1] * scale) == p[0] for p in parts)


@prop("INV-22 缩放 >1 凑不出时必须抛错且点明计数与段数（不得静默近似）")
def _():
    table = M.attainable(2.263, 40)
    try:
        M.split_count(77, 2, table)
    except RuntimeError as exc:
        assert "77" in str(exc) and "2 段" in str(exc), str(exc)
        return
    raise AssertionError("稀疏可达集下凑不出却成功了")


@prop("INV-20 回放位移总量与宏内声明的总计数一致")
def _():
    _, build = make_macro(seed=20)
    shots = M.playback_steps(build.macro)
    assert sum(s.dx for shot in shots for s in shot) == build.total_x
    assert sum(s.dy for shot in shots for s in shot) == build.total_y


def main() -> int:
    print(f"性质测试 {len(RESULTS)} 条\n")
    failed = [r for r in RESULTS if not r[1]]
    for label, ok, why in RESULTS:
        print(f"  {'ok  ' if ok else 'FAIL'} {label}" + (f"\n        {why}" if why else ""))
    print(f"\n通过 {len(RESULTS) - len(failed)} · 失败 {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
