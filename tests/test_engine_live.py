# -*- coding: utf-8 -*-
"""引擎实跑测试：真按下触发键，引擎必须真的按节奏注入位移。

用 F12 当触发器（避开鼠标键），KeybdEvent 造按下/松开，测完核对：
有位移、节奏对、松开即停。
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guntracer import engine as E
from guntracer.core import macro as M

VK_TRIGGER = 0x7B   # F12
VK_TOGGLE = 0x7A    # F11


def key_event(vk: int, up: bool) -> None:
    E._user32.keybd_event(vk, 0, 2 if up else 0, 0)


def key_down_hw(vk: int) -> bool:
    return bool(E._user32.GetAsyncKeyState(vk) & 0x8000)


def build_macro(rpm: float = 600.0):
    """合成一个 10 段、每发向下 6 计数的宏，方便量测。"""
    build = M.build_macro([0] * 10, [6] * 10, "live_test", rpm, 1.0, 1.0, 3)
    M.verify_macro(build, 11)
    return build.macro


def main() -> int:
    fails = []

    def check(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    macro = build_macro(600.0)
    cfg = E.EngineConfig(trigger_vk=VK_TRIGGER, toggle_vk=VK_TOGGLE, rate=1.0)
    eng = E.RecoilEngine(macro, cfg)
    check(abs(eng._stats.target_rpm - 600.0) < 0.5, f"目标射速 {eng._stats.target_rpm}")

    start_pos = E.cursor_pos()
    eng.start()
    time.sleep(0.25)
    check(key_down_hw(VK_TRIGGER) is False, "触发键起始应为松开")

    key_event(VK_TRIGGER, up=False)
    time.sleep(1.0)
    mid = eng.snapshot()
    key_event(VK_TRIGGER, up=True)
    time.sleep(0.3)
    end = eng.snapshot()
    after_release = eng.snapshot()
    time.sleep(0.35)
    still = eng.snapshot()
    eng.stop()

    check(mid.shots >= 5, f"按住 1 秒至少走 5 段（实际 {mid.shots}）")
    check(mid.measured_rpm > 400, f"实测射速 {mid.measured_rpm:.1f}")
    check(abs(mid.measured_rpm - 600.0) / 600.0 < 0.25,
          f"实测射速 {mid.measured_rpm:.1f} 偏离目标在 25% 内")
    check(after_release.shots == still.shots, "松开后立即停止")
    check(end.firing is False, "松开后 firing 归位")

    now_pos = E.cursor_pos()
    check(now_pos[1] >= start_pos[1] + 10, f"光标向下移动 {start_pos} -> {now_pos}")
    E.set_cursor_pos(*start_pos)

    # 开关热键：按下 F11 后引擎应暂停
    eng2 = E.RecoilEngine(macro, cfg)
    eng2.start()
    time.sleep(0.2)
    key_event(VK_TOGGLE, up=False)
    time.sleep(0.1)
    key_event(VK_TOGGLE, up=True)
    time.sleep(0.15)
    check(eng2.snapshot().enabled is False, "开关热键可暂停引擎")
    pos_before = E.cursor_pos()
    key_event(VK_TRIGGER, up=False)
    time.sleep(0.5)
    key_event(VK_TRIGGER, up=True)
    time.sleep(0.1)
    check(E.cursor_pos()[1] == pos_before[1], "暂停时不注入位移")
    eng2.stop()
    E.set_cursor_pos(*start_pos)

    print(f"\n失败 {len(fails)} 条")
    for f in fails:
        print(" -", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
