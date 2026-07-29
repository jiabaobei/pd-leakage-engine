"""
leakage_engine.core.localize
=============================
台区剩余电流 × 各户负荷电流 → 皮尔逊相关性定位到户。

机理（已获论文/专利验证）：当某户发生 N-PE 错接 / 断零 / 户内阻性漏电时，
该户负荷电流会「全部转为台区剩余电流」，与台区剩余电流序列强正相关。
正常户与剩余电流无相关（ρ≈0）。按 ρ 降序输出疑似漏电户排序。
"""
from __future__ import annotations

import math
from typing import Dict, List, Tuple


def pearson(xs: List[float], ys: List[float]) -> float:
    """皮尔逊相关系数。样本不足或恒定序列返回 0.0。"""
    n = len(xs)
    if n < 3 or len(ys) != n:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx <= 1e-12 or dy <= 1e-12:
        return 0.0
    r = num / (dx * dy)
    return max(-1.0, min(1.0, r))


def localize_leakage(
    residual_series: List[float],
    household_load_series: Dict[str, List[float]],
    rho_threshold: float = 0.7,
) -> List[Tuple[str, float]]:
    """
    定位漏电户。

    residual_series     : 台区总剩余电流时间序列（A）
    household_load_series: {meter_id: 该户负荷电流时间序列(A)}，与 residual 等长
    rho_threshold       : 相关性定位阈值（默认 0.7）

    返回：[(meter_id, rho), ...] 按 rho 降序，仅含 ρ>=阈值 的户。
    """
    results: List[Tuple[str, float]] = []
    for mid, series in household_load_series.items():
        rho = pearson(residual_series, series)
        if rho >= rho_threshold:
            results.append((mid, rho))
    results.sort(key=lambda x: -x[1])
    return results
