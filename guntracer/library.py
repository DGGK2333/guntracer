# -*- coding: utf-8 -*-
"""宏工程库：管理本工具生成的宏（元数据 + 文件 + 安装状态）。

为什么元数据不写进宏 JSON：QuickInput 会扫 ``macro\\`` 下**所有** .json，
多塞字段或旁挂一个 ``.meta.json`` 都会变成它眼里的坏宏。所以元数据一律留在
``%APPDATA%\\GunTracer\\library.json``，宏文件保持纯净。
"""

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import config as paths
from .core import store
from .core.pipeline import BuildPlan


@dataclass
class MacroRecord:
    name: str
    json_path: str = ""
    report_path: str = ""
    csv_path: str = ""
    png_path: str = ""
    rpm: float = 0.0
    blocks: int = 0
    segments: int = 0
    scale_x: float = 0.0
    scale_y: float = 0.0
    trigger_vk: int = 0
    image: str = ""
    created: str = ""
    installed: bool = False
    installed_path: str = ""
    stale: bool = False          # 已装副本与工程文件内容不同
    valid: bool = True


class Library:
    def __init__(self, store_path: Optional[str] = None, out_dir: Optional[str] = None):
        self.store_path = store_path or paths.library_path()
        self.out_dir = out_dir or paths.macros_dir()
        self._meta: Dict[str, dict] = {}
        self.load()

    # ---- 元数据 ----
    def load(self) -> None:
        try:
            with open(self.store_path, encoding="utf-8") as f:
                raw = json.load(f)
            macros = raw.get("macros", {})
            if isinstance(macros, dict):
                self._meta = macros
        except (OSError, ValueError):
            self._meta = {}

    def save(self) -> None:
        tmp = self.store_path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"_readme": "GunTracer 宏元数据；宏本体在 out 目录。",
                       "macros": self._meta}, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, self.store_path)

    def set_out_dir(self, out_dir: str) -> None:
        self.out_dir = out_dir

    # ---- 记录 ----
    def record_generation(self, gen) -> None:
        """生成完写字后登记，界面刷新就能看到射速/图名。"""
        self._meta[gen.name] = {
            "rpm": float(gen.rpm),
            "image": os.path.basename(gen.images[0]) if gen.images else "",
            "images": [os.path.basename(p) for p in gen.images],
            "scale_x": float(gen.build.scale_x),
            "scale_y": float(gen.build.scale_y),
            "segments": int(gen.build.segments),
            "blocks": len(gen.build.rows),
            "trigger_vk": int(gen.macro.get("key", 0) or 0),
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            # 配方：引擎实时调参时按像素重算，才能和第一页重生成的结果完全一致
            "plan": gen.plan.as_dict() if gen.plan else None,
            "gain": _gain_dict(gen.options.gain),
        }
        self.save()

    def gain_for(self, name: str) -> Optional[dict]:
        """取回该宏上次调好的倍率（Y 倍率 / 比例锁定 / 比例 / X 倍率）。"""
        data = (self._meta.get(name) or {}).get("gain")
        return dict(data) if isinstance(data, dict) else None

    def set_gain(self, name: str, gain: dict) -> None:
        entry = self._meta.setdefault(name, {})
        entry["gain"] = dict(gain)
        self.save()

    def plan_for(self, name: str):
        """取回该宏的像素配方（老宏没有的话返回 None）。"""
        data = (self._meta.get(name) or {}).get("plan")
        if not data:
            return None
        try:
            return BuildPlan.from_dict(data)
        except (KeyError, TypeError, ValueError):
            return None

    def update_meta(self, name: str, **kwargs) -> None:
        entry = self._meta.setdefault(name, {})
        entry.update(kwargs)
        self.save()

    # ---- 扫描 ----
    def scan(self, qi_root: str = "") -> List[MacroRecord]:
        records: List[MacroRecord] = []
        if not os.path.isdir(self.out_dir):
            return records

        # 装到 QuickInput 是可选的：没有它这里就是空字典，其余逻辑照走
        installed_by_name = {}
        if qi_root and os.path.isdir(os.path.join(qi_root, "macro")):
            for item in store.list_macros(os.path.join(qi_root, "macro")):
                installed_by_name[item.name] = item

        for item in store.iter_macros(self.out_dir):
            name = item.name
            path = item.path
            record = MacroRecord(name=name, json_path=path)
            record.report_path = os.path.join(self.out_dir, name + "_report.md")
            record.csv_path = os.path.join(self.out_dir, name + "_intervals.csv")
            record.png_path = os.path.join(self.out_dir, name + "_annotated.png")

            if not item.valid:
                record.valid = False
                records.append(record)
                continue
            info = item.info

            meta = self._meta.get(name, {})
            record.rpm = float(meta.get("rpm", info["rpm"]) or info["rpm"])
            record.blocks = int(info["shots"])
            record.segments = int(info["moves_per_shot"])
            record.scale_x = float(info["scale_x"])
            record.scale_y = float(info["scale_y"])
            record.trigger_vk = int(info["trigger_vk"])
            record.image = str(meta.get("image", ""))
            record.created = str(meta.get("created", ""))

            installed = installed_by_name.get(name)
            if installed is not None:
                record.installed = True
                record.installed_path = installed.path
                record.stale = _digest(installed.path) != _digest(path)
            records.append(record)
        return records

    def get(self, name: str) -> Optional[MacroRecord]:
        for record in self.scan():
            if record.name == name:
                return record
        return None

    # ---- 删除 ----
    def delete_project_files(self, name: str) -> List[str]:
        removed = []
        for suffix in (".json", "_report.md", "_intervals.csv", "_annotated.png"):
            path = os.path.join(self.out_dir, name + suffix)
            if os.path.isfile(path):
                try:
                    os.remove(path)
                    removed.append(path)
                except OSError:
                    pass
        if name in self._meta:
            del self._meta[name]
            self.save()
        return removed

    def read_report(self, name: str) -> str:
        path = os.path.join(self.out_dir, name + "_report.md")
        if not os.path.isfile(path):
            return ""
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""


def _gain_dict(gain) -> Optional[dict]:
    if gain is None or gain.is_identity():
        return None
    return {"y": float(gain.y_factor), "x": float(gain.x_factor),
            "lock": bool(gain.lock),
            "ratio": float(gain.ratio) if gain.ratio else None}


def gain_from_dict(data: Optional[dict]):
    """dict -> Gain；缺字段时按「不缩放」处理。"""
    from .core.gain import Gain

    if not data:
        return Gain()
    try:
        return Gain(y_factor=float(data.get("y", 1.0)),
                    x_factor=float(data.get("x", 1.0)),
                    lock=bool(data.get("lock", False)),
                    ratio=float(data["ratio"]) if data.get("ratio") else None)
    except (TypeError, ValueError):
        return Gain()


def _digest(path: str) -> str:
    try:
        with open(path, "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return ""
