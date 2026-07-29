"""
leakage_engine.core.anomaly
============================
异常检测：规则 + 统计（z-score）双路触发，可选 ML 作为扩展位。

输出 anomaly_score(0~1) 与触发的规则列表，供上层分级与融合裁决。
"""
from __future__ import annotations

import math
from typing import Dict, List, Tuple

from ..schemas import MeterReading
from .baseline import BaselineLearner
from .features import single_meter_features


def detect_anomaly(
    reading: MeterReading,
    features: Dict[str, float],
    baseline: BaselineLearner,
    zscore_threshold: float = 4.0,
) -> Tuple[float, List[str], float]:
    """
    异常检测。

    规则 A（Tier1a 直接信号）：相零电流差 > 100mA 即关注，0.3A 拉满。
    规则 B（Tier1b 阻性）：pf 明显高于基线（向 1.0 抬升）。
    规则 C（Tier1b 容性）：Q 显著向容性漂移（z 分数超阈）。
    z-score 综合：取 |z| 最大值作为统计证据。

    返回：(anomaly_score 0~1, triggered_rules, max_abs_z)
    """
    rules: List[str] = []
    score = 0.0
    max_z = 0.0

    # 规则 A：相零差
    pnd = features.get("phase_neutral_diff", float("nan"))
    if not math.isnan(pnd) and pnd > 0.0:
        if pnd >= 0.1:
            rules.append("phase_neutral_diff>=100mA")
            score = max(score, min(1.0, pnd / 0.3))
        elif pnd >= 0.03:
            rules.append("phase_neutral_diff>=30mA")
            score = max(score, 0.3)

    # 规则 B / C：基线 z 分数
    if baseline.ready(reading.meter_id):
        zs = baseline.zscores(reading.meter_id, features)
        z_pf = zs.get("power_factor", 0.0)
        z_q = zs.get("reactive_power", 0.0)
        max_z = max(abs(z_pf), abs(z_q))

        pf_meas = features.get("power_factor", float("nan"))
        pf_stat = baseline._data[reading.meter_id].get("power_factor")
        pf_mean = pf_stat.mean if pf_stat is not None else float("nan")
        # pf 高于基线（向 1.0 抬升）= 阻性漏电嫌疑
        if z_pf >= zscore_threshold and not math.isnan(pf_meas) and pf_meas > pf_mean:
            rules.append("pf_uplift_above_baseline")
            score = max(score, min(1.0, 0.5 + z_pf / (2 * zscore_threshold)))
        # Q 显著下降（向容性漂移）
        if z_q <= -zscore_threshold:
            rules.append("reactive_drift_capacitive")
            score = max(score, 0.7)

    return min(1.0, score), rules, max_z
