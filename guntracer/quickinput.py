# -*- coding: utf-8 -*-
"""QuickInput 集成 —— **完全可选**。

本工具不依赖 QuickInput 也能完整工作：内置引擎用 ``SendInput`` 直接回放宏，
宏文件由 ``core.store`` 读写。这个模块只在「你碰巧也装了 QuickInput，想让宏出现在
它的菜单里」时才会被用到。

因此：所有函数都容忍 QuickInput 不存在（返回 False / 空列表 / 抛可读错误），
界面在找不到它时应当正常降级，而不是报错或变灰不可用。
"""

import os
import shutil
import subprocess
import time
from typing import Dict, List

from . import config as paths
from .core import store

QUICKINPUT_EXE = "QuickInput.exe"
MACRO_SUBDIR = "macro"
CREATE_NO_WINDOW = 0x08000000

# 兼容旧调用点
InstalledMacro = store.MacroFile
load_macro_file = store.load_macro
sanitize_name = store.sanitize_name
set_trigger = store.set_trigger


def candidate_dirs(hint: str = "") -> List[str]:
    """常见安装位置。只做发现，不写注册表、不改系统。"""
    found: List[str] = []

    def add(path: str) -> None:
        if path and os.path.isdir(path):
            abs_path = os.path.abspath(path)
            if abs_path not in [os.path.abspath(f) for f in found]:
                found.append(abs_path)

    add(hint or "")
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(desktop):
        try:
            for entry in sorted(os.scandir(desktop), key=lambda e: e.name.lower()):
                if entry.is_dir() and "quickinput" in entry.name.lower():
                    add(entry.path)
        except OSError:
            pass
    for base in ("C:\\", "D:\\", "E:\\", "F:\\"):
        add(os.path.join(base, "QuickInput"))
    return [d for d in found if is_root(d)]


def is_root(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    return os.path.isfile(os.path.join(path, QUICKINPUT_EXE)) or os.path.isdir(macro_dir(path))


def macro_dir(root: str) -> str:
    return os.path.join(root, MACRO_SUBDIR)


def is_running() -> bool:
    """QuickInput 是否在跑（它只在启动时扫目录，跑着装进去看不见）。"""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {QUICKINPUT_EXE}", "/NH"],
            capture_output=True, text=True, timeout=6, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return QUICKINPUT_EXE.lower() in (out.stdout or "").lower()


def launch(root: str) -> bool:
    exe = os.path.join(root, QUICKINPUT_EXE)
    if not os.path.isfile(exe):
        return False
    os.startfile(exe)  # noqa: S606
    return True


def open_folder(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    os.startfile(path)  # noqa: S606
    return True


def list_installed(root: str) -> List[store.MacroFile]:
    return store.list_macros(macro_dir(root))


def _backup(src: str, name: str) -> str:
    directory = paths.backup_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(directory, f"{name}.{stamp}.json")
    shutil.copy2(src, dst)
    return dst


def install(macro: dict, name: str, root: str, backup: bool = True) -> Dict[str, object]:
    """把宏写进 QuickInput 宏目录。同名旧文件先备份。

    QuickInput 会扫 ``macro\\`` 下**所有** .json，所以这里只写这一个文件，
    不旁挂任何元数据（元数据在 %APPDATA%\\GunTracer\\library.json）。
    """
    if not is_root(root):
        raise RuntimeError(f"QuickInput 目录无效: {root}")
    directory = macro_dir(root)
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, name + ".json")

    backup_path = ""
    if os.path.exists(target) and backup:
        backup_path = _backup(target, name)

    store.dump_macro(macro, target, name=name)
    return {"path": target, "backup": backup_path, "overwrote": bool(backup_path)}


def uninstall(name: str, root: str, backup: bool = True) -> Dict[str, object]:
    target = os.path.join(macro_dir(root), name + ".json")
    if not os.path.isfile(target):
        raise RuntimeError(f"宏不存在: {name}")
    backup_path = _backup(target, name) if backup else ""
    os.remove(target)
    return {"backup": backup_path}
