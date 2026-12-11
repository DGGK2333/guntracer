# -*- coding: utf-8 -*-
"""通用控件：可编辑的图像画布、滚动容器、字段卡片、按键捕获、状态灯。"""

import tkinter as tk
import threading
from typing import Callable, List, Optional, Sequence, Tuple

import ttkbootstrap as ttk
from PIL import Image, ImageTk

from .. import engine
from . import theme


# ---------------------------------------------------------------- 滚动容器


class ScrolledFrame(ttk.Frame):
    """竖向滚动容器。内容放在 ``self.body``。"""

    def __init__(self, master, width: int = 380, **kwargs):
        super().__init__(master, **kwargs)
        self._canvas = tk.Canvas(self, highlightthickness=0, bd=0, width=width,
                                 bg=self._bg())
        self._bar = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._bar.set)
        self._bar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self.body = ttk.Frame(self._canvas, padding=(4, 4, 8, 8))
        self._window = self._canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body)
        self._canvas.bind("<Configure>", self._on_canvas)
        self._canvas.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self._canvas.bind("<Leave>", lambda _e: self._bind_wheel(False))

    def _bg(self) -> str:
        try:
            return self.winfo_toplevel().style.colors.bg
        except Exception:  # noqa: BLE001
            return "#1b1f2a"

    def _on_body(self, _event=None) -> None:
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas(self, event) -> None:
        self._canvas.itemconfigure(self._window, width=event.width)

    def _bind_wheel(self, active: bool) -> None:
        if active:
            self._canvas.bind_all("<MouseWheel>", self._wheel)
        else:
            self._canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event) -> None:
        self._canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")


# ---------------------------------------------------------------- 字段卡片


class Card(ttk.Labelframe):
    """带标题的参数卡片，按行排「标签 + 控件」。"""

    def __init__(self, master, title: str, **kwargs):
        kwargs.setdefault("padding", (10, 6, 10, 10))
        super().__init__(master, text=f" {title} ", **kwargs)
        self.columnconfigure(1, weight=1)
        self._row = 0

    def add(self, label: str, widget, hint: str = "") -> "Card":
        ttk.Label(self, text=label, width=9, anchor="w").grid(
            row=self._row, column=0, sticky="w", pady=3)
        widget.grid(row=self._row, column=1, sticky="ew", pady=3)
        self._row += 1
        if hint:
            ttk.Label(self, text=hint, style="Muted.TLabel", wraplength=300,
                      justify="left").grid(row=self._row, column=0, columnspan=2,
                                           sticky="w", pady=(0, 4))
            self._row += 1
        return self

    def add_full(self, widget, pady: int = 3) -> "Card":
        widget.grid(row=self._row, column=0, columnspan=2, sticky="ew", pady=pady)
        self._row += 1
        return self

    def add_row_pair(self, label_left: str, widget_left, label_right: str, widget_right) -> "Card":
        """一行两列。``in_=holder`` 不能省——控件的 master 是 Card，
        直接 ``widget.grid(...)`` 会把它 grid 进 Card 的 row=0，和射速那一行重叠。"""
        holder = ttk.Frame(self)
        holder.columnconfigure(1, weight=1)
        holder.columnconfigure(3, weight=1)
        ttk.Label(holder, text=label_left, width=5, anchor="w").grid(row=0, column=0, sticky="w")
        widget_left.grid(row=0, column=1, sticky="ew", padx=(0, 8), in_=holder)
        ttk.Label(holder, text=label_right, width=5, anchor="w").grid(row=0, column=2, sticky="w")
        widget_right.grid(row=0, column=3, sticky="ew", in_=holder)
        self.add_full(holder)
        return self


# ---------------------------------------------------------------- 折叠区


