# -*- coding: utf-8 -*-
"""路径解析：源码运行与 PyInstaller 单文件 exe 都要能找到资源与用户数据。"""

import os
import sys

APP_NAME = "GunTracer"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_path(*parts: str) -> str:
    """只读资源（打包进 exe 的图标、内置预设）。"""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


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


def log_path() -> str:
    return os.path.join(app_dir(), "guntracer.log")
