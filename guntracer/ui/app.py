# -*- coding: utf-8 -*-
"""主窗口：顶栏状态、四个页签、全局日志。"""

import os
import time
import tkinter as tk
from typing import Optional

import ttkbootstrap as ttk

from .. import __version__, quickinput
from ..engine import vk_name as engine_name
from .. import config as paths
from ..config import Config
from ..library import Library
from . import tabs_engine, tabs_library, tabs_make, tabs_settings, theme
from .widgets import StatusDot

APP_TITLE = f"GunTracer {__version__}"


class App(ttk.Window):
    def __init__(self, cfg: Optional[Config] = None):
        self.cfg = cfg or Config.load()
        try:
            super().__init__(themename=self.cfg.theme, title=APP_TITLE)
        except Exception:  # noqa: BLE001  主题名异常时退回默认
            super().__init__(title=APP_TITLE)

        self.geometry("1280x880")
        self.minsize(1080, 720)
        self._font_cache = theme.fonts(self)
        self.style.configure("Muted.TLabel", foreground=theme.COLOR_MUTED)
        self.style.configure("Head.TLabel", font=self._font_cache["bold"])
        self.style.configure("Title.TLabel", font=self._font_cache["title"])
        self.style.configure("Mono.TLabel", font=self._font_cache["mono"])

        self.library = Library(out_dir=self.cfg.resolved_out_dir())
        self.engine = None

        self._build_header()
        self._build_tabs()
        self._build_log()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.log(f"GunTracer {__version__} 启动 · 数据目录 {paths.app_dir()}")
        self.refresh_status()

    # ------------------------------------------------------------ 构建
    def _build_header(self) -> None:
        bar = ttk.Frame(self, padding=(14, 10, 14, 6))
        bar.pack(fill="x")

        left = ttk.Frame(bar)
        left.pack(side="left")
        ttk.Label(left, text="GunTracer", style="Title.TLabel").pack(side="left")
        ttk.Label(left, text="  弹道图 → 压枪宏 · 制作与使用", style="Muted.TLabel").pack(side="left")

        right = ttk.Frame(bar)
        right.pack(side="right")
        self.dot_quickinput = StatusDot(right, "QuickInput 检测中")
        self.dot_quickinput.pack(side="left", padx=(0, 14))
        self.dot_engine = StatusDot(right, "引擎 停止", theme.COLOR_MUTED)
        self.dot_engine.pack(side="left", padx=(0, 14))
        self.dot_library = StatusDot(right, "宏 0 个")
        self.dot_library.pack(side="left")

    def _build_tabs(self) -> None:
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(0, 6))

        self.tab_make = tabs_make.MakeTab(self.notebook, self)
        self.tab_library = tabs_library.LibraryTab(self.notebook, self)
        self.tab_engine = tabs_engine.EngineTab(self.notebook, self)
        self.tab_settings = tabs_settings.SettingsTab(self.notebook, self)

        self.notebook.add(self.tab_make, text="  制作宏  ")
        self.notebook.add(self.tab_library, text="  宏库  ")
        self.notebook.add(self.tab_engine, text="  实弹引擎  ")
        self.notebook.add(self.tab_settings, text="  设置  ")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _build_log(self) -> None:
        wrapper = ttk.Frame(self, padding=(12, 0, 12, 8))
        wrapper.pack(fill="x", side="bottom")
        self.log_text = tk.Text(wrapper, height=5, wrap="word", bd=0,
                                font=self._font_cache["mono"],
                                background=self.style.colors.inputbg,
                                foreground=self.style.colors.fg,
                                insertbackground=self.style.colors.fg)
        self.log_text.pack(fill="x", side="left", expand=True)
        bar = ttk.Scrollbar(wrapper, orient="vertical", command=self.log_text.yview)
        bar.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=bar.set, state="disabled")
        self.log_text.tag_configure("warn", foreground=theme.COLOR_WARN)
        self.log_text.tag_configure("error", foreground=theme.COLOR_ERR)
        self.log_text.tag_configure("ok", foreground=theme.COLOR_OK)
        self.log_text.tag_configure("time", foreground=theme.COLOR_MUTED)

    # ------------------------------------------------------------ 服务
    def log(self, message: str, level: str = "") -> None:
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] ", "time")
        self.log_text.insert("end", message + "\n", level or ())
        # 只留最近 500 行，长会话不涨内存
        if int(self.log_text.index("end-1c").split(".")[0]) > 500:
            self.log_text.delete("1.0", "100.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    @property
    def qi_root(self) -> str:
        """QuickInput 目录。**找不到是正常状态**——本工具不需要它。

        优先用用户在设置里指定的自定义路径（支持粘贴 exe 路径 / macro 子目录 /
        上一级目录，自动规整）；没有或无效时才走自动探测。
        """
        custom = self.cfg.quickinput_dir.strip()
        if custom:
            root = quickinput.normalize_root(custom)
            if root and quickinput.is_root(root):
                return root
        found = quickinput.candidate_dirs(custom)
        return found[0] if found else ""

    def guide_qi_setup(self) -> None:
        """找不到 QuickInput 时把用户带到设置页的自定义路径入口（不弹模态框）。"""
        self.log("未找到 QuickInput：在「设置 → QuickInput」点「浏览…」"
                 "选中 QuickInput.exe 所在文件夹（或直接选 exe），选完立即生效并记住", "warn")
        try:
            self.notebook.select(self.tab_settings)
            self.tab_settings.focus_qi_entry()
        except Exception:  # noqa: BLE001
            pass

    def refresh_status(self) -> None:
        root = self.qi_root
        custom = self.cfg.quickinput_dir.strip()
        if not root:
            if custom:
                # 自定义过路径但当前目录里没有 QuickInput.exe / macro
                self.dot_quickinput.set("QuickInput 路径无效", theme.COLOR_WARN)
            else:
                # 没有 QuickInput 不是「未配置」，而是默认的独立模式
                self.dot_quickinput.set("独立引擎", theme.COLOR_OK)
        elif quickinput.is_running():
            self.dot_quickinput.set("QuickInput 运行中", theme.COLOR_MUTED)
        else:
            self.dot_quickinput.set("QuickInput 已装(未运行)", theme.COLOR_MUTED)

        engine_running = self.engine is not None and self.engine.running
        self.dot_engine.set("引擎 运行中" if engine_running else "引擎 停止",
                            theme.COLOR_OK if engine_running else theme.COLOR_MUTED)

        count = len(self.library.scan(root))
        self.dot_library.set(f"宏 {count} 个", theme.COLOR_MUTED)

    def refresh_after_change(self) -> None:
        self.library.set_out_dir(self.cfg.resolved_out_dir())
        self.refresh_status()
        for tab in (self.tab_make, self.tab_library, self.tab_engine, self.tab_settings):
            try:
                tab.refresh()
            except Exception as exc:  # noqa: BLE001  单页刷新失败不该拖垮全局
                self.log(f"刷新 {type(tab).__name__} 失败: {exc}", "warn")

    def activate_macro(self, name: str) -> bool:
        """把宏装进内置引擎并启动。这是本工具的主路径，不依赖 QuickInput。"""
        self.notebook.select(self.tab_engine)
        self.tab_engine.refresh()
        ok = self.tab_engine.start_with(name)
        if ok:
            self.log(f"已上机：{name} · 触发键 "
                     f"{engine_name(self.cfg.engine_trigger_vk)}", "ok")
        return ok

    def apply_theme(self, name: str) -> None:
        try:
            self.style.theme_use(name)
            self.cfg.theme = name
            self.cfg.save()
            self.log(f"主题切换为 {name}")
        except Exception as exc:  # noqa: BLE001
            self.log(f"切换主题失败: {exc}", "error")

    def _on_tab_changed(self, _event=None) -> None:
        try:
            current = self.notebook.index(self.notebook.select())
        except tk.TclError:
            return
        if current == 1:
            self.tab_library.refresh()
        elif current == 2:
            self.tab_engine.refresh()

    # ------------------------------------------------------------ 退出
    def _on_close(self) -> None:
        try:
            if self.engine is not None and self.engine.running:
                self.engine.stop()
            self.cfg.save()
        finally:
            self.destroy()


def run() -> int:
    import ctypes

    try:  # 高分屏下别糊
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass

    app = App()
    app.mainloop()
    return 0
