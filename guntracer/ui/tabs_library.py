# -*- coding: utf-8 -*-
"""宏库页：工程里的宏清单、安装状态、报告预览、一键装卸。"""

import os
import tkinter as tk
from typing import Dict, List

import ttkbootstrap as ttk

from .. import engine as engine_mod
from .. import paths, quickinput
from . import theme
from .widgets import Card


class LibraryTab(ttk.Frame):
    COLUMNS = ("name", "rpm", "seg", "blocks", "scale", "key", "state")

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
        ttk.Button(toolbar, text="刷新", bootstyle="secondary-outline",
                   command=self.refresh).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="打开工程目录", bootstyle="secondary-outline",
                   command=self._open_out_dir).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="打开 QuickInput 目录", bootstyle="secondary-outline",
                   command=self._open_qi_dir).pack(side="left")
        self.var_count = tk.StringVar(value="")
        ttk.Label(toolbar, textvariable=self.var_count, style="Muted.TLabel").pack(side="right")

        self.tree = ttk.Treeview(self, columns=self.COLUMNS, show="headings", height=16)
        headings = {"name": ("宏名", 190), "rpm": ("射速", 70), "seg": ("每发分段", 80),
                    "blocks": ("补偿段", 70), "scale": ("缩放 X/Y", 100),
                    "key": ("触发键", 90), "state": ("状态", 110)}
        for col, (title, width) in headings.items():
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor="center" if col != "name" else "w")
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
        row1 = ttk.Frame(acts)
        ttk.Button(row1, text="安装/覆盖", bootstyle="info",
                   command=self._install).pack(side="left", padx=(0, 4), fill="x", expand=True)
        ttk.Button(row1, text="卸载", bootstyle="secondary-outline",
                   command=self._uninstall).pack(side="left", fill="x", expand=True)
        acts.add_full(row1)
        row2 = ttk.Frame(acts)
        ttk.Button(row2, text="设为引擎当前", bootstyle="success-outline",
                   command=self._use_in_engine).pack(side="left", padx=(0, 4), fill="x", expand=True)
        ttk.Button(row2, text="打开报告", bootstyle="secondary-outline",
                   command=self._open_report).pack(side="left", fill="x", expand=True)
        acts.add_full(row2)
        row3 = ttk.Frame(acts)
        ttk.Button(row3, text="删除工程文件", bootstyle="danger-outline",
                   command=self._delete).pack(side="left", fill="x", expand=True)
        acts.add_full(row3)

        self.var_detail = tk.StringVar(value="选中一个宏看详情")
        ttk.Label(right, textvariable=self.var_detail, style="Muted.TLabel",
                  justify="left", wraplength=380).grid(row=1, column=0, sticky="ew", pady=6)

        report_box = ttk.Labelframe(right, text=" 生成报告 ", padding=6)
        report_box.grid(row=2, column=0, sticky="nsew")
        report_box.rowconfigure(0, weight=1)
        report_box.columnconfigure(0, weight=1)
        self.report_text = tk.Text(report_box, wrap="word", bd=0, height=12,
                                   font=(theme.UI_FONT, 9),
                                   background=self.app.style.colors.inputbg,
                                   foreground=self.app.style.colors.fg)
        self.report_text.grid(row=0, column=0, sticky="nsew")
        rscroll = ttk.Scrollbar(report_box, orient="vertical", command=self.report_text.yview)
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
            if not record.valid:
                state = "文件损坏"
            elif record.installed and record.stale:
                state = "已装(旧)"
            elif record.installed:
                state = "已安装"
            else:
                state = "未安装"
            self.tree.insert("", "end", iid=record.name, values=(
                record.name,
                f"{record.rpm:g}" if record.rpm else "—",
                record.segments or "—",
                record.blocks or "—",
                f"{record.scale_x:g}/{record.scale_y:g}" if record.scale_x else "—",
                engine_mod.vk_name(record.trigger_vk),
                state,
            ))
            self._by_name[record.name] = record

        self.var_count.set(f"共 {len(self._records)} 个 · 已装 "
                           f"{sum(1 for r in self._records if r.installed)} 个")
        if selected and selected in self._by_name:
            self.tree.selection_set(selected)
            self._on_select()
        elif self._records:
            first = self._records[0].name
            self.tree.selection_set(first)
            self._on_select()
        else:
            self._set_report("")
            self.var_detail.set("还没有生成过宏。去「制作宏」页生成第一个。")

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
        if record.image:
            parts.append(f"源图 {record.image}")
        if record.created:
            parts.append(f"生成于 {record.created}")
        if record.installed_path:
            parts.append(f"安装位置 {record.installed_path}")
        self.var_detail.set(" · ".join(parts))
        self._set_report(self.app.library.read_report(record.name))

    def _set_report(self, text: str) -> None:
        self.report_text.configure(state="normal")
        self.report_text.delete("1.0", "end")
        self.report_text.insert("1.0", text or "（这个宏没有报告文件）")
        self.report_text.configure(state="disabled")

    # ------------------------------------------------------------ 动作
    def _require_selection(self):
        record = self._selected()
        if record is None:
            self.app.log("先在列表里选一个宏", "warn")
        return record

    def _install(self) -> None:
        record = self._require_selection()
        if record is None:
            return
        root = self.app.qi_root
        if not root:
            self.app.log("没找到 QuickInput 目录，去「设置」里指定", "error")
            return
        try:
            macro = quickinput.load_macro_file(record.json_path)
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
        record = self._require_selection()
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
        record = self._require_selection()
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

    def _use_in_engine(self) -> None:
        record = self._require_selection()
        if record is None:
            return
        self.app.tab_engine.select_macro(record.name)
        self.app.notebook.select(self.app.tab_engine)
        self.app.log(f"引擎已选用 {record.name}")

    def _open_report(self) -> None:
        record = self._require_selection()
        if record is None:
            return
        if os.path.isfile(record.report_path):
            os.startfile(record.report_path)  # noqa: S606
        else:
            self.app.log("没有报告文件", "warn")

    def _open_out_dir(self) -> None:
        directory = self.app.cfg.resolved_out_dir()
        os.makedirs(directory, exist_ok=True)
        quickinput.open_folder(directory)

    def _open_qi_dir(self) -> None:
        root = self.app.qi_root
        if root:
            quickinput.open_folder(root)
        else:
            self.app.log("没找到 QuickInput 目录", "warn")
