# -*- coding: utf-8 -*-
"""引擎实跑测试：真按下触发键，引擎必须真的按节奏注入位移。

用 F12 当触发器（避开鼠标键），KeybdEvent 造按下/松开。
位移注入用**拦截器**统计，不去断言物理光标坐标——共享桌面上任何别的东西
（别的窗口、屏保、远程会话）都能把光标挪走，那样的断言只会假失败。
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


def build_macro(rpm: float = 600.0):
    """合成一个 10 段、每发向下 6 计数的宏，方便量测。"""
    build = M.build_macro([0] * 10, [6] * 10, "live_test", rpm, 1.0, 1.0, 3)
    M.verify_macro(build, 11)
    return build.macro


class InjectSpy:
    """替换 send_relative_move：只记录，不真的移动光标。"""

    def __init__(self):
        self.moves = []
        self._orig = E.send_relative_move

    def __enter__(self):
        def fake(dx, dy):
            self.moves.append((dx, dy, time.perf_counter()))
            return True

        E.send_relative_move = fake
        return self

    def __exit__(self, *_exc):
        E.send_relative_move = self._orig

    def clear(self):
        self.moves.clear()

    @property
    def total_dy(self) -> int:
        return sum(m[1] for m in self.moves)


def main() -> int:
    fails = []

    def check(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    macro = build_macro(600.0)
    cfg = E.EngineConfig(trigger_vk=VK_TRIGGER, toggle_vk=VK_TOGGLE, rate=1.0)

    with InjectSpy() as spy:
        eng = E.RecoilEngine(macro, cfg)
        check(abs(eng._stats.target_rpm - 600.0) < 0.5, f"目标射速 {eng._stats.target_rpm}")
        eng.start()
        time.sleep(0.25)
        check(E.key_down(VK_TRIGGER) is False, "触发键起始应为松开")
        check(not spy.moves, "未按触发键时不注入")

        key_event(VK_TRIGGER, up=False)
        time.sleep(1.0)
        mid = eng.snapshot()
        held = len(spy.moves)
        key_event(VK_TRIGGER, up=True)
        time.sleep(0.3)
        after = len(spy.moves)
        time.sleep(0.35)
        still = len(spy.moves)
        eng.stop()

        check(mid.shots >= 5, f"按住 1 秒至少走 5 段（实际 {mid.shots}）")
        check(mid.measured_rpm > 400 and abs(mid.measured_rpm - 600.0) / 600.0 < 0.25,
              f"实测射速 {mid.measured_rpm:.1f}（目标 600，±25%）")
        check(held > 0, f"按住期间注入了 {held} 次位移")
        check(after == still, "松开后立即停止注入")
        check(eng.snapshot().firing is False, "松开后 firing 归位")
        check(spy.total_dy > 10, f"位移方向与宏一致：累计 dy={spy.total_dy}")

        # 运行中改倍率：不重启，位移量应立刻按倍数变化
        from guntracer.core.gain import Gain

        spy.clear()
        eng3 = E.RecoilEngine(macro, cfg)
        eng3.start()
        time.sleep(0.2)
        key_event(VK_TRIGGER, up=False)
        time.sleep(0.5)
        base_dy = abs(spy.total_dy)
        spy.clear()
        eng3.apply_gain(Gain(y_factor=2.0, lock=True, ratio=1.0))
        time.sleep(0.5)
        boosted_dy = abs(spy.total_dy)
        key_event(VK_TRIGGER, up=True)
        time.sleep(0.2)
        still_running = eng3.running
        eng3.stop()
        check(base_dy > 0 and boosted_dy > 0,
              f"改倍率前后都有注入（{base_dy} / {boosted_dy}）")
        ratio = boosted_dy / base_dy if base_dy else 0
        check(1.5 <= ratio <= 2.6, f"改倍率后位移约为 2 倍（实测 {ratio:.2f}x）")
        check(still_running, "改倍率不需要重启引擎")

        # 开关热键：按下 F11 后应暂停，暂停期间不得注入
        spy.clear()
        eng2 = E.RecoilEngine(macro, cfg)
        eng2.start()
        time.sleep(0.2)
        key_event(VK_TOGGLE, up=False)
        time.sleep(0.12)
        key_event(VK_TOGGLE, up=True)
        time.sleep(0.15)
        check(eng2.snapshot().enabled is False, "开关热键可暂停引擎")
        spy.clear()
        key_event(VK_TRIGGER, up=False)
        time.sleep(0.5)
        key_event(VK_TRIGGER, up=True)
        time.sleep(0.1)
        check(not spy.moves, f"暂停时不注入（实际 {len(spy.moves)} 次）")
        eng2.stop()

    print(f"\n失败 {len(fails)} 条")
    for f in fails:
        print(" -", f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
