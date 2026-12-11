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
