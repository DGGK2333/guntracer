# -*- coding: utf-8 -*-
"""宏文件层：读写、校验、清洗名字。

**这一层不认识 QuickInput**，也不认识任何宿主程序。它只处理「一个 JSON 文件是不是一条宏」。
引擎、宏库、批处理全都只依赖这里，所以去掉任何第三方软件都不影响本工具工作。

宏的字段与动作语义见 docs/算法说明.md；本工具产出的 JSON 恰好能被 QuickInput 读取，
那是**输出格式的兼容性**，不是运行时依赖。
"""

import json
import os
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional

from .macro import END_TYPE, BLOCK_TYPE, macro_summary

MACRO_TYPE = "QuickInputMacro"
ILLEGAL_CHARS = '\\/:*?"<>|'


@dataclass
class MacroFile:
    """磁盘上的一条宏。"""

    name: str
    path: str
    size: int = 0
    mtime: float = 0.0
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


def sanitize_name(name: str) -> str:
    """宏名要进文件名：去掉 Windows 非法字符，去掉首尾空白与结尾的点。"""
    cleaned = "".join("_" if ch in ILLEGAL_CHARS else ch for ch in str(name))
    cleaned = cleaned.strip().strip(".")
    return cleaned or "macro"


def load_macro(path: str) -> dict:
    """读一条宏。不校验类型——调用方可能想读别的 JSON。"""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def dump_macro(macro: dict, path: str, name: Optional[str] = None) -> None:
    """原子写：先写 .tmp 再替换，避免断电/崩溃留下半个宏。"""
    payload = dict(macro)
    if name is not None:
        payload["name"] = name
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def is_macro(macro: dict) -> bool:
    """结构校验：类型标记、动作序列、末动作。

    只做「能不能被回放」的判断，不猜字段含义——字段语义由 core.macro 负责。
    """
    if not isinstance(macro, dict):
        return False
    if macro.get("type") != MACRO_TYPE:
        return False
    actions = macro.get("actions")
    if not isinstance(actions, list) or not actions:
        return False
    if actions[-1].get("type") != END_TYPE:
        return False
    return any(action.get("type") == BLOCK_TYPE for action in actions)


def describe(path: str) -> MacroFile:
    """读一个文件并给出可显示的信息。坏文件不抛异常，标 valid=False。"""
    name = os.path.splitext(os.path.basename(path))[0]
    item = MacroFile(name=name, path=path)
    try:
        stat = os.stat(path)
        item.size = stat.st_size
        item.mtime = stat.st_mtime
    except OSError as exc:
        item.valid = False
        item.error = f"读不到文件: {exc}"
        return item
    try:
        macro = load_macro(path)
    except (OSError, ValueError) as exc:
        item.valid = False
        item.error = f"JSON 解析失败: {exc}"
        return item
    if not is_macro(macro):
        item.valid = False
        item.error = "不是可回放的宏（类型或结构不符）"
        return item
    item.info = macro_summary(macro)
    return item


def iter_macros(directory: str) -> Iterator[MacroFile]:
    """遍历目录下的宏文件，按名字排序。"""
    if not os.path.isdir(directory):
        return
    try:
        names = sorted(os.listdir(directory), key=str.lower)
    except OSError:
        return
    for filename in names:
        if filename.lower().endswith(".json"):
            yield describe(os.path.join(directory, filename))


def list_macros(directory: str) -> List[MacroFile]:
    return list(iter_macros(directory))


def set_trigger(macro: dict, vk: int) -> dict:
    """改触发键（宏内同时有 key 与 key1 两个字段，两者都得改）。"""
    updated = dict(macro)
    updated["key"] = int(vk)
    updated["key1"] = int(vk)
    return updated
