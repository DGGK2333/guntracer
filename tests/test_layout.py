# -*- coding: utf-8 -*-
"""版式验收：不许控件跑出父容器、不许关键区域塌陷，最小窗口尺寸下也要成立。

逐 tab 单独映射后丈量：``winfo_x`` 是相对父容器的，所以 x+w 超过父宽就是溢出。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAILS = []
CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def walk(widget, out, depth=0):
    out.append(widget)
    for child in widget.winfo_children():
        walk(child, out, depth + 1)
    return out


def audit_overflow(tab, label):
    problems = []
    for widget in walk(tab, []):
        if not widget.winfo_ismapped():
            continue
        manager = widget.winfo_manager()
        if manager not in ("grid", "pack"):
            continue
        parent = widget.master
        if parent is None or not parent.winfo_ismapped():
            continue
        if parent.winfo_width() <= 1:
            continue
        right = widget.winfo_x() + widget.winfo_width()
        bottom = widget.winfo_y() + widget.winfo_height()
        if right > parent.winfo_width() + 4:
            problems.append(f"{widget.winfo_class()} 右溢出 {right}>{parent.winfo_width()}")
        if bottom > parent.winfo_height() + 4 and parent is tab:
            problems.append(f"{widget.winfo_class()} 下溢出 {bottom}>{parent.winfo_height()}")
    check(not problems, f"{label} 无溢出" + ("" if not problems else f"（{problems[:3]}）"))


def audit_grid_collisions(tab, label):
    """同一容器里不得有两个控件抢同一个单元格。

    BUG 回归：`Card.add_row_pair` 曾经没加 `in_=holder`，所有两列行都 grid 到 Card 的
    row=0，正好压在射速那一格上——射速输入框被盖住，怎么改都还是默认 700。
    """
    from guntracer.ui.widgets import Card

    problems = []
    for widget in walk(tab, []):
        if not isinstance(widget, Card):
            continue
        cells = {}
        for child in widget.winfo_children():
            info = child.grid_info()
            if not info:
                continue
            key = (str(info.get("in", "")), int(info["row"]), int(info["column"]))
            if key in cells:
                problems.append(f"{widget.cget('text').strip()} 单元格冲突 row={key[1]} "
                                f"col={key[2]}: {cells[key]} 与 {child.winfo_class()}")
            cells[key] = child.winfo_class()
    check(not problems, f"{label} 字段无重叠" + ("" if not problems else f"（{problems[:3]}）"))


def audit_rpm_entry(app, label):
    """射速必须能通过真实键入改掉（端到端，不只改变量）。"""
    app.notebook.select(app.tab_make)
    app.update()
    make = app.tab_make
    target = str(make.var_rpm)
    entries = [w for w in walk(make, [])
               if w.winfo_class() == "TEntry" and str(w.cget("textvariable")) == target]
    if not check(len(entries) >= 1, f"{label} 找得到射速输入框（{len(entries)} 个）"):
        return
    entry = entries[0]
    entry.focus_set()
    app.update()
    entry.select_range(0, "end")
    entry.delete(0, "end")
    for ch in "875":
        entry.insert("end", ch)
        app.update()
    check(make.var_rpm.get() == "875", f"{label} 键入后射速变量为 875（实为 {make.var_rpm.get()!r}）")
    check(abs(make._build_options().rpm - 875.0) < 1e-9,
          f"{label} 生成参数取到 875（实为 {make._build_options().rpm}）")


def audit_gain_lock(app, label):
    """锁定比例后：X 倍率置灰、改 Y 时 X 自动跟着变、比例进入生成参数。"""
    app.notebook.select(app.tab_make)
    app.update()
    make = app.tab_make
    make.var_gain_y.set("0.7")
    make.var_lock.set(True)
    make._on_lock_toggle()
    app.update()
    check(make.var_ratio.get().strip() != "", f"{label} 勾选后自动填上基准比")
    make.var_ratio.set("2.475")
    app.update()
    gain = make._build_options().gain
    x_eff, y_eff = gain.effective(1.7, 0.7)
    check(abs(x_eff / y_eff - 2.475) < 1e-9, f"{label} X/Y 精确等于 2.475（实为 {x_eff / y_eff:.6g}）")
    check(bool(make._x_gain_widgets) and str(make._x_gain_widgets[0].cget("state")) == "disabled",
          f"{label} X 倍率框被置灰")
    shown = float(make.var_gain_x.get())
    make.var_gain_y.set("1.4")          # 只改 Y
    app.update()
    check(abs(float(make.var_gain_x.get()) - shown * 2) < 1e-3,
          f"{label} 只改 Y 时 X 自动跟随（{shown} -> {make.var_gain_x.get()}）")
    make.var_lock.set(False)
    make._sync_gain_locked()
    app.update()
    check(str(make._x_gain_widgets[0].cget("state")) == "normal", f"{label} 取消锁定后 X 可编辑")


def audit_gain_visible(app, label):
    """X/Y 倍率输入框必须无需滚动就在可视区内（曾被挤到窗口外，用户找不到）。"""
    import tkinter as tk

    import ttkbootstrap as ttk

    app.notebook.select(app.tab_make)
    app.update()
    app.update_idletasks()
    make = app.tab_make
    bottom = app.winfo_rooty() + app.winfo_height()
    for name, var in (("Y 倍率", make.var_gain_y), ("X 倍率", make.var_gain_x)):
        hits = [w for w in walk(make, [])
                if isinstance(w, ttk.Entry) and str(w.cget("textvariable")) == str(var)]
        if not check(len(hits) >= 1, f"{label} 存在{name}输入框"):
            continue
        widget = hits[0]
        visible = widget.winfo_ismapped() and widget.winfo_rooty() + widget.winfo_height() <= bottom
        check(visible, f"{label} {name} 无需滚动即可见（y={widget.winfo_rooty()} 底={bottom}）")
    for name, var in (("射速", make.var_rpm), ("比例", make.var_ratio)):
        hits = [w for w in walk(make, [])
                if isinstance(w, ttk.Entry) and str(w.cget("textvariable")) == str(var)]
        if not hits:
            continue
        w = hits[0]
        check(w.winfo_ismapped() and w.winfo_rooty() + w.winfo_height() <= bottom,
              f"{label} {name} 无需滚动即可见")
    # 生成按钮常驻底栏
    for text in ("生成并上机", "生成并保存"):
        btn = next((b for b in walk(make, [])
                    if b.winfo_class() == "TButton" and str(b.cget("text")) == text), None)
        if check(btn is not None, f"{label} 有「{text}」按钮"):
            check(btn.winfo_rooty() + btn.winfo_height() <= bottom,
                  f"{label}「{text}」在可视区内")


def main() -> int:
    from guntracer.config import Config
    from guntracer.ui.app import App
    import tempfile
    import shutil

    tmp = tempfile.mkdtemp(prefix="gt_lay_")
    qi = os.path.join(tmp, "qi")
    os.makedirs(os.path.join(qi, "macro"), exist_ok=True)
    open(os.path.join(qi, "QuickInput.exe"), "wb").close()
    cfg = Config(out_dir=os.path.join(tmp, "out"), quickinput_dir=qi)

    app = None
    try:
        app = App(cfg)
        for geometry in ("1280x880", "1080x720"):
            app.geometry(geometry)
            app.update()
            w, h = app.winfo_width(), app.winfo_height()
            check(w >= 1000 and h >= 650, f"{geometry}: 窗口实际 {w}x{h}")

            for label, tab in (("制作", app.tab_make), ("宏库", app.tab_library),
                               ("引擎", app.tab_engine), ("设置", app.tab_settings)):
                app.notebook.select(tab)
                app.update()
                audit_overflow(tab, f"{geometry}/{label}")
                audit_grid_collisions(tab, f"{geometry}/{label}")

        audit_rpm_entry(app, "射速键入")
        audit_gain_lock(app, "比例锁定")
        for geometry_ in ("1280x880", "1080x720"):
            app.geometry(geometry_)
            app.update()
            audit_gain_visible(app, geometry_)

        # 关键区域尺寸
        app.geometry("1080x720")
        app.notebook.select(app.tab_make)
        app.update()
        make = app.tab_make
        check(make.canvas.winfo_width() >= 300 and make.canvas.winfo_height() >= 300,
              f"画布尺寸 {make.canvas.winfo_width()}x{make.canvas.winfo_height()}")
        check(make.warn_text.winfo_height() >= 40, "警告区高度足够")

        # 示例图渲染后画布仍要占满
        img = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "examples", "ar57.png")
        make.samples = [img]
        make._refresh_sample_list()
        make.var_rpm.set("900")
        make._run_detect()
        app.update()
        check(make.canvas.winfo_width() >= 300, "加载图片后画布未塌陷")
        check(make.detection is not None and len(make.detection.dots) == 30,
              "版式测试环境下检测正常")

        # 宏库页：列表与报告区都要有高度
        app.notebook.select(app.tab_library)
        app.update()
        check(app.tab_library.tree.winfo_height() >= 200, "宏库列表高度足够")
        check(app.tab_library.report_text.winfo_height() >= 60, "报告区高度足够")

        # 引擎页：启动按钮必须存在且可用
        app.notebook.select(app.tab_engine)
        app.update()
        check(app.tab_engine.btn_start.winfo_ismapped(), "启动按钮已显示")
        check(str(app.tab_engine.btn_start.cget("state")) != "disabled", "启动按钮可用")

        # 设置页：候选框要自动填上探测结果
        app.notebook.select(app.tab_settings)
        app.tab_settings.refresh()
        app.update()
        check(len(app.tab_settings.cand_box.cget("values")) >= 1, "QuickInput 候选目录已探测到")
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        FAILS.append("异常")
    finally:
        try:
            if app is not None:
                app.destroy()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n断言 {CHECKS} · 失败 {len(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
