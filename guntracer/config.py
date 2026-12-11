# -*- coding: utf-8 -*-
"""配置持久化。所有字段都有默认值，读坏了的文件不会阻断启动。"""

import json
import os
import sys
from dataclasses import dataclass, field, asdict
from typing import List


# ---------------------------------------------------------------- 路径
# 与「配置/数据放哪」相关的逻辑都在这个文件里：源码运行和 PyInstaller 单文件
# exe 都要能找到用户数据目录，冻结后程序目录通常不可写，所以一律走 %APPDATA%。

APP_NAME = "GunTracer"



def app_dir() -> str:
    """用户数据目录：%APPDATA%\\GunTracer（冻结后程序目录通常不可写）。"""
    root = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(root, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def _sub(name: str) -> str:
    path = os.path.join(app_dir(), name)
    os.makedirs(path, exist_ok=True)
    return path


def macros_dir() -> str:
    """本工具生成的宏工程目录（不含安装到 QuickInput 的副本）。"""
    return _sub("macros")


def backup_dir() -> str:
    """安装到 QuickInput 前对同名旧宏的自动备份。"""
    return _sub("backup")


def config_path() -> str:
    return os.path.join(app_dir(), "config.json")


def library_path() -> str:
    return os.path.join(app_dir(), "library.json")


DEFAULT_SCALE_X = 1.0
DEFAULT_SCALE_Y = 1.0
DEFAULT_MIN_WAIT = 8.0
DEFAULT_MAX_SEGMENTS = 8


@dataclass
class Config:
    quickinput_dir: str = ""
    out_dir: str = ""
    scale_x: float = DEFAULT_SCALE_X
    scale_y: float = DEFAULT_SCALE_Y
    # 位移倍率：在基准缩放之上放大/缩小，可锁定 X:Y 比例（只调 Y）
    gain_y: float = 1.0
    gain_x: float = 1.0
    gain_lock: bool = False
    gain_ratio: float = 0.0          # 0 = 沿用基准缩放比
    min_wait: float = DEFAULT_MIN_WAIT
    max_segments: int = DEFAULT_MAX_SEGMENTS
    theme: str = "tokyo-night-dark"
    detection_mode: str = "green"
    expected_dots: int = 0            # 0 = 自动
    default_rpm: float = 700.0
    default_name_prefix: str = "gun"
    engine_trigger_vk: int = 1        # 1 = 鼠标左键
    engine_toggle_vk: int = 0x77      # F8
    engine_window_filter: str = ""
    engine_rate: float = 1.0
    engine_only_in_window: bool = False
    install_backup: bool = True
    recent_images: List[str] = field(default_factory=list)
    schema_version: int = 0           # 0 = 迁移前的旧配置

    # ---- 派生 ----
    def resolved_out_dir(self) -> str:
        return self.out_dir or macros_dir()

    def remember_image(self, path: str, limit: int = 12) -> None:
        path = os.path.abspath(path)
        self.recent_images = [p for p in self.recent_images if os.path.abspath(p) != path]
        self.recent_images.insert(0, path)
        del self.recent_images[limit:]

    # ---- 存取 ----
    @classmethod
    def load(cls, path: str = None) -> "Config":
        path = path or config_path()
        cfg = cls()
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return cfg
        if not isinstance(raw, dict):
            return cfg
        # 一次性迁移：旧版本默认基准缩放是 1.7 / 0.7，新版统一成 1.0 / 1.0。
        # 只在「用户没动过这两个值」时迁移，改过的保持不动。
        if int(raw.get("schema_version", 0) or 0) < 1:
            try:
                if abs(float(raw.get("scale_x", 1.7)) - 1.7) < 1e-9 and \
                        abs(float(raw.get("scale_y", 0.7)) - 0.7) < 1e-9:
                    raw["scale_x"] = 1.0
                    raw["scale_y"] = 1.0
                    raw["_migrated_scale"] = True
            except (TypeError, ValueError):
                pass
            raw["schema_version"] = 1
        for key, value in raw.items():
            if not hasattr(cfg, key):
                continue
            current = getattr(cfg, key)
            try:
                if isinstance(current, bool):
                    value = bool(value)
                elif isinstance(current, int) and not isinstance(current, bool):
                    value = int(value)
                elif isinstance(current, float):
                    value = float(value)
                elif isinstance(current, list):
                    value = [str(v) for v in value]
                else:
                    value = str(value)
            except (TypeError, ValueError):
                continue
            setattr(cfg, key, value)
        return cfg

    def save(self, path: str = None) -> None:
        path = path or config_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
