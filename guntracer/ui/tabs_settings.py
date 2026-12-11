# -*- coding: utf-8 -*-
"""设置页：QuickInput 目录、输出目录、默认参数、主题、关于。"""

import os
import tkinter as tk
from tkinter import filedialog

import ttkbootstrap as ttk

from .. import __version__, paths, quickinput
from ..core import macro as M
from . import theme
from .widgets import Card


class SettingsTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(8, 8))
        self.app = app

        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        left = ttk.Frame(self)
        left.grid(row=0, column=0, sticky="new", padx=(0, 8))
        right = ttk.Frame(self)
        right.grid(row=0, column=1, sticky="new")

        # --- QuickInput
        card_qi = Card(left, "QuickInput")
        card_qi.pack(fill="x", pady=(0, 8))

        self.var_qi = tk.StringVar(value=app.cfg.quickinput_dir)
        row = ttk.Frame(card_qi)
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.var_qi).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(row, text="浏览…", width=7, bootstyle="secondary-outline",
                   command=self._browse_qi).grid(row=0, column=1)
        card_qi.add_full(row)

        self.var_candidates = tk.StringVar(value="")
        self.cand_box = ttk.Combobox(card_qi, textvariable=self.var_candidates, state="readonly")
        self.cand_box.bind("<<ComboboxSelected>>", self._pick_candidate)
        card_qi.add("自动探测", self.cand_box)

        btns = ttk.Frame(card_qi)
        ttk.Button(btns, text="打开目录", bootstyle="secondary-outline",
                   command=self._open_qi).pack(side="left", padx=(0, 6), fill="x", expand=True)
        ttk.Button(btns, text="启动 QuickInput", bootstyle="secondary",
                   command=self._launch_qi).pack(side="left", fill="x", expand=True)
        card_qi.add_full(btns)

        self.var_qi_state = tk.StringVar(value="")
        ttk.Label(card_qi, textvariable=self.var_qi_state, style="Muted.TLabel",
                  wraplength=440, justify="left").grid(
            row=card_qi._row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        card_qi._row += 1

        # --- 输出
        card_out = Card(left, "输出与备份")
        card_out.pack(fill="x", pady=(0, 8))
        self.var_out = tk.StringVar(value=app.cfg.out_dir)
        row2 = ttk.Frame(card_out)
        row2.columnconfigure(0, weight=1)
        ttk.Entry(row2, textvariable=self.var_out).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(row2, text="浏览…", width=7, bootstyle="secondary-outline",
                   command=self._browse_out).grid(row=0, column=1)
        card_out.add_full(row2)
        ttk.Label(card_out, text=f"留空 = {paths.macros_dir()}", style="Muted.TLabel",
                  wraplength=440).grid(row=card_out._row, column=0, columnspan=2, sticky="w")
        card_out._row += 1

        self.var_backup = tk.BooleanVar(value=app.cfg.install_backup)
        card_out.add_full(ttk.Checkbutton(card_out, text="安装时备份同名旧宏（推荐）",
                                          variable=self.var_backup, bootstyle="round-toggle"))
        ttk.Label(card_out, text=f"备份目录：{paths.backup_dir()}", style="Muted.TLabel",
                  wraplength=440).grid(row=card_out._row, column=0, columnspan=2, sticky="w")
        card_out._row += 1

        # --- 默认参数
        card_def = Card(right, "默认参数")
        card_def.pack(fill="x", pady=(0, 8))

        self.var_rpm = tk.StringVar(value=f"{app.cfg.default_rpm:g}")
        card_def.add("默认射速", ttk.Entry(card_def, textvariable=self.var_rpm, width=10))

        self.var_sx = tk.StringVar(value=f"{app.cfg.scale_x:g}")
        self.var_sy = tk.StringVar(value=f"{app.cfg.scale_y:g}")
        card_def.add_row_pair("缩放X", ttk.Entry(card_def, textvariable=self.var_sx, width=8),
                              "缩放Y", ttk.Entry(card_def, textvariable=self.var_sy, width=8))

        self.var_min_wait = tk.StringVar(value=f"{app.cfg.min_wait:g}")
        self.var_cap = tk.StringVar(value=str(app.cfg.max_segments))
        card_def.add_row_pair("最小等待", ttk.Entry(card_def, textvariable=self.var_min_wait, width=8),
                              "段数上限", ttk.Entry(card_def, textvariable=self.var_cap, width=8),
                              )
        self.var_mode = tk.StringVar(value=app.cfg.detection_mode)
        card_def.add("检测模式", ttk.Combobox(card_def, textvariable=self.var_mode, state="readonly",
                                            values=["auto", "green", "blackhat"]))

        # --- 主题
        card_app = Card(right, "外观")
        card_app.pack(fill="x", pady=(0, 8))
        self.var_theme = tk.StringVar(value=app.cfg.theme)
        themes = [t for t in sorted(self.app.style.theme_names()) if "dark" in t]
        card_app.add("主题", ttk.Combobox(card_app, textvariable=self.var_theme,
                                          state="readonly", values=themes),
                     hint="立即生效并记住")

        save_row = ttk.Frame(card_app)
        ttk.Button(save_row, text="保存设置", bootstyle="success",
                   command=self._save).pack(side="left", fill="x", expand=True)
        card_app.add_full(save_row)

        # --- 关于
        card_about = Card(right, "关于")
        card_about.pack(fill="x")
        ttk.Label(card_about, text=(
            f"GunTracer {__version__}\n"
            f"弹道图 → QuickInput 压枪宏，制作与使用一体。\n"
            f"检测内核移植自 qi_macro.py（原样保留阈值与断言）。\n"
            f"数据目录：{paths.app_dir()}"
        ), style="Muted.TLabel", justify="left", wraplength=440).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        card_about._row += 1
        open_row = ttk.Frame(card_about)
        ttk.Button(open_row, text="打开数据目录", bootstyle="secondary-outline",
                   command=lambda: quickinput.open_folder(paths.app_dir())).pack(
            side="left", fill="x", expand=True)
        card_about.add_full(open_row)

        self.refresh()

    # ------------------------------------------------------------ 刷新
    def refresh(self) -> None:
        candidates = quickinput.candidate_dirs(self.var_qi.get() or self.app.cfg.quickinput_dir)
        self.cand_box.configure(values=candidates)
        root = self.var_qi.get() or self.app.qi_root
        if root and quickinput.is_root(root):
            running = "运行中" if quickinput.is_running() else "未运行"
            macros = len(quickinput.list_installed(root))
            self.var_qi_state.set(f"目录有效 · QuickInput {running} · 已扫描到 {macros} 个宏文件")
        else:
            self.var_qi_state.set("目录无效：选到含 QuickInput.exe 的那一层")

    # ------------------------------------------------------------ 事件
    def _browse_qi(self) -> None:
        path = filedialog.askdirectory(title="选择 QuickInput 目录（含 QuickInput.exe）")
        if path:
            self.var_qi.set(path)
            self.refresh()

    def _browse_out(self) -> None:
        path = filedialog.askdirectory(title="选择宏输出目录")
        if path:
            self.var_out.set(path)

    def _pick_candidate(self, _event=None) -> None:
        path = self.var_candidates.get()
        if path:
            self.var_qi.set(path)
            self.refresh()

    def _open_qi(self) -> None:
        root = self.var_qi.get() or self.app.qi_root
        if not quickinput.open_folder(root):
            self.app.log("目录无效，没法打开", "warn")

    def _launch_qi(self) -> None:
        root = self.var_qi.get() or self.app.qi_root
        if root and quickinput.is_root(root):
            quickinput.launch(root)
            self.app.log("已启动 QuickInput")
        else:
            self.app.log("先指定有效的 QuickInput 目录", "error")

    def _save(self) -> None:
        cfg = self.app.cfg
        cfg.quickinput_dir = self.var_qi.get().strip()
        cfg.out_dir = self.var_out.get().strip()
        cfg.install_backup = bool(self.var_backup.get())
        cfg.detection_mode = self.var_mode.get()
        try:
            cfg.default_rpm = float(self.var_rpm.get())
            cfg.scale_x = float(self.var_sx.get())
            cfg.scale_y = float(self.var_sy.get())
            cfg.min_wait = float(self.var_min_wait.get())
            cfg.max_segments = int(float(self.var_cap.get()))
        except ValueError:
            self.app.log("数值格式不对，未保存", "error")
            return
        if cfg.scale_x <= 0 or cfg.scale_y <= 0 or cfg.min_wait <= 0 or cfg.max_segments < 2:
            self.app.log("参数越界：缩放/等待必须 >0，段数上限至少 2", "error")
            return

        cfg.save()
        self.app.library.set_out_dir(cfg.resolved_out_dir())
        self.app.apply_theme(self.var_theme.get())
        self.app.refresh_after_change()
        self.app.log("设置已保存", "ok")