class Collapsible(ttk.Frame):
    """可折叠分组。默认收起——把不常用的字段压到一层之下，常用控件才不会被挤出屏幕。"""

    def __init__(self, master, title: str = "高级参数", expanded: bool = False):
        super().__init__(master)
        self._expanded = expanded
        self._title = title
        self._button = ttk.Button(self, bootstyle="link", command=self.toggle)
        self._button.pack(anchor="w")
        self.body = ttk.Frame(self)
        if expanded:
            self.body.pack(fill="x")
        self._refresh()

    def toggle(self) -> None:
        self._expanded = not self._expanded
        if self._expanded:
            self.body.pack(fill="x")
        else:
            self.body.pack_forget()
        self._refresh()

    def expand(self) -> None:
        if not self._expanded:
            self.toggle()

    def _refresh(self) -> None:
        mark = "▾" if self._expanded else "▸"
        self._button.configure(text=f"{mark} {self._title}")


# ---------------------------------------------------------------- 状态灯


class StatusDot(ttk.Frame):
    def __init__(self, master, text: str = "", color: str = theme.COLOR_MUTED):
        super().__init__(master)
        self._var = tk.StringVar(value=f"● {text}")
        self._label = ttk.Label(self, textvariable=self._var, foreground=color,
                                font=("Microsoft YaHei UI", 9))
        self._label.pack(side="left")

    def set(self, text: str, color: str) -> None:
        self._var.set(f"● {text}")
        self._label.configure(foreground=color)


# ---------------------------------------------------------------- 按键捕获


class KeyCapture(ttk.Frame):
    """显示当前绑定键，点「捕获」后全系统轮询下一个按键。"""

    def __init__(self, master, vk: int = 1, on_change: Optional[Callable[[int], None]] = None):
        super().__init__(master)
        self._vk = int(vk)
        self._on_change = on_change
        self._busy = False
        self._var = tk.StringVar(value=engine.vk_name(self._vk))
        self.columnconfigure(0, weight=1)
        self._entry = ttk.Entry(self, textvariable=self._var, state="readonly")
        self._entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._button = ttk.Button(self, text="捕获", width=6, bootstyle="secondary-outline",
                                  command=self._capture)
        self._button.grid(row=0, column=1)

    @property
    def vk(self) -> int:
        return self._vk

    def set_vk(self, vk: int) -> None:
        self._vk = int(vk)
        self._var.set(engine.vk_name(self._vk))

    def _capture(self) -> None:
        if self._busy:
            return
        self._busy = True
        self._button.configure(state="disabled")
        self._var.set("按键…（6 秒）")

        def worker() -> None:
            # 等按钮这次点击松开，否则会立刻抓到鼠标左键
            import time as _t
            _t.sleep(0.35)
            vk = engine.capture_vk(timeout=6.0, exclude=(0x01, 0x02))
            self.after(0, lambda: self._finish(vk))

        threading.Thread(target=worker, daemon=True).start()

    def _finish(self, vk: Optional[int]) -> None:
        self._busy = False
        self._button.configure(state="normal")
        if vk:
            self.set_vk(vk)
            if self._on_change:
                self._on_change(vk)
        else:
            self._var.set(engine.vk_name(self._vk))


# ---------------------------------------------------------------- 图像画布


