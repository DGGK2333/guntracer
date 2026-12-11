# -*- coding: utf-8 -*-
"""QuickInput 集成：目录探测、宏清单、安装/卸载（带备份）、触发键。

QuickInput 只在启动时扫 ``macro\\`` 目录，所以安装完要重开软件；本模块不做进程操作，
只负责把文件放对、把旧文件备份好，界面负责提醒。
"""

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import config as paths
from .core.macro import macro_summary

QUICKINPUT_EXE = "QuickInput.exe"
MACRO_SUBDIR = "macro"
CREATE_NO_WINDOW = 0x08000000


@dataclass
class InstalledMacro:
    name: str
    path: str
    size: int
    mtime: float
    valid: bool = True
    error: str = ""
    info: Dict[str, object] = field(default_factory=dict)

    @property
    def rpm(self) -> float:
        try:
            return float(self.info.get("rpm", 0.0))
        except (TypeError, ValueError):
            return 0.0

    @property
    def trigger_vk(self) -> int:
        try:
            return int(self.info.get("trigger_vk", 0))
        except (TypeError, ValueError):
            return 0


# ---------------------------------------------------------------- 目录


def candidate_dirs(hint: str = "") -> List[str]:
    """常见安装位置。只做发现，不写注册表。"""
    found: List[str] = []

    def add(path: str) -> None:
        if path and os.path.isdir(path) and os.path.abspath(path) not in [os.path.abspath(f) for f in found]:
            found.append(os.path.abspath(path))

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
        add(os.path.join(base, "Quickinput_2026-6-8"))
    return found


def is_root(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    return os.path.isfile(os.path.join(path, QUICKINPUT_EXE)) or os.path.isdir(macro_dir(path))


def macro_dir(root: str) -> str:
    return os.path.join(root, MACRO_SUBDIR)


def is_running() -> bool:
    """QuickInput 是否在跑（只在启动时扫目录，跑着装进去看不见）。"""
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
    if not os.path.isdir(path):
        return False
    os.startfile(path)  # noqa: S606
    return True


# ---------------------------------------------------------------- 清单


def load_macro_file(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def list_installed(root: str) -> List[InstalledMacro]:
    directory = macro_dir(root)
    out: List[InstalledMacro] = []
    if not os.path.isdir(directory):
        return out
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return out
    for entry in entries:
        if not entry.is_file() or not entry.name.lower().endswith(".json"):
            continue
        stat = entry.stat()
        item = InstalledMacro(name=os.path.splitext(entry.name)[0], path=entry.path,
                              size=stat.st_size, mtime=stat.st_mtime)
        try:
            macro = load_macro_file(entry.path)
            if macro.get("type") != "QuickInputMacro":
                item.valid = False
                item.error = "不是 QuickInput 宏（type 不符）"
            else:
                item.info = macro_summary(macro)
        except (OSError, ValueError) as exc:
            item.valid = False
            item.error = f"JSON 解析失败: {exc}"
        out.append(item)
    out.sort(key=lambda m: m.name.lower())
    return out


# ---------------------------------------------------------------- 安装


def _backup(src: str, name: str) -> str:
    directory = paths.backup_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = os.path.join(directory, f"{name}.{stamp}.json")
    shutil.copy2(src, dst)
    return dst


def install(macro: dict, name: str, root: str, backup: bool = True) -> Dict[str, object]:
    """把宏写进 QuickInput 宏目录。同名旧文件先备份。"""
    if not is_root(root):
        raise RuntimeError(f"QuickInput 目录无效: {root}")
    directory = macro_dir(root)
    os.makedirs(directory, exist_ok=True)

    payload = dict(macro)
    payload["name"] = name
    target = os.path.join(directory, name + ".json")

    backup_path = ""
    if os.path.exists(target) and backup:
        backup_path = _backup(target, name)

    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, target)
    return {"path": target, "backup": backup_path, "overwrote": bool(backup_path)}


def uninstall(name: str, root: str, backup: bool = True) -> Dict[str, object]:
    target = os.path.join(macro_dir(root), name + ".json")
    if not os.path.isfile(target):
        raise RuntimeError(f"宏不存在: {name}")
    backup_path = _backup(target, name) if backup else ""
    os.remove(target)
    return {"backup": backup_path}


def set_trigger(macro: dict, vk: int) -> dict:
    macro = dict(macro)
    macro["key"] = int(vk)
    macro["key1"] = int(vk)
    return macro


def sanitize_name(name: str) -> str:
    """宏名进文件名，去掉 Windows 非法字符。"""
    bad = '\\/:*?"<>|'
    cleaned = "".join("_" if ch in bad else ch for ch in name).strip().strip(".")
    return cleaned or "macro"
