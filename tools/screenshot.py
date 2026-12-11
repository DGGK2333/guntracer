# -*- coding: utf-8 -*-
"""生成 README 用的界面截图（需要真实桌面会话）。

用法：python tools/screenshot.py [输出目录]
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guntracer import config as paths
from guntracer.config import Config
from guntracer.core import pipeline

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(HERE, "examples")

CASES = (("ar57.png", 900, "ar57_900"),
         ("akm.png", 600, "akm_600"),
         ("G3.png", 533, "G3_533"))


def seed_library(out_dir: str) -> None:
    """把示例宏生成进默认工程目录，截图里的宏库才有内容。"""
    from guntracer.library import Library

    lib = Library(out_dir=out_dir)
    for image, rpm, name in CASES:
        gen = pipeline.generate([os.path.join(EXAMPLES, image)],
                                pipeline.Options(rpm=rpm, name=name))
        pipeline.write_outputs(gen, out_dir)
        lib.record_generation(gen)
        print(f"  生成 {name}")


def grab(app, path: str) -> None:
    from PIL import ImageGrab

    app.update_idletasks()
    app.update()
    time.sleep(0.45)
    app.update()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path)
    print(f"  {path}  {img.size}")


def main() -> int:
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "docs", "screens")

    cfg = Config.load()
    cfg.out_dir = paths.macros_dir()
    cfg.save()
    seed_library(cfg.out_dir)

    from guntracer.ui.app import App

    app = App(cfg)
    app.geometry("1280x880+60+40")
    app.attributes("-topmost", True)
    app.update()
    time.sleep(0.4)

    try:
        app.notebook.select(app.tab_make)
        make = app.tab_make
        make.samples = [os.path.join(EXAMPLES, "ar57.png")]
        make._refresh_sample_list()
        make.var_rpm.set("900")
        make._run_detect()
        make.var_name.set("ar57_900")
        app.update()
        grab(app, os.path.join(out_dir, "01-制作宏.png"))

        app.notebook.select(app.tab_library)
        lib_tab = app.tab_library
        lib_tab.refresh()
        if lib_tab._records:
            lib_tab.tree.selection_set(lib_tab._records[0].name)
            lib_tab._on_select()
        app.update()
        grab(app, os.path.join(out_dir, "02-宏库.png"))

        app.notebook.select(app.tab_engine)
        eng_tab = app.tab_engine
        eng_tab.refresh()
        if eng_tab._names:
            eng_tab.var_macro.set("ar57_900")
            eng_tab._on_macro_change()
        app.update()
        grab(app, os.path.join(out_dir, "03-实弹引擎.png"))

        app.notebook.select(app.tab_settings)
        app.tab_settings.refresh()
        app.update()
        grab(app, os.path.join(out_dir, "04-设置.png"))
    finally:
        try:
            app.attributes("-topmost", False)
        except Exception:  # noqa: BLE001
            pass
        app.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
