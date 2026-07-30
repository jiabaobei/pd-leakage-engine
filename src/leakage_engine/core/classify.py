"""
leakage_engine.core.classify
============================
漏电类型分类：阻性漏电 / 容性绝缘受潮 / 线路侧漏电 / 窃电 / 未知。

依据：所用判定层（method）+ 物理特征（pf/Q 漂移方向）+ 基线对比。
"""
from __future__ import annotations

import math
from typing import Dict, Optional

from ..schemas import MeterReading
from .baseline import BaselineLearner
from .features import single_meter_features


def classify_leak_type(
    method: str,
    reading: MeterReading,
    features: Dict[str, float],
    baseline: BaselineLearner,
    zscore_threshold: float = 4.0,
) -> str:
    """
    method 取值：tier1a / tier1b_r / tier1b_c / tier2 / tier3。
    返回中文类型标签。
    """
    if method in ("tier2", "tier3"):
        # 线路侧 / 总保：默认线路侧漏电；若与负荷明显不匹配（非居民波动）疑似窃电，
        # 这里保守返回『线路侧漏电』，窃电判定交由对账偏差 + 业务规则在引擎层细化。
        return "线路侧漏电"

    # tier1a / tier1b：依据无功漂移方向区分阻性/容性
    q = features.get("reactive_power", float("nan"))
    if not math.isnan(q) and baseline.ready(reading.meter_id):
        zs = baseline.zscores(reading.meter_id, features)
        z_q = zs.get("reactive_power", 0.0)
        q_stat = baseline.get_stat(reading.meter_id, "reactive_power")
        q_mean = q_stat.mean if q_stat is not None else float("nan")
        # Q 显著下降（更容性 / 变负）→ 容性绝缘受潮
        if z_q <= -zscore_threshold and q < q_mean:
            return "容性绝缘受潮"
    return "阻性漏电"
