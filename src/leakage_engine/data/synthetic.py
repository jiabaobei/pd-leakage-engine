"""
leakage_engine.data.synthetic
================================
合成数据生成器（自检 / 演示 / 测试用）。

可以注入「已知类型、已知大小」的漏电，用于端到端验证检测、分类、分级、定位是否达标。
不依赖任何外部数据，clone 即跑即测。
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from ..schemas import MeterReading


def make_normal_reading(
    meter_id: str,
    ts: datetime,
    load_a: float,
    pf: float,
    voltage: float = 220.0,
    has_neutral: bool = True,
    harmonics: Optional[Dict[int, float]] = None,
    station_id: Optional[str] = None,
    line_10kv: Optional[str] = None,
    is_station_master: bool = False,
    is_residual_sensor: bool = False,
) -> MeterReading:
    """生成一条正常读数（无漏电）。"""
    phi = math.acos(max(-1.0, min(1.0, pf)))
    i = load_a
    p = voltage * i * pf
    q = voltage * i * math.sin(phi)
    i_neutral = i if has_neutral else None
    return MeterReading(
        meter_id=meter_id, timestamp=ts, voltage=voltage,
        i_phase=i, i_neutral=i_neutral,
        active_power=p, reactive_power=q, power_factor=pf,
        harmonics=harmonics,
        station_id=station_id, line_10kv=line_10kv,
        is_station_master=is_station_master, is_residual_sensor=is_residual_sensor,
    )


def inject_resistive_leakage(r: MeterReading, leakage_a: float) -> MeterReading:
    """
    注入「阻性漏电」：并联一个与电压同相的漏电支路。
    表计（串在火线）看到相电流增大、pf 向 1.0 抬升、P 增加；零线不变（漏电走地）。
    """
    pf0 = r.power_factor or 1.0
    phi = math.acos(max(-1.0, min(1.0, pf0)))
    i_active_base = r.i_phase * pf0               # 基线有功分量
    i_active_new = i_active_base + leakage_a      # 阻性漏电同相叠加到有功分量
    i_reactive = r.i_phase * math.sin(phi)        # 无功分量不变
    i_a_new = math.sqrt(max(0.0, i_active_new ** 2 + i_reactive ** 2))  # 矢量合成总幅值
    pf_new = i_active_new / i_a_new if i_a_new > 0 else 1.0
    p_new = r.voltage * i_active_new
    # 关键：漏电经大地回流，零线电流不变（漏电不走中性线）。
    # 故 i_phase 增大、i_neutral 保持原值 → 相零差 = 漏电值（Tier1a 正确成立）。
    update = dict(i_phase=i_a_new, power_factor=pf_new, active_power=p_new)
    return r.model_copy(update=update)


def inject_capacitive_leakage(r: MeterReading, leakage_a: float) -> MeterReading:
    """
    注入「容性绝缘受潮」：并联电容支路，Q 向容性（变负）漂移，P 基本不变，pf 略变。
    """
    q_new = (r.reactive_power or 0.0) - r.voltage * leakage_a
    p = r.active_power or 0.0
    pf_new = p / math.sqrt(max(1e-9, p ** 2 + q_new ** 2)) if p > 0 else 1.0
    return r.model_copy(update=dict(reactive_power=q_new, power_factor=pf_new))


def generate_station_dataset(
    station_id: str,
    line_10kv: str,
    n_households: int = 5,
    steps: int = 60,
    start: Optional[datetime] = None,
    step_seconds: int = 1,
    line_leak_a: float = 0.0,         # 线路侧漏电（不走户表）
    leak_household: Optional[int] = None,   # 哪户户内漏电
    leak_a: float = 0.0,
    leak_kind: str = "resistive",
    normal_line_loss_ratio: float = 0.05,
    has_neutral: bool = True,
) -> Dict[str, List[MeterReading]]:
    """
    生成一台区的完整数据集（含总表、各户表、可选剩余电流传感器）。

    返回：
        {
          "station_master": [MeterReading...],   # 台区总表
          "households": {meter_id: [MeterReading...]},
          "residual_sensor": [MeterReading...]   # 通信型总漏保剩余电流（若存在漏电户）
        }
    """
    start = start or datetime(2026, 1, 1, 0, 0, 0)
    households = {}
    for h in range(n_households):
        mid = f"{station_id}-H{h+1}"
        # 各户不同基载
        base_load = 2.0 + 1.5 * (h % 3)
        base_pf = 0.85 + 0.02 * (h % 2)
        readings = []
        for s in range(steps):
            ts = start + timedelta(seconds=s * step_seconds)
            rd = make_normal_reading(
                mid, ts, base_load, base_pf, has_neutral=has_neutral,
                station_id=station_id, line_10kv=line_10kv,
            )
            # 户内漏电注入
            if leak_household is not None and h == leak_household and leak_a > 0:
                rd = (inject_resistive_leakage(rd, leak_a) if leak_kind == "resistive"
                      else inject_capacitive_leakage(rd, leak_a))
            readings.append(rd)
        households[mid] = readings

    # 台区总表 = Σ各户 + 正常线损 + 线路侧漏电（不走户表）
    master = []
    residual = []
    for s in range(steps):
        p_sum = sum(hh[s].active_power or 0.0 for hh in households.values())
        q_sum = sum(hh[s].reactive_power or 0.0 for hh in households.values())
        i_sum = sum(hh[s].i_phase or 0.0 for hh in households.values())
        # 线路侧漏电：额外电流只过总表，不走户表
        p_leak_line = 220.0 * line_leak_a if line_leak_a > 0 else 0.0
        # 正常线损：按国网口径，线损率以「供入电量(总表)」为基数：
        #   loss = p_total * ratio  =>  p_total = (p_sum + p_leak) / (1 - ratio)
        p_total = (p_sum + p_leak_line) / max(1e-9, 1.0 - normal_line_loss_ratio)
        q_total = q_sum
        i_total = i_sum + (line_leak_a if line_leak_a > 0 else 0.0)
        ts = start + timedelta(seconds=s * step_seconds)
        mr = MeterReading(
            meter_id=f"{station_id}-MASTER", timestamp=ts, voltage=220.0,
            i_phase=i_total, active_power=p_total, reactive_power=q_total,
            power_factor=(p_total / math.sqrt(max(1e-9, p_total ** 2 + q_total ** 2)) if p_total > 0 else 1.0),
            station_id=station_id, line_10kv=line_10kv, is_station_master=True,
        )
        master.append(mr)
        # 剩余电流传感器：户内漏电户的漏电电流（经地回流）反映到台区剩余电流
        i_res = 0.0
        if leak_household is not None and leak_a > 0:
            i_res = households[f"{station_id}-H{leak_household+1}"][s].i_phase - (
                households[f"{station_id}-H{leak_household+1}"][s].i_neutral or 0.0)
            i_res = abs(i_res) + 0.02  # 叠加背景剩余电流约 20mA
        res = MeterReading(
            meter_id=f"{station_id}-RES", timestamp=ts, voltage=220.0,
            i_residual=i_res, station_id=station_id, line_10kv=line_10kv,
            is_residual_sensor=True,
        )
        residual.append(res)

    return {"station_master": master, "households": households, "residual_sensor": residual}
