# -*- coding: utf-8 -*-
"""一次跑完全部测试。

    python tests/run_all.py            # 全部
    python tests/run_all.py fast       # 跳过依赖原脚本/实测图的慢速套件

依赖原脚本（`qi_macro.py` + 实测图）的两套在别处跑不过时会被记为「跳过」而不是失败。
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

FAST = ["test_properties", "test_standalone", "test_gui_smoke", "test_layout",
        "test_engine_live"]
SLOW = ["test_detect_equivalence", "test_dp_equivalence", "test_parity_with_qi",
        "test_macro_equivalence"]


def run(name: str) -> tuple:
    proc = subprocess.run([sys.executable, os.path.join(HERE, name + ".py")],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = [line for line in (proc.stdout or "").strip().splitlines() if line.strip()]
    return proc.returncode, (tail[-1] if tail else "(无输出)")


def main() -> int:
    names = FAST if (len(sys.argv) > 1 and sys.argv[1] == "fast") else FAST + SLOW
    fails, skipped = [], []
    for name in names:
        code, tail = run(name)
        if code == 0:
            print(f"  ok    {name:<26} {tail}")
        elif code == 2:
            skipped.append(name)
            print(f"  skip  {name:<26} {tail}")
        else:
            fails.append((name, tail))
            print(f"  FAIL  {name:<26} {tail}")
    print(f"\n通过 {len(names) - len(fails) - len(skipped)} · 失败 {len(fails)} · 跳过 {len(skipped)}")
    for name, tail in fails:
        print(f"  - {name}: {tail}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
