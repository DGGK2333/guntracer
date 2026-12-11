# -*- coding: utf-8 -*-
"""视觉常量与小样式。基于 ttkbootstrap 主题，只补字体与几处语义色。"""

UI_FONT = "Microsoft YaHei UI"
MONO_FONT = "Consolas"

COLOR_OK = "#4fd67a"
COLOR_WARN = "#e8b64c"
COLOR_ERR = "#e35d6a"
COLOR_MUTED = "#8b93a7"
COLOR_ACCENT = "#4ea1ff"
COLOR_CANVAS_BG = "#11131a"
COLOR_GRID = "#1b1f2a"


def fonts(root):
    """把默认字体统一成中文可读的组合；返回 (ui, mono) 供个别控件用。"""
    import tkinter.font as tkfont

    ui = tkfont.Font(root=root, family=UI_FONT, size=10)
    bold = tkfont.Font(root=root, family=UI_FONT, size=10, weight="bold")
    title = tkfont.Font(root=root, family=UI_FONT, size=15, weight="bold")
    mono = tkfont.Font(root=root, family=MONO_FONT, size=9)

    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=UI_FONT, size=10)
        except Exception:  # noqa: BLE001
            pass
    return {"ui": ui, "bold": bold, "title": title, "mono": mono}
