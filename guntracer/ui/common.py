# -*- coding: utf-8 -*-
"""页签共用的构建件。

四个页签原本各写一遍「标签 + 控件 + 提示」的三行样板、各自的数字解析、
各自的打开目录逻辑。集中到这里后，页签里只剩数据与行为。
"""

import os
import tkinter as tk
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

import ttkbootstrap as ttk

from .. import engine, quickinput
from . import theme


# ---------------------------------------------------------------- 数值


def num(var, default: float) -> float:
    """宽松解析：空串/非法值退回默认，不抛异常（界面上手滑不该炸）。"""
    try:
        text = str(var.get()).strip().replace(",", ".")
        return float(text) if text else default
    except (TypeError, ValueError):
        return default


def num_or_none(var) -> Optional[float]:
    value = num(var, 0.0)
    return value if value > 0 else None


def int_num(var, default: int) -> int:
    return int(num(var, default))


# ---------------------------------------------------------------- 文件夹


def open_folder(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    os.startfile(path)  # noqa: S606
    return True


def open_file(path: str) -> bool:
    if not path or not os.path.isfile(path):
        return False
    os.startfile(path)  # noqa: S606
    return True


def qi_open(host, what: str = "root") -> None:
    """打开/启动 QuickInput，失败写进日志而不是弹窗。"""
    root = host.qi_root
    if what == "launch":
        if root and quickinput.is_root(root):
            quickinput.launch(root)
            host.log("已启动 QuickInput")
        else:
            host.log("先指定有效的 QuickInput 目录", "error")
        return
    if not open_folder(root):
        host.log("QuickInput 目录无效，没法打开", "warn")


# ---------------------------------------------------------------- 表单


class Field:
    """一个表单字段的声明。``kind`` 决定用哪种控件。"""

    __slots__ = ("label", "var", "kind", "hint", "values", "width", "on_change")

    def __init__(self, label: str, var, kind: str = "entry", hint: str = "",
                 values: Sequence[str] = (), width: int = 10,
                 on_change: Optional[Callable[[], None]] = None):
        self.label = label
        self.var = var
        self.kind = kind
        self.hint = hint
        self.values = list(values)
        self.width = width
        self.on_change = on_change

    def widget(self, master):
        if self.kind == "combo":
            box = ttk.Combobox(master, textvariable=self.var, state="readonly",
                               values=self.values)
            if self.on_change:
                box.bind("<<ComboboxSelected>>", lambda _e: self.on_change())
            return box
        if self.kind == "check":
            return ttk.Checkbutton(master, text=self.hint, variable=self.var,
                                   bootstyle="round-toggle")
        if self.kind == "key":
            return None       # 由 KeyCapture 单独处理
        entry = ttk.Entry(master, textvariable=self.var, width=self.width)
        if self.on_change:
            entry.bind("<KeyRelease>", lambda _e: self.on_change())
        return entry


def build_form(card, fields: Iterable[Field], two_col: bool = False) -> None:
    """把字段铺进 Card：单列「标签 + 控件（+提示）」，或两列并排。"""
    pending: List[Field] = []
    for field in fields:
        if two_col:
            pending.append(field)
            if len(pending) == 2:
                left, right = pending
                card.add_row_pair(left.label, left.widget(card), right.label,
                                  right.widget(card))
                pending = []
            continue
        if field.kind == "check":
            card.add_full(field.widget(card))
            continue
        widget = field.widget(card)
        card.add(field.label, widget, hint=field.hint)
    if pending:
        card.add_row_pair(pending[0].label, pending[0].widget(card), "", ttk.Frame(card))


# ---------------------------------------------------------------- 面板


class WarnPanel(tk.Text):
    """只读的警告/结论区。空 = 绿色「没有警告」，有 = 黄色逐条。"""

    def __init__(self, master, height: int = 4, **kwargs):
        super().__init__(master, height=height, wrap="word", bd=0,
                         font=(theme.UI_FONT, 9),
                         background=master.winfo_toplevel().style.colors.inputbg,
                         foreground=master.winfo_toplevel().style.colors.fg, **kwargs)
        self.configure(state="disabled")
        self.tag_configure("ok", foreground=theme.COLOR_OK)
        self.tag_configure("warn", foreground=theme.COLOR_WARN)
        self.tag_configure("err", foreground=theme.COLOR_ERR)

    def show(self, lines: Sequence[str], empty_text: str = "没有警告。",
             level: str = "warn") -> None:
        self.configure(state="normal")
        self.delete("1.0", "end")
        if lines:
            self.insert("end", "\n".join(f"· {line}" for line in lines) + "\n")
            self.tag_add(level, "1.0", "end")
        else:
            self.insert("end", empty_text)
            self.tag_add("ok", "1.0", "end")
        self.configure(state="disabled")


class InfoLabel(ttk.Label):
    """多行灰色说明，宽度自动换行。"""

    def __init__(self, master, text: str = "", wrap: int = 440, **kwargs):
        self._var = tk.StringVar(value=text)
        super().__init__(master, textvariable=self._var, style="Muted.TLabel",
                         justify="left", wraplength=wrap, **kwargs)

    def set(self, text: str) -> None:
        self._var.set(text)

    def get(self) -> str:
        return self._var.get()


def action_row(master, specs: Sequence[Tuple[str, str, Callable]]) -> ttk.Frame:
    """一排按钮：[(文本, bootstyle, 回调), ...]，等宽平铺。"""
    frame = ttk.Frame(master)
    for index, (text, style, command) in enumerate(specs):
        pad = (0, 6) if index < len(specs) - 1 else (0, 0)
        ttk.Button(frame, text=text, bootstyle=style, command=command).pack(
            side="left", fill="x", expand=True, padx=pad)
    return frame


def key_capture(master, vk: int, on_change) -> "ttk.Frame":
    from .widgets import KeyCapture

    return KeyCapture(master, vk=vk, on_change=on_change)


def vk_text(vk: int) -> str:
    return engine.vk_name(vk)
