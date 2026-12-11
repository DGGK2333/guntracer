# -*- coding: utf-8 -*-
"""独立性测试：机器上**完全没有 QuickInput** 时，整套流程必须照常工作。

做法是把 quickinput 的所有探测函数打成「永远找不到」，然后跑
生成 → 宏库 → 引擎上机 → 回放，任何一步要求 QuickInput 存在都算失败。

这对应产品要求：本工具是独立软件，QuickInput 兼容只是可选的附加值。
"""

import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(HERE, "examples", "ar57.png")

FAILS = []
CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def main() -> int:
    from guntracer import config as paths_mod
    from guntracer import engine as engine_mod
    from guntracer import quickinput
    from guntracer.config import Config
    from guntracer.core import store

    # 把 QuickInput「彻底卸载」：所有探测一律失败
    quickinput.candidate_dirs = lambda hint="": []
    quickinput.is_root = lambda path: False
    quickinput.is_running = lambda: False
    quickinput.launch = lambda root: False

    tmp = tempfile.mkdtemp(prefix="standalone_")
    out_dir = os.path.join(tmp, "macros")
    cfg = Config(out_dir=out_dir, quickinput_dir="")

    # ---------- 1 格式层不依赖宿主 ----------
    print("\n[1] 宏格式层")
    from guntracer.core import pipeline

    gen = pipeline.generate([EXAMPLE], pipeline.Options(rpm=900, name="solo"))
    written = pipeline.write_outputs(gen, out_dir)
    check(os.path.isfile(written["json"]), "宏文件写盘成功")
    check(store.is_macro(store.load_macro(written["json"])), "格式自校验通过（不认识任何宿主）")
    macros = store.list_macros(out_dir)
    check(len(macros) == 1 and macros[0].valid and macros[0].name == "solo",
          f"宏目录可独立枚举: {[m.name for m in macros]}")
    check(os.path.isfile(os.path.join(out_dir, "solo_report.md")), "报告独立产出")

    # ---------- 2 引擎不需要 QuickInput ----------
    print("\n[2] 内置引擎")
    macro = store.load_macro(written["json"])
    ecfg = engine_mod.EngineConfig(trigger_vk=0x7B, toggle_vk=0x7A)   # F12/F11
    rec = engine_mod.RecoilEngine(macro, ecfg)
    check(len(rec._shots) == gen.build.rows.__len__(), "回放步骤由宏本身决定")
    check(abs(rec._stats.target_rpm - 900) < 1.0, f"目标射速 {rec._stats.target_rpm:.1f}")
    stats = rec.benchmark(6)      # 真注入位移
    check(stats.get("mean_ms", 0) > 0, f"实跑时间轴 {stats.get('mean_ms', 0):.2f}ms/发")

    # ---------- 3 界面在无 QuickInput 下可用 ----------
    print("\n[3] 界面")
    from guntracer.ui.app import App

    app = App(cfg)
    try:
        app.update()
        check(app.qi_root == "", "qi_root 为空是正常状态")
        status = app.dot_quickinput._var.get()
        check("独立" in status, f"状态栏显示独立模式: {status!r}")

        app.notebook.select(app.tab_make)
        make = app.tab_make
        make.samples = [EXAMPLE]
        make._refresh_sample_list()
        make.var_rpm.set("850")
        make._run_detect()
        make.var_name.set("solo_ui")
        make._generate(False)
        app.update()
        check(os.path.isfile(os.path.join(out_dir, "solo_ui.json")), "无 QuickInput 也能生成")

        app.notebook.select(app.tab_library)
        app.tab_library.refresh()
        app.update()
        rows = app.tab_library.tree.get_children()
        check("solo_ui" in rows, f"宏库列出宏: {rows}")

        # 上机：引擎跑起来
        ok = app.activate_macro("solo_ui")
        app.update()
        check(ok and app.engine is not None and app.engine.running, "一键上机成功（不经第三方）")
        app.tab_engine._stop()
        app.update()

        # 走「装进 QuickInput」时应当优雅降级，不崩
        app.tab_make.var_name.set("solo_ext")
        app.tab_make._generate(False, install_external=True)
        app.update()
        check(os.path.isfile(os.path.join(out_dir, "solo_ext.json")),
              "没有 QuickInput 时仍然保存成功（只是不安装）")
    finally:
        try:
            if app.engine is not None:
                app.engine.stop()
        except Exception:  # noqa: BLE001
            pass
        app.destroy()

    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n断言 {CHECKS} · 失败 {len(FAILS)}")
    for f in FAILS:
        print(" -", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
