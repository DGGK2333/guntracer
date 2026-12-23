# -*- coding: utf-8 -*-
"""实弹引擎页：内置压枪引擎，不依赖 QuickInput 也能压。"""

import json
import threading
import tkinter as tk
from typing import List, Optional

import ttkbootstrap as ttk

from .. import engine as engine_mod
from .. import quickinput
from ..core import store
from ..core.gain import Gain
from . import common, theme
from .widgets import Card, KeyCapture, ScrolledFrame, StatusDot


class EngineTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(8, 8))
        self.app = app
        self.var_gain_y = tk.StringVar(value=f"{app.cfg.gain_y:g}")
        self.var_gain_x = tk.StringVar(value=f"{app.cfg.gain_x:g}")
        self.var_lock = tk.BooleanVar(value=bool(app.cfg.gain_lock))
        self.var_ratio = tk.StringVar(
            value=f"{app.cfg.gain_ratio:g}" if app.cfg.gain_ratio else "")
        self._gain_job = None
        self._loading_gain = False
        self._names: List[str] = []
        self._benchmarking = False
        self._poll_job = None

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        left = ScrolledFrame(self, width=470)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        right = ScrolledFrame(self, width=470)
        right.grid(row=0, column=1, sticky="nsew")
        self._build_gain_bar()

        # --- 宏
        card_macro = Card(left.body, "1 · 选择宏")
        card_macro.pack(fill="x", pady=(0, 8))
        self.var_macro = tk.StringVar(value="")
        self.macro_box = ttk.Combobox(card_macro, textvariable=self.var_macro,
                                      state="readonly", values=[])
        self.macro_box.bind("<<ComboboxSelected>>",
                            lambda _e: self._on_macro_change(auto_switch=True))
        card_macro.add("宏", self.macro_box)

        self.var_macro_info = tk.StringVar(value="没有选中宏")
        ttk.Label(card_macro, textvariable=self.var_macro_info, style="Muted.TLabel",
                  wraplength=440, justify="left").grid(
            row=card_macro._row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        card_macro._row += 1

        # --- 按键
        card_key = Card(left.body, "2 · 按键")
        card_key.pack(fill="x", pady=(0, 8))
        self.cap_trigger = KeyCapture(card_key, vk=app.cfg.engine_trigger_vk,
                                      on_change=self._on_trigger_change)
        card_key.add("触发键", self.cap_trigger, hint="按住它压枪。默认鼠标左键：按住开火就自动补")
        self.cap_toggle = KeyCapture(card_key, vk=app.cfg.engine_toggle_vk,
                                     on_change=self._on_toggle_change)
        card_key.add("开关热键", self.cap_toggle, hint="按一下暂停/恢复，改键时生效")
        sync_row = ttk.Frame(card_key)
        ttk.Button(sync_row, text="把触发键同步进已选宏", bootstyle="secondary-outline",
                   command=self._sync_trigger_to_macro).pack(fill="x")
        card_key.add_full(sync_row)

        # --- 运行
        card_run = Card(left.body, "3 · 运行")
        card_run.pack(fill="x")
        self.var_rate = tk.StringVar(value=f"{app.cfg.engine_rate:g}")
        card_run.add("速度倍率", ttk.Entry(card_run, textvariable=self.var_rate, width=8),
                     hint="1.0 = 按宏原射速；宏射速标错了可用它整体缩放")

        self.var_sx = tk.StringVar(value="")
        self.var_sy = tk.StringVar(value="")
        card_run.add_row_pair("基准X", ttk.Entry(card_run, textvariable=self.var_sx, width=8),
                              "基准Y", ttk.Entry(card_run, textvariable=self.var_sy, width=8))
        ttk.Label(card_run, text="倍率实时生效；基准留空 = 用宏里的缩放。长用仍建议重生成宏",
                  style="Muted.TLabel", wraplength=440).grid(
            row=card_run._row, column=0, columnspan=2, sticky="w")
        card_run._row += 1
        self.var_window = tk.StringVar(value=app.cfg.engine_window_filter)
        self.var_only_window = tk.BooleanVar(value=app.cfg.engine_only_in_window)
        card_run.add("仅限窗口", ttk.Entry(card_run, textvariable=self.var_window))
        card_run.add_full(ttk.Checkbutton(card_run, text="只在标题含上面文字的窗口激活时压枪",
                                          variable=self.var_only_window, bootstyle="round-toggle"))

        run_row = ttk.Frame(card_run)
        self.btn_start = ttk.Button(run_row, text="启动引擎", bootstyle="success",
                                    command=self._start)
        self.btn_start.pack(side="left", padx=(0, 6), fill="x", expand=True)
        self.btn_stop = ttk.Button(run_row, text="停止", bootstyle="danger-outline",
                                   command=self._stop, state="disabled")
        self.btn_stop.pack(side="left", fill="x", expand=True)
        card_run.add_full(run_row)

        self.dot_state = StatusDot(card_run, "未启动", theme.COLOR_MUTED)
        card_run.add_full(self.dot_state)
        self.var_live = tk.StringVar(value="")
        ttk.Label(card_run, textvariable=self.var_live, style="Mono.TLabel",
                  wraplength=440, justify="left").grid(
            row=card_run._row, column=0, columnspan=2, sticky="w")
        card_run._row += 1

        # ---- 诊断：注入失败与权限，这是「前台正常、游戏里不动」的头号原因 ----
        self.var_diag = tk.StringVar(value="")
        ttk.Label(card_run, textvariable=self.var_diag, style="Mono.TLabel",
                  wraplength=440, justify="left").grid(
            row=card_run._row, column=0, columnspan=2, sticky="w", pady=(6, 2))
        card_run._row += 1
        self.var_elev = tk.StringVar(value="")
        ttk.Label(card_run, textvariable=self.var_elev, style="Muted.TLabel",
                  wraplength=440, justify="left").grid(
            row=card_run._row, column=0, columnspan=2, sticky="w")
        card_run._row += 1
        self.btn_elev = ttk.Button(card_run, text="以管理员身份重启（游戏若以管理员运行则需要）",
                                   bootstyle="warning-outline", command=self._relaunch_admin)
        card_run.add_full(self.btn_elev)

        # --- 实测
        card_bench = Card(right.body, "4 · 实测定时精度")
        card_bench.pack(fill="x", pady=(0, 8))
        ttk.Label(card_bench, text="不开触发器，连打一串并量实际间隔。光标会移动，先放到空旷处。",
                  style="Muted.TLabel", wraplength=440, justify="left").grid(
            row=card_bench._row, column=0, columnspan=2, sticky="w", pady=(0, 6))
        card_bench._row += 1
        self.btn_bench = ttk.Button(card_bench, text="实测 12 发", bootstyle="secondary",
                                    command=self._benchmark)
        card_bench.add_full(self.btn_bench)
        self.var_bench = tk.StringVar(value="还没有实测")
        ttk.Label(card_bench, textvariable=self.var_bench, style="Mono.TLabel",
                  justify="left", wraplength=440).grid(
            row=card_bench._row, column=0, columnspan=2, sticky="w")
        card_bench._row += 1

        # --- 说明
        card_tip = Card(right.body, "说明")
        card_tip.pack(fill="x")
        ttk.Label(card_tip, text=(
            "· 引擎只做「在按住的瞬间叠加位移」，不改写也不吞掉你的原始点击。\n"
            "· 局内灵敏度变了就得改宏缩放，否则压不住或压过头。\n"
            "· 宏内射速与实际不符时，先用速度倍率救急，再回来重生成。\n"
            "· 可与 QuickInput 同时开，但同一个键会双份补偿——二选一。\n"
            "· 引擎用手写 SendInput 相对位移，和 QuickInput 宏同一套语义。"
        ), style="Muted.TLabel", justify="left", wraplength=440).grid(
            row=0, column=0, columnspan=2, sticky="w")

    # ------------------------------------------------------------ 倍率底栏
    def _build_gain_bar(self) -> None:
        """常驻底栏：任何窗口高度都看得见，运行中改动下一发即生效。"""
        bar = ttk.Frame(self, padding=(0, 6, 0, 0))
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        for col in (1, 4, 7, 13):
            bar.columnconfigure(col, weight=0)

        ttk.Label(bar, text="Y 倍率").grid(row=0, column=0, sticky="w")
        ttk.Entry(bar, textvariable=self.var_gain_y, width=6).grid(row=0, column=1, padx=(4, 10))
        ttk.Checkbutton(bar, text="比例锁定", variable=self.var_lock,
                        bootstyle="round-toggle", command=self._on_lock_toggle).grid(
            row=0, column=2, sticky="w")
        ttk.Label(bar, text="X = Y ×").grid(row=0, column=3, padx=(8, 2))
        self._ratio_entry = ttk.Entry(bar, textvariable=self.var_ratio, width=7)
        self._ratio_entry.grid(row=0, column=4)
        ttk.Label(bar, text="X 倍率").grid(row=0, column=6, sticky="w", padx=(10, 0))
        self._x_gain_entry = ttk.Entry(bar, textvariable=self.var_gain_x, width=6)
        self._x_gain_entry.grid(row=0, column=7, padx=(4, 0))
        self._x_gain_widgets = [self._x_gain_entry]
        from ..core.gain import presets as gain_presets

        for index, (text, gain) in enumerate(gain_presets()):
            ttk.Button(bar, text=text, width=4, bootstyle="link",
                       command=lambda g=gain: self._apply_gain_preset(g)).grid(
                row=0, column=8 + index, padx=(2, 0))

        self._gain_info = common.InfoLabel(bar, "", wrap=760)
        self._gain_info.grid(row=1, column=0, columnspan=15, sticky="w", pady=(2, 0))
        ttk.Label(bar, text="运行中改动会对下一发生效；要长期使用仍建议重新生成宏",
                  style="Muted.TLabel").grid(row=2, column=0, columnspan=15, sticky="w")

        for var in (self.var_gain_y, self.var_ratio):
            var.trace_add("write", lambda *_: self._schedule_gain_apply())

    def _apply_gain_preset(self, gain) -> None:
        self.var_lock.set(True)
        self.var_gain_y.set(f"{gain.y_factor:g}")
        self._sync_gain()

    def _schedule_gain_apply(self) -> None:
        """防抖：连续敲键只应用最后一次。"""
        if getattr(self, "_gain_job", None) is not None:
            try:
                self.after_cancel(self._gain_job)
            except Exception:  # noqa: BLE001
                pass
        self._gain_job = self.after(120, self._apply_gain_live)

    def _apply_gain_live(self) -> None:
        self._gain_job = None
        self._sync_gain()
        if self._loading_gain:
            return
        name = self.var_macro.get()
        engine = self.app.engine
        running = engine is not None and engine.running
        # 先应用、确认有效后才记到宏名下：失败绝不写回，避免把宏记成打不开的坏倍率
        try:
            gain = self._gain()
            if running:
                cfg = self._build_config()
                eff = engine.apply_gain(gain, cfg.scale_x, cfg.scale_y, cfg.rate)
            else:
                base_x, base_y = self._base_scale()
                gain.validate(base_x, base_y)
                eff = gain.effective(base_x, base_y)
        except (ValueError, ZeroDivisionError, RuntimeError) as exc:
            self.app.log(f"倍率未生效：{exc}（保留该宏上一个可用倍率）", "warn")
            return
        try:
            if name:
                self._save_macro_gain(name)
        except Exception as exc:  # noqa: BLE001  记录失败不影响本次已生效的调参
            self.app.log(f"倍率已生效但保存失败：{exc}", "warn")
        if running:
            mode = "精确重算（与制作页一致）" if engine.exact else "近似（缺像素配方）"
            self.app.log(f"引擎倍率实时更新 → X={eff[0]:.4g} Y={eff[1]:.4g} · {mode}", "ok")

    def _base_scale(self):
        """当前生效的基准缩放：界面填了就用界面值，否则用宏自带的 moveScale。"""
        record = self._selected_record()
        base_x = common.num_or_none(self.var_sx) or (record.scale_x if record else 0.0) or 1.0
        base_y = common.num_or_none(self.var_sy) or (record.scale_y if record else 0.0) or 1.0
        return base_x, base_y

    # ------------------------------------------------------------ 刷新
    def refresh(self) -> None:
        try:
            records = self.app.library.scan(self.app.qi_root)
        except Exception:  # noqa: BLE001
            records = []
        self._names = [r.name for r in records]
        self.macro_box.configure(values=self._names)
        current = self.var_macro.get()
        if current not in self._names:
            self.var_macro.set(self._names[0] if self._names else "")
        self.cap_trigger.set_vk(self.app.cfg.engine_trigger_vk)
        self.cap_toggle.set_vk(self.app.cfg.engine_toggle_vk)
        self.refresh_elevation()
        self._sync_gain()
        self._on_macro_change()

    def start_with(self, name: str) -> bool:
        """选定宏并直接启动引擎（不经过任何第三方软件）。"""
        self.select_macro(name)
        if self.var_macro.get() != name:
            self.app.log(f"找不到宏 {name}，无法上机", "error")
            return False
        self._start()
        running = self.app.engine is not None and self.app.engine.running
        return running

    def select_macro(self, name: str) -> None:
        if name and name not in self._names:
            self.refresh()
        if name in self._names:
            self.var_macro.set(name)
            self._on_macro_change()

    def _selected_record(self):
        name = self.var_macro.get()
        for record in self.app.library.scan(self.app.qi_root):
            if record.name == name:
                return record
        return None

    def _load_macro_gain(self, name: str, record=None) -> None:
        """把该宏上次调好的倍率读进界面（不触发回写）。

        旧版本可能把失败的倍率也记了进去（如 0 / 负数）；读到时先校验，
        失效的按不缩放处理，保证宏还能启动。
        """
        from ..library import gain_from_dict

        gain = gain_from_dict(self.app.library.gain_for(name))
        if record is not None:
            try:
                gain.validate(record.scale_x or 1.0, record.scale_y or 1.0)
            except ValueError as exc:
                self.app.log(f"{name} 记着的倍率已失效（{exc}），按不缩放处理，请重调", "warn")
                gain = Gain()
                self.app.library.set_gain(name, {})
        self._loading_gain = True
        try:
            self.var_gain_y.set(f"{gain.y_factor:g}")
            self.var_gain_x.set(f"{gain.x_factor:g}")
            self.var_lock.set(bool(gain.lock))
            self.var_ratio.set(f"{gain.ratio:g}" if gain.ratio else "")
        finally:
            self._loading_gain = False

    def _save_macro_gain(self, name: str) -> None:
        """把当前倍率记到该宏名下，下次选中自动带回来。"""
        gain = self._gain()
        self.app.library.set_gain(name, {
            "y": gain.y_factor, "x": gain.x_factor,
            "lock": bool(gain.lock),
            "ratio": gain.ratio if gain.ratio else None,
        })

    def _on_macro_change(self, auto_switch: bool = False) -> None:
        """auto_switch=True 才代表用户主动换了宏；刷新列表时不动正在跑的引擎。"""
        record = self._selected_record()
        if record is None:
            self.var_macro_info.set("没有选中宏：先去「宏库」或「制作宏」弄一个")
            return
        self._load_macro_gain(record.name, record)
        # 运行中换宏：直接用新宏（及其自带倍率）重启，不用手动停再启
        if auto_switch and self.app.engine is not None and self.app.engine.running:
            self.app.log(f"切换到 {record.name}，重启引擎")
            self._stop()
            self._start()
        self.var_macro_info.set(
            f"{record.rpm:g} 发/分 · {record.blocks} 段 × {record.segments} 分段 · "
            f"缩放 {record.scale_x:g}/{record.scale_y:g} · 宏内触发键 "
            f"{engine_mod.vk_name(record.trigger_vk)}")

    # ------------------------------------------------------------ 绑定
    def _on_trigger_change(self, vk: int) -> None:
        self.app.cfg.engine_trigger_vk = vk
        self.app.cfg.save()
        self.app.log(f"引擎触发键 = {engine_mod.vk_name(vk)}")

    def _on_toggle_change(self, vk: int) -> None:
        self.app.cfg.engine_toggle_vk = vk
        self.app.cfg.save()
        self.app.log(f"开关热键 = {engine_mod.vk_name(vk)}")

    def _sync_trigger_to_macro(self) -> None:
        record = self._selected_record()
        if record is None:
            self.app.log("先选一个宏", "warn")
            return
        try:
            macro = store.load_macro(record.json_path)
            macro = store.set_trigger(macro, self.app.cfg.engine_trigger_vk)
            with open(record.json_path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(macro, f, ensure_ascii=False, separators=(",", ":"))
            self.app.library.update_meta(record.name, trigger_vk=self.app.cfg.engine_trigger_vk)
            if record.installed and self.app.qi_root:
                quickinput.install(macro, record.name, self.app.qi_root,
                                   backup=self.app.cfg.install_backup)
                self.app.log("已同步并重新安装到 QuickInput", "ok")
            else:
                self.app.log("已把触发键写进宏文件（未安装）", "ok")
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            self.app.log(f"同步失败: {exc}", "error")

    # ------------------------------------------------------------ 启停
    def _relaunch_admin(self) -> None:
        if engine_mod.is_elevated():
            self.app.log("当前已经是管理员权限，不需要重启", "warn")
            return
        from tkinter import messagebox

        if not messagebox.askyesno("以管理员身份重启",
                                   "将关闭当前窗口并以管理员身份重新启动。\n"
                                   "继续？"):
            return
        if engine_mod.relaunch_elevated():
            try:
                if self.app.engine is not None:
                    self.app.engine.stop()
            finally:
                self.app.destroy()
        else:
            self.app.log("提权启动被拒绝或失败", "error")

    def refresh_elevation(self) -> None:
        if engine_mod.is_elevated():
            self.var_elev.set("权限：管理员 —— 可以向以管理员运行的游戏注入输入")
            self.btn_elev.configure(state="disabled")
        else:
            self.var_elev.set("权限：普通用户 —— 若游戏以管理员运行，注入会被系统静默拒绝")
            self.btn_elev.configure(state="normal")

    def _gain(self) -> Gain:
        return Gain(y_factor=common.num(self.var_gain_y, 1.0),
                    x_factor=common.num(self.var_gain_x, 1.0),
                    lock=bool(self.var_lock.get()),
                    ratio=common.num_or_none(self.var_ratio))

    def _on_lock_toggle(self) -> None:
        """只在这里自动填比例——不然用户清空重填会被立刻覆盖。"""
        self._schedule_gain_apply()
        if self.var_lock.get() and not self.var_ratio.get().strip():
            base_x = common.num(self.var_sx, 1.0)
            base_y = common.num(self.var_sy, 1.0)
            if base_y:
                self.var_ratio.set(f"{base_x / base_y:.4g}")
        self._sync_gain()

    def _sync_gain(self) -> None:
        locked = bool(self.var_lock.get())
        base_x = common.num(self.var_sx, 1.0)
        base_y = common.num(self.var_sy, 1.0)
        self._ratio_entry.configure(state="normal" if locked else "disabled")
        for widget in getattr(self, "_x_gain_widgets", []):
            try:
                widget.configure(state="disabled" if locked else "normal")
            except tk.TclError:
                pass
        try:
            gain = self._gain()
            gain.validate(base_x, base_y)
            if gain.lock:
                self.var_gain_x.set(f"{gain.shown_x_factor(base_x, base_y):.4g}")
            self._gain_info.set(gain.summary(base_x, base_y))
        except (ValueError, ZeroDivisionError) as exc:
            self._gain_info.set(f"倍率不合法：{exc}")

    def _build_config(self) -> engine_mod.EngineConfig:
        return engine_mod.EngineConfig(
            trigger_vk=self.cap_trigger.vk,
            toggle_vk=self.cap_toggle.vk,
            rate=common.num_or_none(self.var_rate) or 1.0,
            scale_x=common.num_or_none(self.var_sx),
            scale_y=common.num_or_none(self.var_sy),
            gain_y=common.num(self.var_gain_y, 1.0),
            gain_x=common.num(self.var_gain_x, 1.0),
            lock=bool(self.var_lock.get()),
            x_ratio=common.num_or_none(self.var_ratio),
            window_filter=self.var_window.get().strip(),
            only_in_window=bool(self.var_only_window.get()),
        )

    def _start(self) -> None:
        if self.app.engine is not None and self.app.engine.running:
            return
        name = self.var_macro.get()
        if not name:
            self.app.log("先选一个宏", "error")
            return
        record = self._selected_record()
        if record is None:
            self.app.log("选中的宏找不到文件", "error")
            return
        try:
            macro = store.load_macro(record.json_path)
            plan = self.app.library.plan_for(name)
            cfg = self._build_config()
            self.app.cfg.gain_y = cfg.gain_y
            self.app.cfg.gain_x = cfg.gain_x
            self.app.cfg.gain_lock = cfg.lock
            self.app.cfg.gain_ratio = cfg.x_ratio or 0.0
            self.app.cfg.engine_rate = cfg.rate
            self.app.cfg.engine_window_filter = cfg.window_filter
            self.app.cfg.engine_only_in_window = cfg.only_in_window
            self.app.cfg.save()

            self.app.engine = engine_mod.RecoilEngine(
                macro, cfg, on_state=self._on_state,
                on_log=lambda m: self.after(0, lambda: self.app.log(m)),
                plan=plan)
            if plan is None:
                self.app.log("这个宏没有像素配方：实时调参为近似值。"
                             "重新生成一次后即可精确跟随", "warn")
            self.app.engine.start()
            self.btn_start.configure(state="disabled")
            self.btn_stop.configure(state="normal")
            self.dot_state.set("运行中", theme.COLOR_OK)
            self.var_live.set("")
            self.app.log(f"引擎启动 · {name} · 触发键 {engine_mod.vk_name(cfg.trigger_vk)} · "
                         f"开关 {engine_mod.vk_name(cfg.toggle_vk)}", "ok")
            self.app.refresh_status()
            self._start_poll()
        except Exception as exc:  # noqa: BLE001
            self.app.log(f"启动失败: {exc}", "error")

    def _stop(self) -> None:
        if self.app.engine is not None:
            self.app.engine.stop()
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.dot_state.set("已停止", theme.COLOR_MUTED)
        self.var_live.set("")
        self.app.refresh_status()
        self._stop_poll()
        self.app.log("引擎已停止")

    def _update_diag(self, stats) -> None:
        """诊断两行：注入成败 + 当前前台窗口（排查窗口过滤与权限用）。"""
        if stats.blocked:
            first = f"注入 {stats.sent} 次成功 · {stats.blocked} 次被系统拒绝 → 权限不足"
        elif stats.sent:
            first = f"注入 {stats.sent} 次 · 全部成功"
        else:
            first = "还没有注入（按住触发键试试）"
        fg = engine_mod.foreground_title()
        self.var_diag.set(f"{first}\n前台窗口：{fg[:46] if fg else '(无)'}")

    def _on_state(self, stats: engine_mod.EngineStats) -> None:
        def apply() -> None:
            if not self.winfo_exists():
                return
            if stats.firing:
                self.var_live.set(f"已补 {stats.shots} 段 · 实测 {stats.measured_rpm:.1f} 发/分")
            elif self.app.engine is not None and self.app.engine.running:
                self.var_live.set("待触发" if stats.enabled else "已暂停（开关热键）")
            self._update_diag(stats)

        try:
            self.after(0, apply)
        except RuntimeError:
            pass

    def _start_poll(self) -> None:
        self._stop_poll()

        def tick() -> None:
            if self.app.engine is None or not self.app.engine.running:
                self.dot_state.set("已停止", theme.COLOR_MUTED)
                return
            stats = self.app.engine.snapshot()
            self.dot_state.set("运行中 · 已暂停" if not stats.enabled else "运行中",
                               theme.COLOR_WARN if not stats.enabled else theme.COLOR_OK)
            self._update_diag(stats)
            self._poll_job = self.after(400, tick)

        tick()

    def _stop_poll(self) -> None:
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except Exception:  # noqa: BLE001
                pass
            self._poll_job = None

    # ------------------------------------------------------------ 实测
    def _benchmark(self) -> None:
        if self._benchmarking:
            return
        name = self.var_macro.get()
        record = self._selected_record()
        if not name or record is None:
            self.app.log("先选一个宏", "warn")
            return
        if self.app.engine is not None and self.app.engine.running:
            self.app.log("先停止引擎再实测", "warn")
            return

        self._benchmarking = True
        self.btn_bench.configure(state="disabled")
        self.var_bench.set("实测中…（光标会动）")

        def worker() -> None:
            try:
                macro = store.load_macro(record.json_path)
                engine = engine_mod.RecoilEngine(
                    macro, self._build_config(),
                    plan=self.app.library.plan_for(record.name))
                result = engine.benchmark(12)
                self.after(0, lambda: self._bench_done(result))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda: self._bench_done(None, str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _bench_done(self, result, error: str = "") -> None:
        self._benchmarking = False
        self.btn_bench.configure(state="normal")
        if not result:
            self.var_bench.set(f"实测失败：{error}")
            self.app.log(f"实测失败: {error}", "error")
            return
        verdict = "准" if abs(result["drift_pct"]) < 3.0 else "偏差偏大"
        self.var_bench.set(
            f"目标 {result['target_ms']:.3f} ms / {result['target_rpm']:.1f} 发/分\n"
            f"实测 {result['mean_ms']:.3f} ms / {result['measured_rpm']:.1f} 发/分\n"
            f"抖动 σ={result['jitter_ms']:.3f} ms · 极值 {result['min_ms']:.2f}~{result['max_ms']:.2f} ms\n"
            f"偏差 {result['drift_pct']:+.2f}% → 定时{verdict}")
        self.app.log(f"实测完成：偏差 {result['drift_pct']:+.2f}%", "ok")
