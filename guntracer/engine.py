# -*- coding: utf-8 -*-
"""内置压枪引擎：不装 QuickInput 也能压枪。

为什么自己写 SendInput 而不用 pynput / mouse：

    pynput 在 Windows 上的 ``Controller.move()`` 是 ``SetCursorPos``（绝对定位），
    大多数 FPS 走 raw input，只认输入栈里的相对位移，SetCursorPos 会被直接忽略。
    QuickInput 的宏语义是 ``(int)(数值 × moveScale)`` 个相对鼠标计数，所以这里必须用
    ``SendInput(MOUSEEVENTF_MOVE, dx, dy)`` 注入，才能和宏里的数字一一对应。

时序：``timeBeginPeriod(1)`` + 绝对截止时间调度（deadline），每发按
``等待值 / speed`` 精确到毫秒，不依赖 ``time.sleep`` 的粗糙粒度（慢速段睡眠、最后 2ms 自旋）。

安全设计：只做「在已按下的时刻叠加位移」，不改写、不吞掉玩家的原始点击；
开关热键随时可停；可选「仅指定窗口」避免在桌面乱跑。
"""

import ctypes
import math
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from .core.gain import Gain
from .core.macro import playback_steps
from .core.pipeline import BuildPlan, build_from_plan

# ---------------------------------------------------------------- Win32

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_winmm = ctypes.WinDLL("winmm", use_last_error=True)

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
VK_LBUTTON = 0x01


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long), ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort), ("wParamH", ctypes.c_ushort),
    ]


class _INPUT(ctypes.Structure):
    class _UNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _UNION)]


_user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int)
_user32.SendInput.restype = ctypes.c_uint


def is_elevated() -> bool:
    """当前进程是否以管理员身份运行。

    这条很关键：Windows 的 UIPI 会**静默丢弃**低权限进程发往高权限窗口的注入输入。
    游戏以管理员运行时，非管理员的本程序注入的位移会被系统吃掉，而且 SendInput
    仍然"不报错"——只有看返回值才知道。表现就是"前台看不见，游戏里压不住"。
    """
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def relaunch_elevated(argv=None) -> bool:
    """以管理员身份重启自己（打包成 exe 与源码运行都支持）。"""
    import subprocess
    import sys

    argv = list(argv or sys.argv)
    try:
        if getattr(sys, "frozen", False):
            exe, params = argv[0], subprocess.list2cmdline(argv[1:])
        else:
            exe, params = sys.executable, subprocess.list2cmdline(argv)
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return rc > 32
    except Exception:  # noqa: BLE001
        return False


def send_relative_move(dx: int, dy: int) -> bool:
    """注入相对鼠标位移（与 QuickInput 的移动动作同语义）。

    返回值必须被检查：被 UIPI 拒绝时 SendInput 只是返回 0，不会抛异常。
    """
    if dx == 0 and dy == 0:
        return True
    inp = _INPUT(type=INPUT_MOUSE,
                 u=_INPUT._UNION(mi=_MOUSEINPUT(dx=int(dx), dy=int(dy),
                                                mouseData=0, dwFlags=MOUSEEVENTF_MOVE,
                                                time=0, dwExtraInfo=None)))
    sent = _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
    return sent == 1


def key_down(vk: int) -> bool:
    """按键/鼠标键当前是否按下（GetAsyncKeyState 最高位）。"""
    if vk <= 0:
        return False
    return bool(_user32.GetAsyncKeyState(int(vk)) & 0x8000)


def foreground_title() -> str:
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 2)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _begin_timer_resolution() -> None:
    try:
        _winmm.timeBeginPeriod(1)
    except OSError:
        pass


def _end_timer_resolution() -> None:
    try:
        _winmm.timeEndPeriod(1)
    except OSError:
        pass


def precise_sleep(seconds: float) -> None:
    """小于 2ms 自旋，其余交给 sleep，误差压在亚毫秒级。"""
    if seconds <= 0:
        return
    end = time.perf_counter() + seconds
    while True:
        remain = end - time.perf_counter()
        if remain <= 0:
            return
        if remain > 0.002:
            time.sleep(remain - 0.0015)


