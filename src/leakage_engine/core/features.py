"""
leakage_engine.core.features
=============================
特征工程：从单只表计的 MeterReading 提取物理特征向量，
供异常检测、分类、指纹判别使用。

所有特征均为「可由用采系统现有数据直接计算得到」的量，
不依赖额外硬件。
"""
from __future__ import annotations

import math
from typing import Dict, Optional

from ..schemas import MeterReading


def single_meter_features(r: MeterReading) -> Dict[str, float]:
    """
    单表基础特征（220V 单相 / 380V 三相通用）。

    返回字典（单位与原读数一致）：
        phase_neutral_diff : 相线-零线电流幅值差（A），NaN 表示无零线数据
        zero_sequence      : 三相电流矢量近似零序（A），需三相数据
        active_power       : 有功 P (W)
        reactive_power     : 无功 Q (var，负=容性)
        power_factor       : 功率因数 pf
        thd                : 谐波畸变率(%)（由 harmonics 计算，无则 NaN）
        apparent_power     : 视在功率 S (VA)
    """
    feats: Dict[str, float] = {}
    # 相零差
    if r.i_phase is not None and r.i_neutral is not None:
        feats["phase_neutral_diff"] = abs(r.i_phase - r.i_neutral)
    else:
        feats["phase_neutral_diff"] = float("nan")
    # 三相零序电流（矢量）：I0 ≈ |Ia + Ib + Ic|（取幅值和近似，缺相则无定义）。
    # 注意：零序是三相电流之矢量和，与零线电流无关，故不加入 i_neutral。
    if r.i_phase is not None and r.i_b is not None and r.i_c is not None:
        feats["zero_sequence"] = abs(r.i_phase + r.i_b + r.i_c)
    else:
        feats["zero_sequence"] = float("nan")
    feats["active_power"] = r.active_power if r.active_power is not None else float("nan")
    feats["reactive_power"] = r.reactive_power if r.reactive_power is not None else float("nan")
    feats["power_factor"] = r.power_factor if r.power_factor is not None else float("nan")
    feats["apparent_power"] = (
        math.sqrt(max(0.0, (r.active_power or 0.0) ** 2 + (r.reactive_power or 0.0) ** 2))
        if r.active_power is not None else float("nan")
    )
    feats["thd"] = _thd(r.harmonics) if r.harmonics else float("nan")
    return feats


def _thd(harmonics: Dict[int, float]) -> float:
    """由谐波含有率字典计算总谐波畸变率 THD(%)。"""
    if not harmonics:
        return 0.0
    fund = harmonics.get(1, 0.0)
    if fund <= 0:
        return 0.0
    h_sum = 0.0
    for k, v in harmonics.items():
        if k != 1:
            h_sum += v * v
    return math.sqrt(h_sum) / fund * 100.0


def reactive_drift(q_baseline: Optional[float], q_measured: Optional[float]) -> float:
    """无功漂移量（var）。>0 表示向容性（Q 下降/变负）漂移。"""
    if q_baseline is None or q_measured is None:
        return 0.0
    return q_baseline - q_measured
