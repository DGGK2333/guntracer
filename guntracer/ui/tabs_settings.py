# -*- coding: utf-8 -*-
"""设置页：QuickInput 目录、输出目录、默认参数、主题、关于。"""

import os
import tkinter as tk
from tkinter import filedialog

import ttkbootstrap as ttk

from .. import __version__, quickinput
from .. import config as paths
from . import common
from .widgets import Card


class SettingsTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(8, 8))
        self.app = app
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)

        left, right = ttk.Frame(self), ttk.Frame(self)
        left.grid(row=0, column=0, sticky="new", padx=(0, 8))
        right.grid(row=0, column=1, sticky="new")

        # --- QuickInput
        card = Card(left, "QuickInput（可选）")
        card.pack(fill="x", pady=(0, 8))
        ttk.Label(card, text="不装也能用：宏由内置引擎执行。装它只为了宏能出现在它自己的菜单里。",
                  style="Muted.TLabel", wraplength=440, justify="left").grid(
            row=card._row, column=0, columnspan=2, sticky="w", pady=(0, 6))
        card._row += 1
        self.var_qi = tk.StringVar(value=app.cfg.quickinput_dir)
        self.var_candidates = tk.StringVar(value="")
        picker = ttk.Frame(card)
        picker.columnconfigure(0, weight=1)
        self._qi_entry = ttk.Entry(picker, textvariable=self.var_qi)
        self._qi_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(picker, text="浏览…", width=7, bootstyle="secondary-outline",
                   command=self._browse_qi).grid(row=0, column=1)
        card.add_full(picker)
        ttk.Label(card, text="每个人的安装位置不同：自动探测不到就点「浏览…」选 QuickInput.exe "
                             "所在文件夹（或直接选 exe / macro 目录），选完立即生效并记住。",
                  style="Muted.TLabel", wraplength=440, justify="left").grid(
            row=card._row, column=0, columnspan=2, sticky="w", pady=(2, 4))
        card._row += 1
        self.cand_box = ttk.Combobox(card, textvariable=self.var_candidates, state="readonly")
        self.cand_box.bind("<<ComboboxSelected>>", self._pick_candidate)
        card.add("自动探测", self.cand_box, hint="探测到的目录，选中即应用")
        card.add_full(common.action_row(card, [
            ("打开目录", "secondary-outline", lambda: common.qi_open(self.app)),
            ("启动 QuickInput", "secondary", lambda: common.qi_open(self.app, "launch")),
        ]))
        self._qi_state = common.InfoLabel(card, "", wrap=440)
        card.add_full(self._qi_state)

        # --- 输出
        card = Card(left, "输出与备份")
        card.pack(fill="x", pady=(0, 8))
        self.var_out = tk.StringVar(value=app.cfg.out_dir)
        self.var_backup = tk.BooleanVar(value=app.cfg.install_backup)
        row = ttk.Frame(card)
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.var_out).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Button(row, text="浏览…", width=7, bootstyle="secondary-outline",
                   command=self._browse_out).grid(row=0, column=1)
        card.add_full(row)
        ttk.Label(card, text=f"留空 = {paths.macros_dir()}", style="Muted.TLabel",
                  wraplength=440).grid(row=card._row, column=0, columnspan=2, sticky="w")
        card._row += 1
        common.build_form(card, [common.Field("", self.var_backup, "check",
                                              hint="安装时备份同名旧宏（推荐）")])
        ttk.Label(card, text=f"备份目录：{paths.backup_dir()}", style="Muted.TLabel",
                  wraplength=440).grid(row=card._row, column=0, columnspan=2, sticky="w")

        # --- 默认参数
        card = Card(right, "默认参数")
        card.pack(fill="x", pady=(0, 8))
        cfg = app.cfg
        self.var_rpm = tk.StringVar(value=f"{cfg.default_rpm:g}")
        self.var_sx = tk.StringVar(value=f"{cfg.scale_x:g}")
        self.var_sy = tk.StringVar(value=f"{cfg.scale_y:g}")
        self.var_min_wait = tk.StringVar(value=f"{cfg.min_wait:g}")
        self.var_cap = tk.StringVar(value=str(cfg.max_segments))
        self.var_mode = tk.StringVar(value=cfg.detection_mode)
        common.build_form(card, [common.Field("默认射速", self.var_rpm)])
        common.build_form(card, [common.Field("缩放X", self.var_sx, width=8),
                                 common.Field("缩放Y", self.var_sy, width=8)], two_col=True)
        common.build_form(card, [common.Field("最小等待", self.var_min_wait, width=8),
                                 common.Field("段数上限", self.var_cap, width=8)], two_col=True)
        self.var_mode_combo = ttk.Combobox(card, textvariable=self.var_mode, state="readonly",
                                          values=["auto", "green", "blackhat"])
        card.add("检测模式", self.var_mode_combo)

        # --- 外观
        card = Card(right, "外观")
        card.pack(fill="x", pady=(0, 8))
        self.var_theme = tk.StringVar(value=cfg.theme)
        themes = [t for t in sorted(self.app.style.theme_names()) if "dark" in t]
        card.add("主题", ttk.Combobox(card, textvariable=self.var_theme, state="readonly",
                                      values=themes), hint="立即生效并记住")
        card.add_full(common.action_row(card, [("保存设置", "success", self._save)]))

        # --- 关于
        card = Card(right, "关于")
        card.pack(fill="x")
        common.InfoLabel(card, (
            f"GunTracer {__version__}\n"
            f"弹道图 → QuickInput 压枪宏，制作与使用一体。\n"
            f"检测内核移植自 qi_macro.py（原样保留阈值与断言）。\n"
            f"数据目录：{paths.app_dir()}"
        ), wrap=440).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        card._row += 1
        card.add_full(common.action_row(card, [
            ("打开数据目录", "secondary-outline",
             lambda: common.open_folder(paths.app_dir())),
        ]))
        self.refresh()

    # ------------------------------------------------------------ 刷新
    def refresh(self) -> None:
        raw = self.var_qi.get().strip() or self.app.cfg.quickinput_dir.strip()
        candidates = quickinput.candidate_dirs(raw)
        self.cand_box.configure(values=candidates)
        root = quickinput.normalize_root(raw) if raw else self.app.qi_root
        if root and quickinput.is_root(root):
            running = "运行中" if quickinput.is_running() else "未运行"
            macros = len(quickinput.list_installed(root))
            source = "自定义目录" if raw else "自动探测"
            self._qi_state.set(f"{source}有效 · QuickInput {running} · 已扫描到 {macros} 个宏文件")
        elif raw:
            self._qi_state.set(f"路径无效：{raw}\n里面既没有 QuickInput*.exe 也没有 macro 子目录，"
                               f"请重新「浏览…」选择")
        else:
            self._qi_state.set("未找到 QuickInput —— 独立模式，功能不受影响；"
                               "要装进它请点「浏览…」指定目录")

    def focus_qi_entry(self) -> None:
        """引导用户填自定义路径时，把焦点放到目录输入框并全选。"""
        try:
            self._qi_entry.focus_set()
            self._qi_entry.selection_range(0, "end")
            self._qi_entry.icursor("end")
        except tk.TclError:
            pass

    # ------------------------------------------------------------ 事件
    def _browse_qi(self) -> None:
        start = quickinput.normalize_root(self.var_qi.get() or self.app.cfg.quickinput_dir)
        if not start or not os.path.isdir(start):
            start = os.path.expanduser("~")
        path = filedialog.askdirectory(title="选择 QuickInput 目录（含 QuickInput.exe 的那一层）",
                                       initialdir=start)
        if path:
            self._apply_qi_path(path)

    def _apply_qi_path(self, path: str) -> bool:
        """把用户选的/探测到的路径规整、校验、立即保存并生效。"""
        raw = (path or "").strip()
        if not raw:
            return False
        root = quickinput.normalize_root(raw)
        if not root or not quickinput.is_root(root):
            self._qi_state.set(f"路径无效：{raw}\n里面既没有 QuickInput*.exe 也没有 macro 子目录")
            self.app.log(f"QuickInput 目录无效（需要 QuickInput.exe 或 macro 子目录）：{raw}", "error")
            return False
        self.var_qi.set(root)
        self.app.cfg.quickinput_dir = root
        self.app.cfg.save()
        self.refresh()
        self.app.refresh_status()
        self.app.log(f"QuickInput 目录已设为 {root}", "ok")
        return True

    def _browse_out(self) -> None:
        path = filedialog.askdirectory(title="选择宏输出目录")
        if path:
            self.var_out.set(path)

    def _pick_candidate(self, _event=None) -> None:
        path = self.var_candidates.get()
        if path:
            self._apply_qi_path(path)

    def _save(self) -> None:
        cfg = self.app.cfg
        raw_qi = self.var_qi.get().strip()
        if raw_qi:
            root = quickinput.normalize_root(raw_qi)
            if not root or not quickinput.is_root(root):
                self.app.log(f"QuickInput 目录无效（需要 QuickInput.exe 或 macro 子目录）：{raw_qi}",
                             "error")
                self.refresh()
                return
            cfg.quickinput_dir = root
            self.var_qi.set(root)
        else:
            cfg.quickinput_dir = ""
        cfg.out_dir = self.var_out.get().strip()
        cfg.install_backup = bool(self.var_backup.get())
        cfg.detection_mode = self.var_mode.get()
        cfg.default_rpm = common.num(self.var_rpm, cfg.default_rpm)
        cfg.scale_x = common.num(self.var_sx, cfg.scale_x)
        cfg.scale_y = common.num(self.var_sy, cfg.scale_y)
        cfg.min_wait = common.num(self.var_min_wait, cfg.min_wait)
        cfg.max_segments = common.int_num(self.var_cap, cfg.max_segments)
        if cfg.scale_x <= 0 or cfg.scale_y <= 0 or cfg.min_wait <= 0 or cfg.max_segments < 2:
            self.app.log("参数越界：缩放/等待必须 >0，段数上限至少 2", "error")
            return
        cfg.save()
        self.app.library.set_out_dir(cfg.resolved_out_dir())
        self.app.apply_theme(self.var_theme.get())
        self.app.refresh_after_change()
        self.app.log("设置已保存", "ok")
