"""
leakage_engine.core.fingerprint
================================
数据指纹判别（Tier1b 单表无零线电流时的户内漏电判别）。

核心难题：阻性漏电 ≡ 新开阻性电器，单表稳态 (P, pf) 完全恒等，不可区分。
解法（用户提出并经严格算例证明必要）：记录用户正常「数据指纹」，与突变量对比，
捕捉二者「行为学差异」——
    新电器 ：有投切暂态 + 特征谐波 + 会循环开关；
    漏电   ：平滑无声叠加 + 无暂态 + 无新谐波 + 持续不消失 + 增量落在 6~66W(≈30~300mA) 区间。

指纹 = 工作点包络(P,pf) + 谐波指纹(THD) + 暂态统计(ΔP 跳变幅度)。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


@dataclass
class Fingerprint:
    """一个回路的正常态指纹。"""
    p_mean: float = 0.0
    pf_mean: float = 1.0
    thd_mean: float = 0.0
    n: int = 0
    # 暂态统计：正常投切产生的 ΔP 跳变幅度均值（用于识别『无暂态』异常）
    transient_mean: float = 0.0

    def update(self, p: float, pf: float, thd: float, transient: float = 0.0) -> None:
        if self.n == 0:
            self.p_mean, self.pf_mean, self.thd_mean, self.transient_mean = p, pf, thd, transient
        else:
            a = 0.05
            self.p_mean = a * p + (1 - a) * self.p_mean
            self.pf_mean = a * pf + (1 - a) * self.pf_mean
            self.thd_mean = a * thd + (1 - a) * self.thd_mean
            self.transient_mean = a * transient + (1 - a) * self.transient_mean
        self.n += 1


@dataclass
class FingerprintStore:
    """按 meter_id 维护指纹。"""
    _data: Dict[str, Fingerprint] = field(default_factory=dict)

    def learn(self, meter_id: str, p: float, pf: float, thd: float, transient: float = 0.0) -> None:
        fp = self._data.get(meter_id)
        if fp is None:
            fp = Fingerprint()
            self._data[meter_id] = fp
        fp.update(p, pf, thd, transient)

    def get(self, meter_id: str) -> Optional[Fingerprint]:
        return self._data.get(meter_id)


def fingerprint_deviation(fp: Fingerprint, p: float, pf: float, thd: float) -> float:
    """多维归一化偏离度（0~1+）。"""
    if fp.n == 0:
        return 0.0
    dp = abs(p - fp.p_mean) / max(1.0, fp.p_mean)
    dpf = abs(pf - fp.pf_mean)
    dthd = abs(thd - fp.thd_mean) / max(1.0, fp.thd_mean + 1e-6)
    return 0.5 * dp + 0.3 * dpf + 0.2 * dthd


def match_leakage_signature(
    fp: Fingerprint,
    p: float,
    pf: float,
    thd: float,
    voltage: float,
    deviation: float,
    transient: float = 0.0,
    plausible_range: Tuple[float, float] = (0.03, 0.30),
) -> Tuple[bool, float]:
    """
    判断当前突变是否匹配「漏电签名」而非「新开电器」。

    漏电签名：deviation 显著 + pf 抬升(向1) + 无暂态(transient≈0) + 无新谐波(thd 不增)
              + 等效阻性漏电增量落在 plausibility 区间(≈30~300mA)。

    返回：(is_leakage_signature, estimated_i_leak_a)
    """
    delta_p = p - fp.p_mean
    i_leak = max(0.0, delta_p) / voltage  # 等效阻性漏电(A)
    if i_leak <= 0:
        return False, 0.0
    no_transient = transient < fp.transient_mean * 0.3 + 1e-6
    no_new_harmonic = thd <= fp.thd_mean * 1.2
    plausible = plausible_range[0] <= i_leak <= plausible_range[1]  # 默认 30~300mA
    if deviation > 0.1 and no_transient and no_new_harmonic and plausible:
        return True, i_leak
    return False, i_leak