class ImageCanvas(ttk.Frame):
    """着弹图预览 + 人工修正。

    左键空白处加点、左键拖已有点移动、右键点删除、滚轮缩放、中键拖动平移。
    人工修正是最后一道防线：检测漏一个点、多一个点，肉眼一看就知道，不该逼人重拍。
    """

    HANDLE_PX = 9

    def __init__(self, master, on_change: Optional[Callable[[List[Tuple[float, float]]], None]] = None,
                 on_hint: Optional[Callable[[str], None]] = None):
        super().__init__(master)
        self._on_change = on_change
        self._on_hint = on_hint

        self._image: Optional[Image.Image] = None
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._cached_key = None
        self._zoom = 1.0
        self._ox = 0.0
        self._oy = 0.0
        self._points: List[List[float]] = []      # [x, y, r]
        self._drag_index: Optional[int] = None
        self._pan_origin: Optional[Tuple[float, float]] = None
        self._pan_start: Optional[Tuple[float, float]] = None
        self._press_at: Optional[Tuple[float, float]] = None
        self._photo_size: Optional[Tuple[int, int]] = None

        self.canvas = tk.Canvas(self, bg=theme.COLOR_CANVAS_BG, highlightthickness=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<ButtonPress-1>", self._on_left_press)
        self.canvas.bind("<B1-Motion>", self._on_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_left_release)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.canvas.bind("<ButtonPress-2>", self._on_pan_press)
        self.canvas.bind("<B2-Motion>", self._on_pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self._on_pan_release)
        self.canvas.bind("<MouseWheel>", self._on_wheel)

    # ---- 数据 ----
    def set_image(self, bgr, fit: bool = True) -> None:
        import numpy as np

        if bgr is None:
            self._image = None
            self._photo_size = None
            self.redraw()
            return
        array = np.asarray(bgr)
        rgb = array[:, :, ::-1] if array.ndim == 3 else array
        self._image = Image.fromarray(rgb)
        self._photo_size = None
        self._cached_key = None
        if fit:
            self.fit()
        else:
            self.redraw()

    def set_points(self, points: Sequence) -> None:
        self._points = [[float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0]
                        for p in points]
        self.redraw()

    def get_points(self) -> List[Tuple[float, float]]:
        return [(p[0], p[1]) for p in self._points]

    # ---- 视图 ----
    def fit(self) -> None:
        self.canvas.update_idletasks()
        cw = max(self.canvas.winfo_width(), 1)
        ch = max(self.canvas.winfo_height(), 1)
        if self._image is None:
            self._zoom = 1.0
            self.redraw()
            return
        iw, ih = self._image.size
        self._zoom = max(0.2, min((cw - 24) / iw, (ch - 24) / ih))
        self._ox = (cw - iw * self._zoom) / 2
        self._oy = (ch - ih * self._zoom) / 2
        self.redraw()

    def reset_zoom(self) -> None:
        if self._image is None:
            return
        cw = max(self.canvas.winfo_width(), 1)
        ch = max(self.canvas.winfo_height(), 1)
        iw, ih = self._image.size
        self._zoom = 1.0
        self._ox = (cw - iw) / 2
        self._oy = (ch - ih) / 2
        self.redraw()

    def _on_resize(self, _event=None) -> None:
        if self._image is not None and self._photo_size is None:
            self.fit()

    def _to_image(self, cx: float, cy: float) -> Tuple[float, float]:
        return ((cx - self._ox) / self._zoom, (cy - self._oy) / self._zoom)

    def _to_canvas(self, ix: float, iy: float) -> Tuple[float, float]:
        return (ix * self._zoom + self._ox, iy * self._zoom + self._oy)

    # ---- 绘制 ----
    def redraw(self) -> None:
        self.canvas.delete("all")
        if self._image is None:
            self._cached_key = None
            self.canvas.create_text(
                max(self.canvas.winfo_width(), 200) / 2,
                max(self.canvas.winfo_height(), 200) / 2,
                text="选择一张着弹图\n（第 1 发在最下面）",
                fill=theme.COLOR_MUTED, font=(theme.UI_FONT, 11), justify="center")
            return

        iw, ih = self._image.size
        size = (max(1, int(iw * self._zoom)), max(1, int(ih * self._zoom)))
        # 底图缓存：拖动/加点时只有覆盖层变，缩放后的位图与 PhotoImage 不该每帧重建。
        # 原来每帧要 resize + 转 Tk 位图（≈5.4ms），缓存后只剩几个 create_oval（≈0.05ms）。
        key = (size, round(self._ox, 2), round(self._oy, 2))
        if self._cached_key != key or self._photo is None:
            resample = Image.NEAREST if self._zoom >= 1.5 else Image.BILINEAR
            self._photo = ImageTk.PhotoImage(self._image.resize(size, resample))
            self._cached_key = key
        self.canvas.create_image(self._ox, self._oy, image=self._photo, anchor="nw")
        self._photo_size = size

        pts = [self._to_canvas(p[0], p[1]) for p in self._points]
        if len(pts) > 1:
            flat = [c for p in pts for c in p]
            self.canvas.create_line(*flat, fill="#f7b731", width=1)
        for i, (cx, cy) in enumerate(pts):
            self.canvas.create_oval(cx - 5, cy - 5, cx + 5, cy + 5,
                                    outline="#ffffff", width=1, fill="#e35d6a")
            self.canvas.create_text(cx + 9, cy - 8, text=str(i + 1), anchor="w",
                                    fill="#ffffff", font=(theme.UI_FONT, 8))

        if self._on_hint:
            self._on_hint(f"{iw}×{ih} · 缩放 {self._zoom * 100:.0f}% · {len(self._points)} 点")

    # ---- 交互 ----
    def _hit(self, cx: float, cy: float) -> Optional[int]:
        for i, p in enumerate(self._points):
            px, py = self._to_canvas(p[0], p[1])
            if (px - cx) ** 2 + (py - cy) ** 2 <= self.HANDLE_PX ** 2:
                return i
        return None

    def _on_left_press(self, event) -> None:
        self._press_at = (event.x, event.y)
        hit = self._hit(event.x, event.y)
        if hit is not None:
            self._drag_index = hit

    def _on_left_drag(self, event) -> None:
        if self._drag_index is None:
            return
        ix, iy = self._to_image(event.x, event.y)
        ix = min(max(ix, 0), self._image.size[0] - 1) if self._image else ix
        iy = min(max(iy, 0), self._image.size[1] - 1) if self._image else iy
        self._points[self._drag_index][0] = ix
        self._points[self._drag_index][1] = iy
        self.redraw()

    def _on_left_release(self, event) -> None:
        if self._drag_index is not None:
            self._drag_index = None
            self.redraw()
            self._notify()
            return
        if self._press_at is None or self._image is None:
            return
        moved = abs(event.x - self._press_at[0]) + abs(event.y - self._press_at[1])
        self._press_at = None
        if moved > 3:
            return
        ix, iy = self._to_image(event.x, event.y)
        if 0 <= ix <= self._image.size[0] and 0 <= iy <= self._image.size[1]:
            self._points.append([ix, iy, 0.0])
            self._sort()
            self.redraw()
            self._notify()

    def _on_right_click(self, event) -> None:
        hit = self._hit(event.x, event.y)
        if hit is not None:
            del self._points[hit]
            self.redraw()
            self._notify()

    def _on_pan_press(self, event) -> None:
        self._pan_origin = (event.x, event.y)
        self._pan_start = (self._ox, self._oy)
        self.canvas.configure(cursor="fleur")

    def _on_pan_drag(self, event) -> None:
        if self._pan_origin is None or self._pan_start is None:
            return
        dx = event.x - self._pan_origin[0]
        dy = event.y - self._pan_origin[1]
        self._ox = self._pan_start[0] + dx
        self._oy = self._pan_start[1] + dy
        self.redraw()

    def _on_pan_release(self, _event) -> None:
        self._pan_origin = None
        self._pan_start = None
        self.canvas.configure(cursor="crosshair")

    def _on_wheel(self, event) -> None:
        if self._image is None:
            return
        factor = 1.15 if event.delta > 0 else 1 / 1.15
        new_zoom = min(max(self._zoom * factor, 0.2), 8.0)
        if abs(new_zoom - self._zoom) < 1e-6:
            return
        ix, iy = self._to_image(event.x, event.y)
        self._zoom = new_zoom
        self._ox = event.x - ix * self._zoom
        self._oy = event.y - iy * self._zoom
        self.redraw()

    # ---- 通知 ----
    def _sort(self) -> None:
        """按发次排序：第 1 发在最下面（y 大）。"""
        self._points.sort(key=lambda p: (-p[1], p[0]))

    def _notify(self) -> None:
        if self._on_change:
            self._on_change(self.get_points())
