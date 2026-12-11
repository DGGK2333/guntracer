# -*- coding: utf-8 -*-
"""位移倍率：在基础灵敏度之上做「放大/缩小」，并可锁定 X:Y 比例。

语义（``x_eff`` / ``y_eff`` 是最终写进宏的 ``moveScale``）：

    y_eff = base_y × y_factor
    锁定：x_eff = ratio × y_eff          （只跟 y_factor 走，base_x 不再参与）
    未锁：x_eff = base_x × x_factor

锁定时的关键性质：``x_eff / y_eff == ratio`` 恒成立。所以「x 是 y 的 2.475 倍」
在最终缩放上就是字面意义上的 2.475 倍，调 Y 时 X 自动跟随，不用再动 X。

为什么倍率要作用在「缩放」而不是「回放时乘 dx」：
缩放进入 ``build_macro``，DP 会按新缩放重新求解每发的段值，
``Σ int(值×缩放) == 目标计数`` 仍然逐发精确成立；
而回放时再乘会引入每段 ≤1 的截断误差，29 发下来会累积可见偏移。
"""

import math
from dataclasses import dataclass
from typing import Optional, Tuple

# 比例留空时用什么：由基础缩放反推，等价于「等比放大」
AUTO_RATIO = None


@dataclass
class Gain:
    """位移倍率与比例锁定。"""

    y_factor: float = 1.0            # Y 放大/缩小倍数（1.0 = 不变）
    x_factor: float = 1.0            # 未锁定时的 X 倍数
    lock: bool = False               # 锁定 X:Y 比例
    ratio: Optional[float] = AUTO_RATIO   # x_eff / y_eff；None = 沿用基础缩放比

    # ---- 计算 ----
    def resolved_ratio(self, base_x: float, base_y: float) -> float:
        """比例留空（None）才算「自动沿用基准比」；填了就必须是正数。

        0 或负数一律交给 validate 拒绝，不静默兜底——那会把打错的字吞掉。
        """
        if self.ratio is None:
            return (base_x / base_y) if base_y else 1.0
        return float(self.ratio)

    def effective(self, base_x: float, base_y: float) -> Tuple[float, float]:
        """返回 (x_eff, y_eff)。调用方负责校验 >0。"""
        y_eff = base_y * self.y_factor
        if self.lock:
            x_eff = self.resolved_ratio(base_x, base_y) * y_eff
        else:
            x_eff = base_x * self.x_factor
        return x_eff, y_eff

    def shown_x_factor(self, base_x: float, base_y: float) -> float:
        """锁定状态下 X 的等效倍数，用于界面显示（只读）。"""
        if not self.lock:
            return self.x_factor
        if not base_x:
            return 1.0
        return self.effective(base_x, base_y)[0] / base_x

    # ---- 校验 ----
    def validate(self, base_x: float, base_y: float) -> None:
        if base_x <= 0 or base_y <= 0:
            raise ValueError("基础缩放必须大于 0")
        if not (self.y_factor > 0) or not (self.x_factor > 0):
            raise ValueError("倍率必须大于 0（0.7 = 缩到七成，1.3 = 放大三成）")
        if self.lock and self.ratio is not None and not (self.ratio > 0):
            raise ValueError("X:Y 比例必须大于 0（留空 = 沿用基准缩放比）")
        if self.lock and not (self.resolved_ratio(base_x, base_y) > 0):
            raise ValueError("X:Y 比例必须大于 0")
        x_eff, y_eff = self.effective(base_x, base_y)
        if not (x_eff > 0 and y_eff > 0):
            raise ValueError("算出来的缩放必须大于 0")
        if not (math.isfinite(x_eff) and math.isfinite(y_eff)):
            raise ValueError("缩放算出了非法数值")

    def summary(self, base_x: float, base_y: float) -> str:
        """一行给人看的说明。"""
        x_eff, y_eff = self.effective(base_x, base_y)
        head = f"实际缩放 X={x_eff:.4g} Y={y_eff:.4g}（X/Y={x_eff / y_eff:.4g}）"
        if self.lock:
            return head + f" · 比例锁定 {self.resolved_ratio(base_x, base_y):.4g}，只调 Y 即可"
        return head + f" · 独立倍率 X×{self.x_factor:g} Y×{self.y_factor:g}"

    def is_identity(self) -> bool:
        return (not self.lock and self.y_factor == 1.0 and self.x_factor == 1.0)


def presets() -> Tuple[Tuple[str, "Gain"], ...]:
    """常用档位，界面上放一排快捷按钮。"""
    return (
        ("×0.5", Gain(y_factor=0.5, x_factor=0.5, lock=True)),
        ("×0.7", Gain(y_factor=0.7, x_factor=0.7, lock=True)),
        ("×1.0", Gain(y_factor=1.0, x_factor=1.0, lock=True)),
        ("×1.3", Gain(y_factor=1.3, x_factor=1.3, lock=True)),
        ("×1.5", Gain(y_factor=1.5, x_factor=1.5, lock=True)),
    )