# ---------------------------------------------------------------- 配置


@dataclass
class EngineConfig:
    trigger_vk: int = VK_LBUTTON
    toggle_vk: int = 0x77           # F8
    rate: float = 1.0               # >1 更快，<1 更慢
    scale_x: Optional[float] = None  # None = 用宏自己的 moveScale（基准）
    scale_y: Optional[float] = None
    gain_y: float = 1.0              # 实时倍率：0.7 = 缩到七成
    gain_x: float = 1.0
    lock: bool = False               # 锁定 X:Y 比例，只调 Y
    x_ratio: Optional[float] = None  # None = 用基准缩放比
    window_filter: str = ""
    only_in_window: bool = False


@dataclass
class EngineStats:
    shots: int = 0
    elapsed: float = 0.0
    measured_rpm: float = 0.0
    target_rpm: float = 0.0
    enabled: bool = False
    firing: bool = False
    blocked: int = 0            # 被系统拒绝的注入次数（权限/完整性级别不足）
    sent: int = 0               # 成功注入次数
    foreground: str = ""        # 当前前台窗口标题（排查窗口过滤用）
    last_error: str = ""


# ---------------------------------------------------------------- 引擎


class RecoilEngine:
    """把宏 JSON 变成实时的压枪位移。"""

    def __init__(self, macro: dict, cfg: EngineConfig,
                 on_state: Optional[Callable[[EngineStats], None]] = None,
                 on_log: Optional[Callable[[str], None]] = None,
                 plan: Optional[BuildPlan] = None):
        self.plan = plan                    # 有配方才能做精确重算
        self.exact = plan is not None
        self.macro = macro
        self.cfg = cfg
        self._on_state = on_state
        self._on_log = on_log
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._stats = EngineStats()
        self.effective_scale = (float(macro.get("moveScaleX", 1.0)),
                                float(macro.get("moveScaleY", 1.0)))
        self.apply_gain(Gain(y_factor=cfg.gain_y, x_factor=cfg.gain_x,
                             lock=cfg.lock, ratio=cfg.x_ratio),
                        scale_x=cfg.scale_x, scale_y=cfg.scale_y, rate=cfg.rate)
        if not self._shots:
            raise ValueError("这个宏里没有可回放的补偿段（actions 为空或格式不符）")
        self._interval_ms = sum(s.wait_ms for s in self._shots[0])
        self._stats.target_rpm = 60000.0 / self._interval_ms if self._interval_ms > 0 else 0.0

    # ---- 实时调参 ----
    def apply_gain(self, gain: Gain, scale_x=None, scale_y=None, rate=None) -> tuple:
        """即时套用倍率/基准/速度，**运行中调用也会在下一发生效**。

        重建的是「回放步骤」而不是宏文件：宏本身不动，所以工程里的产物保持可复现。
        """
        base_x = float(scale_x) if scale_x else float(self.macro.get("moveScaleX", 1.0))
        base_y = float(scale_y) if scale_y else float(self.macro.get("moveScaleY", 1.0))
        gain.validate(base_x, base_y)
        eff_x, eff_y = gain.effective(base_x, base_y)
        eff_rate = rate if rate and rate > 0 else self.cfg.rate

        if self.plan is not None:
            # 精确：按像素重算分段（与制作页同一条路径）。
            # 近似做法（旧计数 × 缩放比再截断）在小缩放下会把 1~3 的段值全部抹平。
            rebuilt = build_from_plan(self.plan, eff_x, eff_y,
                                      str(self.macro.get("name", "macro")))
            shots = playback_steps(rebuilt.macro, None, None, eff_rate)
            self._rebuilt = rebuilt
        else:
            self._rebuilt = None
            shots = playback_steps(self.macro, eff_x, eff_y, eff_rate)
        with self._lock:
            self._shots = shots
            self.effective_scale = (eff_x, eff_y)
            interval = sum(step.wait_ms for step in shots[0]) if shots else 0.0
            self._interval_ms = interval
            self._stats.target_rpm = (60000.0 / interval) if interval > 0 else 0.0
        return eff_x, eff_y

    # ---- 生命周期 ----
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="guntracer-engine", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        with self._lock:
            self._stats.firing = False
            self._stats.enabled = False
        self._emit()

    # ---- 状态 ----
    def snapshot(self) -> EngineStats:
        with self._lock:
            return EngineStats(**self._stats.__dict__)

    def _emit(self) -> None:
        if self._on_state:
            try:
                self._on_state(self.snapshot())
            except Exception:  # noqa: BLE001
                pass

    def _log(self, message: str) -> None:
        if self._on_log:
            try:
                self._on_log(message)
            except Exception:  # noqa: BLE001
                pass

    # ---- 窗口过滤 ----
    def _window_ok(self) -> bool:
        if not self.cfg.only_in_window or not self.cfg.window_filter.strip():
            return True
        return self.cfg.window_filter.strip().lower() in foreground_title().lower()

    # ---- 主循环 ----
    def _run(self) -> None:
        _begin_timer_resolution()
        interval = max(self._interval_ms, 1.0) / 1000.0
        idx = 0
        held = False
        enabled = True
        toggle_was_down = False
        next_deadline = 0.0
        started_at = time.perf_counter()
        shots = 0

        try:
            while not self._stop.is_set():
                # 开关热键（边沿触发）
                toggle_down = key_down(self.cfg.toggle_vk)
                if toggle_down and not toggle_was_down:
                    enabled = not enabled
                    self._log(f"引擎{'已启用' if enabled else '已暂停'}")
                    with self._lock:
                        self._stats.enabled = enabled
                    self._emit()
                toggle_was_down = toggle_down

                self._stats.foreground = foreground_title() if not self._window_ok() or self._stats.blocked else self._stats.foreground
                trigger_down = enabled and self._window_ok() and key_down(self.cfg.trigger_vk)

                if not trigger_down:
                    held = False
                    if self._stats.firing:
                        with self._lock:
                            self._stats.firing = False
                        self._emit()
                    time.sleep(0.002)
                    continue

                if not held:
                    held = True
                    idx = 0
                    started_at = time.perf_counter()
                    shots = 0
                    next_deadline = started_at
                    with self._lock:
                        self._stats.firing = True
                        self._stats.shots = 0
                        self._stats.elapsed = 0.0
                        self._stats.measured_rpm = 0.0
                    self._emit()

                now = time.perf_counter()
                if now < next_deadline:
                    precise_sleep(next_deadline - now)
                elif now - next_deadline > 0.05:
                    # 落后超过 50ms（掉帧/卡顿），重新对齐，避免补偿风暴
                    next_deadline = now

                all_shots = self._shots           # 取一次引用，避免中途被替换导致索引错位
                if not all_shots:
                    time.sleep(0.002)
                    continue
                shot = all_shots[idx % len(all_shots)]
                self._play_shot(shot)
                idx += 1
                shots += 1
                next_deadline += interval

                elapsed = time.perf_counter() - started_at
                if shots % 2 == 0:
                    with self._lock:
                        self._stats.shots = shots
                        self._stats.elapsed = elapsed
                        self._stats.measured_rpm = (shots / elapsed * 60.0) if elapsed > 0 else 0.0
                    self._emit()
        finally:
            _end_timer_resolution()
            with self._lock:
                self._stats.firing = False
                self._stats.enabled = False
            self._emit()

    def _play_shot(self, steps: Sequence) -> None:
        """按等待值推进并注入位移；每步前检查停止标志。"""
        for step in steps:
            if self._stop.is_set():
                return
            if step.wait_ms > 0:
                precise_sleep(step.wait_ms / 1000.0)
            if step.dx or step.dy:
                if send_relative_move(step.dx, step.dy):
                    self._stats.sent += 1
                else:
                    self._stats.blocked += 1
                    if self._stats.blocked == 1:
                        self._log("位移注入被系统拒绝（SendInput 返回 0）。多半是游戏以管理员"
                                  "运行而本程序不是——用「以管理员身份重启」再试")

    # ---- 实测 ----
    def benchmark(self, shots: int = 12) -> Dict[str, float]:
        """不开触发键，连打 N 发并实测节奏。用于验证本机定时精度。"""
        if self.running:
            raise RuntimeError("引擎正在运行，先停止再做实测")
        if not self._shots:
            return {}
        _begin_timer_resolution()
        interval = max(self._interval_ms, 1.0) / 1000.0
        stamps: List[float] = []
        try:
            start = time.perf_counter()
            deadline = start
            for _ in range(max(2, int(shots))):
                precise_sleep(max(0.0, deadline - time.perf_counter()))
                stamps.append(time.perf_counter())
                shot = self._shots[len(stamps) % len(self._shots)]
                self._play_shot(shot)
                deadline += interval
            total = stamps[-1] - stamps[0]
        finally:
            _end_timer_resolution()
        gaps = [(stamps[i + 1] - stamps[i]) * 1000.0 for i in range(len(stamps) - 1)]
        mean_gap = sum(gaps) / len(gaps) if gaps else 0.0
        jitter = math.sqrt(sum((g - mean_gap) ** 2 for g in gaps) / len(gaps)) if gaps else 0.0
        return {
            "shots": len(stamps),
            "target_ms": self._interval_ms,
            "mean_ms": mean_gap,
            "jitter_ms": jitter,
            "max_ms": max(gaps) if gaps else 0.0,
            "min_ms": min(gaps) if gaps else 0.0,
            "measured_rpm": 60000.0 / mean_gap if mean_gap > 0 else 0.0,
            "target_rpm": self._stats.target_rpm,
            "drift_pct": ((mean_gap / self._interval_ms) - 1.0) * 100.0 if self._interval_ms else 0.0,
            "duration_s": total,
        }


