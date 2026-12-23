# -*- coding: utf-8 -*-
"""宏库页：工程里的宏清单、安装状态、报告预览、一键装卸。"""

import os
import tkinter as tk
from typing import Dict, List

import ttkbootstrap as ttk

from .. import quickinput
from ..core import store
from . import common, theme
from .widgets import Card

COLUMNS = (("name", "宏名", 190, "w"), ("rpm", "射速", 70, "center"),
           ("seg", "每发分段", 80, "center"), ("blocks", "补偿段", 70, "center"),
           ("scale", "缩放 X/Y", 100, "center"), ("gain", "倍率", 110, "center"),
           ("key", "触发键", 90, "center"),
           ("state", "状态", 110, "center"))


class LibraryTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(8, 8))
        self.app = app
        self._records: List = []
        self._by_name: Dict[str, object] = {}

        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=3)
        self.columnconfigure(1, weight=2)

        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        for text, command in (("刷新", self.refresh),
                              ("打开工程目录", self._open_out_dir),
                              ("打开 QuickInput 目录", lambda: common.qi_open(self.app))):
            ttk.Button(toolbar, text=text, bootstyle="secondary-outline",
                       command=command).pack(side="left", padx=(0, 4))
        self.var_count = tk.StringVar(value="")
        ttk.Label(toolbar, textvariable=self.var_count,
                  style="Muted.TLabel").pack(side="right")

        self.tree = ttk.Treeview(self, columns=[c[0] for c in COLUMNS],
                                 show="headings", height=16)
        for key, title, width, anchor in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor=anchor)
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda _e: self._use_in_engine())
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        scroll.grid(row=1, column=0, sticky="nse", padx=(0, 8))
        self.tree.configure(yscrollcommand=scroll.set)

        right = ttk.Frame(self)
        right.grid(row=1, column=1, sticky="nsew")
        right.rowconfigure(2, weight=1)
        right.columnconfigure(0, weight=1)

        acts = Card(right, "操作")
        acts.grid(row=0, column=0, sticky="ew")
        acts.add_full(common.action_row(acts, [
            ("一键上机", "success", self._activate),
            ("打开报告", "secondary-outline", self._open_report),
        ]))
        acts.add_full(common.action_row(acts, [
            ("装进 QuickInput（可选）", "secondary-outline", self._install),
            ("从 QuickInput 卸载", "secondary-outline", self._uninstall),
        ]))
        acts.add_full(common.action_row(acts, [
            ("删除工程文件", "danger-outline", self._delete),
        ]))

        self._detail = common.InfoLabel(right, "选中一个宏看详情", wrap=380)
        self._detail.grid(row=1, column=0, sticky="ew", pady=6)

        box = ttk.Labelframe(right, text=" 生成报告 ", padding=6)
        box.grid(row=2, column=0, sticky="nsew")
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        self.report_text = tk.Text(box, wrap="word", bd=0, height=12,
                                   font=(theme.UI_FONT, 9),
                                   background=self.app.style.colors.inputbg,
                                   foreground=self.app.style.colors.fg)
        self.report_text.grid(row=0, column=0, sticky="nsew")
        rscroll = ttk.Scrollbar(box, orient="vertical", command=self.report_text.yview)
        rscroll.grid(row=0, column=1, sticky="ns")
        self.report_text.configure(yscrollcommand=rscroll.set, state="disabled")

    # ------------------------------------------------------------ 数据
    def refresh(self) -> None:
        try:
            self._records = self.app.library.scan(self.app.qi_root)
        except Exception as exc:  # noqa: BLE001
            self.app.log(f"宏库扫描失败: {exc}", "warn")
            self._records = []

        selected = self._selected_name()
        self.tree.delete(*self.tree.get_children())
        self._by_name.clear()
        for record in self._records:
            self.tree.insert("", "end", iid=record.name,
                             values=self._row_values(record))
            self._by_name[record.name] = record

        self.var_count.set(f"共 {len(self._records)} 个 · 已装 "
                           f"{sum(1 for r in self._records if r.installed)} 个")
        target = selected if selected in self._by_name else (
            self._records[0].name if self._records else None)
        if target:
            self.tree.selection_set(target)
            self._on_select()
        else:
            self._set_report("")
            self._detail.set("还没有生成过宏。去「制作宏」页生成第一个。")

    def _row_values(self, record) -> tuple:
        if not record.valid:
            state = "文件损坏"
        elif record.installed and record.stale:
            state = "已装(旧)"
        elif record.installed:
            state = "已安装"
        else:
            state = "未安装"
        return (record.name,
                f"{record.rpm:g}" if record.rpm else "—",
                record.segments or "—",
                record.blocks or "—",
                f"{record.scale_x:g}/{record.scale_y:g}" if record.scale_x else "—",
                self._gain_text(record.name),
                common.vk_text(record.trigger_vk), state)

    def _gain_text(self, name: str) -> str:
        """该宏自带的手感倍率。有锁定比例就一并显示。"""
        from ..library import gain_from_dict

        gain = gain_from_dict(self.app.library.gain_for(name))
        if gain.is_identity():
            return "—"
        if gain.lock and gain.ratio:
            return f"Y×{gain.y_factor:g} 锁{gain.ratio:g}"
        return f"X×{gain.x_factor:g} Y×{gain.y_factor:g}"

    def _selected_name(self):
        selection = self.tree.selection()
        return selection[0] if selection else None

    def _selected(self):
        name = self._selected_name()
        return self._by_name.get(name) if name else None

    def _on_select(self, _event=None) -> None:
        record = self._selected()
        if record is None:
            return
        parts = [f"射速 {record.rpm:g} 发/分", f"{record.blocks} 段 × {record.segments} 分段",
                 f"缩放 {record.scale_x:g}/{record.scale_y:g}"]
        for label, value in (("源图", record.image), ("生成于", record.created),
                             ("安装位置", record.installed_path)):
            if value:
                parts.append(f"{label} {value}")
        self._detail.set(" · ".join(parts))
        self._set_report(self.app.library.read_report(record.name))

    def _set_report(self, text: str) -> None:
        self.report_text.configure(state="normal")
        self.report_text.delete("1.0", "end")
        self.report_text.insert("1.0", text or "（这个宏没有报告文件）")
        self.report_text.configure(state="disabled")

    # ------------------------------------------------------------ 动作
    def _require(self):
        record = self._selected()
        if record is None:
            self.app.log("先在列表里选一个宏", "warn")
        return record

    def _install(self) -> None:
        record = self._require()
        if record is None:
            return
        root = self.app.qi_root
        if not root:
            self.app.log("还没指定 QuickInput 目录，无法安装", "error")
            self.app.guide_qi_setup()
            return
        try:
            macro = store.load_macro(record.json_path)
            result = quickinput.install(macro, record.name, root,
                                        backup=self.app.cfg.install_backup)
            self.app.log(f"已安装 {record.name} → {result['path']}", "ok")
            if result.get("backup"):
                self.app.log(f"旧宏已备份: {result['backup']}")
            if quickinput.is_running():
                self.app.log("QuickInput 正在运行，重开它才会读到新宏", "warn")
            self.app.refresh_status()
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            self.app.log(f"安装失败: {exc}", "error")

    def _uninstall(self) -> None:
        record = self._require()
        if record is None:
            return
        if not record.installed:
            self.app.log("这个宏没装在 QuickInput 里", "warn")
            return
        try:
            result = quickinput.uninstall(record.name, self.app.qi_root,
                                          backup=self.app.cfg.install_backup)
            self.app.log(f"已从 QuickInput 移除 {record.name}", "ok")
            if result.get("backup"):
                self.app.log(f"备份: {result['backup']}")
            self.app.refresh_status()
            self.refresh()
        except Exception as exc:  # noqa: BLE001
            self.app.log(f"卸载失败: {exc}", "error")

    def _delete(self) -> None:
        record = self._require()
        if record is None:
            return
        from tkinter import messagebox

        if not messagebox.askyesno("删除工程文件",
                                   f"删除 {record.name} 的工程文件（JSON/报告/CSV/标注图）？\n"
                                   f"QuickInput 里已安装的副本不受影响。"):
            return
        removed = self.app.library.delete_project_files(record.name)
        self.app.log(f"已删除 {len(removed)} 个文件", "ok")
        self.app.refresh_after_change()

    def _activate(self) -> None:
        record = self._require()
        if record is not None:
            self.app.activate_macro(record.name)

    def _use_in_engine(self) -> None:
        record = self._require()
        if record is None:
            return
        self.app.tab_engine.select_macro(record.name)
        self.app.notebook.select(self.app.tab_engine)
        self.app.log(f"引擎已选用 {record.name}")

    def _open_report(self) -> None:
        record = self._require()
        if record is not None and not common.open_file(record.report_path):
            self.app.log("没有报告文件", "warn")

    def _open_out_dir(self) -> None:
        directory = self.app.cfg.resolved_out_dir()
        os.makedirs(directory, exist_ok=True)
        common.open_folder(directory)
