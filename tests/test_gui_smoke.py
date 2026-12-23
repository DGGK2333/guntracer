# -*- coding: utf-8 -*-
"""GUI 端到端验收：真开窗口、真检测、真生成、真安装、真读报告。

不靠肉眼：每一步都断言结果，布局按实际像素丈量（宽/高为 0 = 没画出来）。
任何异常弹窗都改成抛断言，避免测试卡在模态框上。
"""

import json
import os
import shutil
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(HERE, "examples", "ar57.png")

FAILS = []
CHECKS = 0


def check(cond, message):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(message)
        print(f"  FAIL {message}")
    return bool(cond)


def main() -> int:
    from guntracer.config import Config
    from guntracer.ui import tabs_make

    # 模态框改成抛错，别卡住自动化
    def boom(*args, **kwargs):
        raise AssertionError(f"意外弹窗: {args}")

    tabs_make.messagebox.showinfo = boom
    tabs_make.messagebox.showerror = boom

    tmp = tempfile.mkdtemp(prefix="gt_gui_")
    out_dir = os.path.join(tmp, "out")
    qi_root = os.path.join(tmp, "qi")
    os.makedirs(os.path.join(qi_root, "macro"), exist_ok=True)
    open(os.path.join(qi_root, "QuickInput.exe"), "wb").close()

    cfg = Config(out_dir=out_dir, quickinput_dir=qi_root, theme="tokyo-night-dark")
    app = None
    try:
        from guntracer.ui.app import App

        app = App(cfg)
        app.update()

        # ---------- 窗口与页签 ----------
        print("\n[1] 窗口与页签")
        check(app.winfo_width() > 900, f"窗口宽度异常 {app.winfo_width()}")
        check(app.winfo_height() > 600, f"窗口高度异常 {app.winfo_height()}")
        check(app.notebook.index("end") == 4, "页签数量不是 4")

        for name, tab in (("制作", app.tab_make), ("宏库", app.tab_library),
                          ("引擎", app.tab_engine), ("设置", app.tab_settings)):
            app.notebook.select(tab)
            app.update()
            check(tab.winfo_width() > 500 and tab.winfo_height() > 300,
                  f"{name}页尺寸异常 {tab.winfo_width()}x{tab.winfo_height()}")

        # ---------- 检测 ----------
        print("\n[2] 检测与画布")
        make = app.tab_make
        app.notebook.select(make)
        check(os.path.isfile(EXAMPLE), f"示例图缺失 {EXAMPLE}")
        make.samples = [EXAMPLE]
        make._refresh_sample_list()
        make.var_rpm.set("900")
        make._run_detect()
        make.var_name.set("t_ar57")   # 检测完再定名：_run_detect 会按图名自动命名
        app.update()

        check(make.detection is not None, "检测没有结果")
        dots = make.detection.dots if make.detection else []
        check(len(dots) == 30, f"ar57 应该检出 30 个点，实际 {len(dots)}")
        check(make.canvas.winfo_width() > 200, "画布没有宽度")
        check(len(make.canvas.get_points()) == len(dots), "画布点数与检测不一致")

        preview = make.var_preview.get()
        check("900" in preview or "66.6" in preview, f"预估面板没显示射速: {preview!r}")

        # ---------- 生成 ----------
        print("\n[3] 生成")
        make._generate(False)
        app.update()
        json_path = os.path.join(out_dir, "t_ar57.json")
        check(os.path.isfile(json_path), "宏 JSON 没有落盘")
        check(os.path.isfile(os.path.join(out_dir, "t_ar57_report.md")), "报告没有落盘")
        check(os.path.isfile(os.path.join(out_dir, "t_ar57_annotated.png")), "标注图没有落盘")
        check(os.path.isfile(os.path.join(out_dir, "t_ar57_intervals.csv")), "CSV 没有落盘")

        with open(json_path, encoding="utf-8") as f:
            macro = json.load(f)
        blocks = [a for a in macro["actions"] if a.get("type") == 7]
        check(len(blocks) == 29, f"补偿段应为 29，实际 {len(blocks)}")
        check(macro["type"] == "QuickInputMacro", "type 字段不对")
        check(macro["name"] == "t_ar57", "宏名没写进文件")

        # 逐段校验：Σ int(值×缩放) == 该发计数 由库内断言保证，这里复算一次总量
        sx, sy = macro["moveScaleX"], macro["moveScaleY"]
        moved_y = sum(int(n["y"] * sy) for b in blocks for n in b["next"] if n.get("type") == 4)
        check(abs(moved_y) > 200, f"总纵向补偿异常 {moved_y}")

        with open(os.path.join(out_dir, "t_ar57_report.md"), encoding="utf-8") as f:
            report = f.read()
        check("900.000" in report, "报告里没有射速校验结果")

        # ---------- 安装 ----------
        print("\n[4] 装进 QuickInput（可选路径）")
        make._generate(False, install_external=True)
        app.update()
        installed = os.path.join(qi_root, "macro", "t_ar57.json")
        check(os.path.isfile(installed), "宏没有装进 macro 目录")

        # 再装一次，应该产生备份
        make._generate(False, install_external=True)
        app.update()
        from guntracer import config as gt_paths
        backups = [f for f in os.listdir(gt_paths.backup_dir()) if f.startswith("t_ar57")]
        check(len(backups) >= 1, "覆盖安装没有产生备份")

        # ---------- 上机（主路径，不需要 QuickInput） ----------
        print("\n[4b] 生成并上机")
        app.tab_make.var_name.set("t_onboard")
        app.tab_make._generate(True)
        app.update()
        check(app.engine is not None and app.engine.running, "上机后引擎没有运行")
        check(app.var_macro if False else app.tab_engine.var_macro.get() == "t_onboard",
              f"引擎没选中上机的宏: {app.tab_engine.var_macro.get()!r}")
        app.tab_engine._stop()
        app.update()

        # ---------- 宏库页 ----------
        print("\n[5] 宏库页")
        app.notebook.select(app.tab_library)
        app.tab_library.refresh()
        app.update()
        tree = app.tab_library.tree
        rows = tree.get_children()
        check(len(rows) >= 1, "宏库列表是空的")
        check("t_ar57" in rows, "生成的宏没进列表")
        values = tree.item("t_ar57", "values")
        check(str(values[1]) == "900", f"射速列不对: {values}")
        check("已安装" in str(values[7]), f"状态列应显示已安装: {values}")
        app.tab_library._set_report(app.library.read_report("t_ar57"))
        app.update()
        body = app.tab_library.report_text.get("1.0", "end")
        check("弹孔" in body, "报告预览是空的")

        # ---------- 引擎页 ----------
        print("\n[6] 引擎页")
        app.notebook.select(app.tab_engine)
        eng = app.tab_engine
        eng.refresh()
        app.update()
        eng.select_macro("t_ar57")
        app.update()
        check("900" in eng.var_macro_info.get(), f"引擎页没读到射速: {eng.var_macro_info.get()!r}")

        from guntracer import engine as engine_mod
        with open(json_path, encoding="utf-8") as f:
            macro = json.load(f)
        ecfg = engine_mod.EngineConfig(trigger_vk=0x7B, toggle_vk=0x7A)  # F12/F11，避开真实键
        rec = engine_mod.RecoilEngine(macro, ecfg)
        check(len(rec._shots) == 29, f"回放步骤数不对 {len(rec._shots)}")
        check(abs(rec._stats.target_rpm - 900) < 1.0,
              f"回放目标射速不对 {rec._stats.target_rpm}")
        total_wait = sum(s.wait_ms for s in rec._shots[0])
        check(abs(total_wait - 66.6667) < 0.01, f"每发时长不对 {total_wait}")
        check(sum(s.dx for s in rec._shots[0]) != 0 or sum(s.dy for s in rec._shots[0]) != 0,
              "回放位移全 0")

        # ---------- 引擎实时倍率 ----------
        print("\n[6b] 引擎运行中实时改倍率")
        app.notebook.select(app.tab_engine)
        eng.refresh()
        app.update()
        eng.select_macro("t_ar57")
        eng._start()
        app.update()
        check(app.engine is not None and app.engine.running, "引擎已启动")
        before = app.engine.effective_scale[1]
        eng.var_gain_y.set("1.5")
        eng._apply_gain_live()          # 跳过 120ms 防抖，直接应用
        app.update()
        after = app.engine.effective_scale[1]
        check(abs(after - before * 1.5) < 1e-6,
              f"运行中改倍率即时生效（{before:.4g} -> {after:.4g}）")
        check(app.engine.running, "改倍率后引擎仍在运行，无需重启")
        # 精确性：界面里改倍率的结果必须与重新生成一致
        app.engine.apply_gain(eng._gain(), None, None, None)
        played = [(sum(x.dx for x in sh), sum(x.dy for x in sh)) for sh in app.engine._shots]
        from guntracer.core import pipeline as pl
        regen = pl.generate([EXAMPLE], pl.Options(rpm=900, name="t_reg",
                                                 scale_x=1.0, scale_y=1.0,
                                                 gain=eng._gain()))
        check(played == [(r.cx, r.cy) for r in regen.build.rows],
              "实时改倍率与重新生成逐发一致")
        check(app.engine.exact is True, "该宏带像素配方，调参为精确模式")
        eng._stop()
        app.update()

        # ---------- 每个宏记住自己的倍率 ----------
        print("\n[6c] 宏自带倍率：切换互不串味")
        app.notebook.select(app.tab_engine)
        eng.refresh()
        eng.select_macro("t_ar57")
        app.update()
        eng.var_gain_y.set("0.7")
        eng.var_lock.set(True)
        eng._on_lock_toggle()
        eng._apply_gain_live()
        app.update()
        saved = app.library.gain_for("t_ar57")
        check(saved is not None and abs(saved["y"] - 0.7) < 1e-9,
              f"改倍率后写进该宏: {saved}")
        eng.var_gain_y.set("1.3")
        eng._apply_gain_live()
        eng.select_macro("t_onboard")
        app.update()
        check(eng.var_gain_y.get() != "1.3", "切到另一把枪不带过来别枪的倍率")
        eng.select_macro("t_ar57")
        app.update()
        check(abs(float(eng.var_gain_y.get()) - 1.3) < 1e-6,
              f"切回原枪自动恢复: {eng.var_gain_y.get()}")

        # ---------- 倍率失败不写回 ----------
        print("\n[6d] 非法倍率不得写回宏")
        eng.var_gain_y.set("0")
        eng._apply_gain_live()
        app.update()
        bad_saved = app.library.gain_for("t_ar57")
        check(bad_saved is not None and abs(bad_saved["y"] - 1.3) < 1e-9,
              f"失败的倍率被写回了：{bad_saved}")
        eng.var_gain_y.set("1.3")
        eng._apply_gain_live()
        app.update()
        # 稀疏缩放（2.475 倍）在旧版会「拆 3 段无解」直接失败；现在必须能应用并保持精确
        eng.var_lock.set(True)
        eng.var_ratio.set("2.475")
        eng._apply_gain_live()
        app.update()
        sparse_saved = app.library.gain_for("t_ar57")
        check(sparse_saved is not None
              and abs((sparse_saved.get("ratio") or 0.0) - 2.475) < 1e-9,
              f"稀疏缩放的倍率没记下来：{sparse_saved}")
        eng._start()
        app.update()
        check(app.engine is not None and app.engine.running,
              "稀疏缩放倍率下引擎仍能启动（旧版这里启动失败）")
        eng._stop()
        app.update()

        # ---------- 设置页 ----------
        print("\n[7] 设置页")
        app.notebook.select(app.tab_settings)
        st = app.tab_settings
        st.var_qi.set(qi_root)
        st.var_out.set(out_dir)
        st.var_scale = None
        st._save()
        app.update()
        check(app.cfg.quickinput_dir == qi_root, "设置没有保存 QuickInput 目录")
        check("目录有效" in st._qi_state.get(), f"目录状态判断错误: {st._qi_state.get()!r}")
        # 自定义路径：直接粘贴 exe 路径也要规整成根目录并立即生效
        st.var_qi.set(os.path.join(qi_root, "QuickInput.exe"))
        st._save()
        app.update()
        check(app.cfg.quickinput_dir == qi_root and app.qi_root == qi_root,
              f"粘贴 exe 路径未规整为根目录: {app.cfg.quickinput_dir!r}")
        # 无效路径不得覆盖已保存的有效目录
        st.var_qi.set(os.path.join(tmp, "not_quickinput"))
        st._save()
        app.update()
        check(app.cfg.quickinput_dir == qi_root, "无效 QuickInput 路径不应写回配置")
        st.var_qi.set(qi_root)
        st._save()
        app.update()

        # ---------- 人工修正 ----------
        print("\n[8] 人工修正弹孔")
        app.notebook.select(make)
        points = make.canvas.get_points()
        points = points[:-1]  # 删掉最后一个（模拟误检）
        make._on_points_changed(points)
        app.update()
        check(make._user_points is not None, "人工点没有生效")
        make.var_name.set("t_manual")
        make._generate(False)
        app.update()
        manual_path = os.path.join(out_dir, "t_manual.json")
        check(os.path.isfile(manual_path), "人工修正后没有生成")
        with open(manual_path, encoding="utf-8") as f:
            manual = json.load(f)
        mblocks = [a for a in manual["actions"] if a.get("type") == 7]
        check(len(mblocks) == 28, f"少一个点后应为 28 段，实际 {len(mblocks)}")

        # ---------- 批量 ----------
        print("\n[9] 批量清单")
        batch_dir = os.path.join(tmp, "batch")
        os.makedirs(batch_dir, exist_ok=True)
        for name in ("ar57.png", "akm.png"):
            shutil.copy(os.path.join(HERE, "examples", name), os.path.join(batch_dir, name))
        batch_json = os.path.join(batch_dir, "guns.json")
        with open(batch_json, "w", encoding="utf-8") as f:
            json.dump({"guns": {
                "ar57.png": {"rpm": 900, "name": "b_ar57"},
                "akm.png": {"rpm": 600},
                "missing.png": {"rpm": 700},
                "G3.png": {"rpm": None},
            }}, f)
        app.notebook.select(make)
        make._batch_run(batch_json)
        app.update()
        check(os.path.isfile(os.path.join(out_dir, "b_ar57.json")), "批量没生成 b_ar57")
        check(os.path.isfile(os.path.join(out_dir, "akm_600.json")), "批量没生成 akm_600")
        batch_log = app.log_text.get("1.0", "end")
        check("成功 2" in batch_log, "批量汇总不对（应为成功 2）")
        check("missing.png" in batch_log, "批量没报告缺失图片")

        # ---------- 日志 ----------
        print("\n[10] 日志")
        log = app.log_text.get("1.0", "end")
        check("生成 t_ar57" in log, "日志里没有生成记录")

    except Exception:  # noqa: BLE001
        FAILS.append("异常:\n" + traceback.format_exc())
        print(traceback.format_exc())
    finally:
        try:
            if app is not None:
                app.destroy()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{'=' * 50}")
    print(f"断言 {CHECKS} 条 · 失败 {len(FAILS)} 条")
    for f in FAILS:
        print(" -", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