# ---------------------------------------------------------------- 键名

# 键名表：用紧凑规格生成，省掉 40 行字面量
VK_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl",
    0x12: "Alt", 0x13: "Pause", 0x1B: "Esc", 0x20: "空格", 0x2C: "PrintScreen",
    0x21: "PageUp", 0x22: "PageDown", 0x23: "End", 0x24: "Home",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "左Win", 0x5C: "右Win", 0x5D: "Menu", 0x14: "CapsLock",
    0x90: "NumLock", 0x91: "ScrollLock",
    0x01: "鼠标左键", 0x02: "鼠标右键", 0x04: "鼠标中键",
    0x05: "鼠标侧键1", 0x06: "鼠标侧键2",
}
VK_NAMES.update({0x70 + i: f"F{i + 1}" for i in range(12)})
VK_NAMES.update({0x41 + i: chr(0x41 + i) for i in range(26)})
VK_NAMES.update({0x30 + i: str(i) for i in range(10)})
VK_NAMES.update({0x60 + i: f"小键盘{i}" for i in range(10)})


def vk_name(vk: int) -> str:
    if not vk:
        return "未绑定"
    if vk in VK_NAMES:
        return VK_NAMES[vk]
    return f"VK 0x{vk:02X}"


def capture_vk(timeout: float = 6.0, exclude: Sequence[int] = ()) -> Optional[int]:
    """等用户按一个键并返回它的 VK。用于界面上的「按一下」绑定。

    不走 tkinter 的键盘事件：那是窗口内事件，切到游戏就收不到；这里直接轮询
    全系统键状态，按什么都能捕获。
    """
    deadline = time.perf_counter() + timeout
    watched = [vk for vk in range(1, 255) if vk not in exclude and vk != 0x01]
    while time.perf_counter() < deadline:
        for vk in watched:
            if key_down(vk):
                time.sleep(0.05)
                return vk
        time.sleep(0.01)
    return None
