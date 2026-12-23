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


def _clean_path(path: str) -> str:
    """去掉引号/空白，展开 %ENV% 与 ~。"""
    text = str(path or "").strip().strip('"').strip("'")
    if not text:
        return ""
    return os.path.expandvars(os.path.expanduser(text))


def quickinput_exe(directory: str) -> str:
    """目录里的 QuickInput 可执行文件（大小写、QuickInput_x64 这类变体都认）。"""
    try:
        for entry in sorted(os.scandir(directory), key=lambda e: e.name.lower()):
            name = entry.name.lower()
            if entry.is_file() and name.endswith(".exe") and name.startswith("quickinput"):
                return entry.path
    except OSError:
        pass
    return ""


def is_root(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    return bool(quickinput_exe(path)) or os.path.isdir(macro_dir(path))


def normalize_root(path: str) -> str:
    """把用户/探测给的路径规整成 QuickInput 根目录。

    支持直接粘贴：根目录、QuickInput.exe 本体、macro 子目录、
    以及「里面装着 QuickInput 文件夹」的上一级目录。
    认不出 QuickInput 时返回规整后的目录本身（调用方再用 is_root 判定并提示）。
    """
    text = _clean_path(path)
    if not text:
        return ""
    if os.path.isfile(text):
        text = os.path.dirname(text)
    if not os.path.isdir(text):
        return ""
    text = os.path.abspath(text)
    if is_root(text):
        return text
    if os.path.basename(os.path.normpath(text)).lower() == MACRO_SUBDIR:
        parent = os.path.dirname(os.path.normpath(text))
        if os.path.isdir(parent) and is_root(parent):
            return os.path.abspath(parent)
    try:
        for entry in sorted(os.scandir(text), key=lambda e: e.name.lower()):
            if not entry.is_dir():
                continue
            if "quickinput" in entry.name.lower() or quickinput_exe(entry.path):
                if is_root(entry.path):
                    return os.path.abspath(entry.path)
    except OSError:
        pass
    return text


def _registry_dirs() -> List[str]:
    """从注册表找 QuickInput 安装位置（卸载项 + App Paths），找不到就返回空表。"""
    try:
        import winreg
    except Exception:  # noqa: BLE001  非 Windows 或受限环境
        return []
    found: List[str] = []

    def add_candidate(raw: str) -> None:
        raw = str(raw or "").split(",")[0].strip().strip('"')
        if not raw:
            return
        path = raw if os.path.isdir(raw) else os.path.dirname(raw)
        if path:
            found.append(path)

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(
                    hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\QuickInput.exe") as key:
                add_candidate(str(winreg.QueryValueEx(key, "")[0]))
        except OSError:
            pass
        for sub in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                with winreg.OpenKey(hive, sub) as root:
                    count = min(winreg.QueryInfoKey(root)[0], 400)
                    for i in range(count):
                        try:
                            name = winreg.EnumKey(root, i)
                            with winreg.OpenKey(root, name) as item:
                                def val(field):
                                    try:
                                        return str(winreg.QueryValueEx(item, field)[0])
                                    except OSError:
                                        return ""
                                if "quickinput" not in val("DisplayName").lower():
                                    continue
                                for field in ("InstallLocation", "DisplayIcon", "UninstallString"):
                                    add_candidate(val(field))
                        except OSError:
                            continue
            except OSError:
                continue
    return found


_CAND_CACHE: Dict[str, object] = {"key": None, "at": 0.0, "res": []}
_CAND_TTL = 2.0


def candidate_dirs(hint: str = "") -> List[str]:
    """常见安装位置。只做发现，不写注册表、不改系统。

    顺序：用户自定义路径 → 桌面 QuickInput* 文件夹 → 常见安装目录 →
    各盘符根目录/Tools → PATH → 注册表卸载项/App Paths。
    """
    key = _clean_path(hint)
    now = time.monotonic()
    if _CAND_CACHE["key"] == key and now - float(_CAND_CACHE["at"]) < _CAND_TTL:
        return list(_CAND_CACHE["res"])  # type: ignore[arg-type]

    found: List[str] = []
    seen = set()

    def add(path: str) -> None:
        if not path:
            return
        root = normalize_root(path)
        if not root or not is_root(root):
            return
        norm = os.path.normcase(os.path.abspath(root))
        if norm not in seen:
            seen.add(norm)
            found.append(os.path.abspath(root))

    add(hint or "")
    home = os.path.expanduser("~")
    desktop = os.path.join(home, "Desktop")
    if os.path.isdir(desktop):
        try:
            for entry in sorted(os.scandir(desktop), key=lambda e: e.name.lower()):
                if entry.is_dir() and "quickinput" in entry.name.lower():
                    add(entry.path)
        except OSError:
            pass
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", ""),
                 os.environ.get("ProgramFiles(x86)", ""), home):
        if base:
            add(os.path.join(base, "QuickInput"))
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        drive = f"{letter}:\\"
        if os.path.isdir(drive):
            add(os.path.join(drive, "QuickInput"))
            add(os.path.join(drive, "Tools", "QuickInput"))
    which = shutil.which("QuickInput") or shutil.which("QuickInput.exe")
    if which:
        add(os.path.dirname(which))
    for path in _registry_dirs():
        add(path)

    _CAND_CACHE.update(key=key, at=now, res=list(found))
    return found


def launch(root: str) -> bool:
    exe = quickinput_exe(root) if root and os.path.isdir(root) else ""
    if not exe:
        exe = os.path.join(root or "", QUICKINPUT_EXE)
    if not os.path.isfile(exe):
        return False
    os.startfile(exe)  # noqa: S606
    return True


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
