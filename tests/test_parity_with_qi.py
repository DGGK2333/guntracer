# -*- coding: utf-8 -*-
"""回归测试（真基线）：同参数下，本工具的宏必须与 qi_macro.py 逐字节一致。

旧的 out/*.json 可能早于图片更新，不能当基线；基线是「现在跑一遍原脚本」的结果。
"""

import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import importlib.util

from guntracer.core import pipeline

SRC = r"C:\Users\Administrator\Desktop\guntracer"
QI = os.path.join(SRC, "qi_macro.py")

CASES = [
    ("G3.png", 533), ("ar57.png", 900), ("akm.png", 600), ("k437.png", 780),
    ("m14.png", 727), ("mk47.png", 625), ("mdr.png", 650), ("mk4.png", 870),
    ("rm277.png", 550), ("rm277.png", 650), ("SCAR.png", 585), ("sr3m.png", 747),
    ("sr3m1.png", 747), ("MCX1.png", 870), ("MCX1.png", 880), ("ash.png", 500),
    ("ash1.png", 500), ("m7 30.png", 649), ("SVTH.png", 600), ("asval.png", 620),
    ("kc17.png", 640), ("m250.png", 660), ("mp71.12.png", 680), ("qcq17.png", 700),
    ("m7.png", 580), ("MCX.png", 800), ("MCX2.png", 820),
]


def load_qi():
    spec = importlib.util.spec_from_file_location("qi_macro_ref", QI)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    qi = load_qi()
    tmp = tempfile.mkdtemp(prefix="gt_ref_")
    ok = fail = skipped = 0
    problems = []
    try:
        for image, rpm in CASES:
            path = os.path.join(SRC, image)
            if not os.path.exists(path):
                skipped += 1
                continue
            name = f"ref_{os.path.splitext(image)[0].replace(' ', '_')}_{rpm:g}"

            try:
                out_json = qi.process(path, float(rpm), name=name,
                                      scale_x=1.7, scale_y=0.7, segments=None,
                                      outdir=tmp, install=False, probe=False)
                if out_json is None:
                    skipped += 1
                    continue
                with open(out_json, encoding="utf-8") as f:
                    ref = json.load(f)
            except (RuntimeError, SystemExit) as exc:
                # 原脚本自己失败（比如检测不出点）-> 我们也应该同样失败
                try:
                    pipeline.generate([path], pipeline.Options(
                        rpm=float(rpm), name=name, scale_x=1.7, scale_y=0.7,
                        segments=None, prune=False))
                except Exception:  # noqa: BLE001
                    print(f"SKIP {image} {rpm:g}: 两边都失败（{exc}）")
                    skipped += 1
                    continue
                problems.append(f"{image} {rpm:g}: 原脚本失败但我们成功（{exc}）")
                fail += 1
                continue

            gen = pipeline.generate([path], pipeline.Options(
                rpm=float(rpm), name=name, scale_x=1.7, scale_y=0.7,
                segments=None, prune=False))

            diffs = []
            if gen.macro["speed"] != ref["speed"]:
                diffs.append(f"speed {gen.macro['speed']} != {ref['speed']}")
            if gen.macro["actions"] != ref["actions"]:
                for i, (a, b) in enumerate(zip(gen.macro["actions"], ref["actions"])):
                    if a != b:
                        diffs.append(f"actions[{i}] 不一致")
                        break
                if len(gen.macro["actions"]) != len(ref["actions"]):
                    diffs.append(f"动作数 {len(gen.macro['actions'])} != {len(ref['actions'])}")
            for k, v in ref.items():
                if k in ("actions", "speed"):
                    continue
                if gen.macro.get(k) != v:
                    diffs.append(f"字段 {k}: {gen.macro.get(k)!r} != {v!r}")

            if diffs:
                fail += 1
                problems.append(f"{image} {rpm:g}: " + "; ".join(diffs))
            else:
                ok += 1
                print(f"OK   {image:<14} {rpm:>5g}  段数={len(gen.build.rows):>2}  "
                      f"{gen.build.real_rpm:.3f} 发/分")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n一致 {ok} / 不一致 {fail} / 跳过 {skipped}")
    for p in problems:
        print("FAIL", p)
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
