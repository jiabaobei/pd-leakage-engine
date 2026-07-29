"""
leakage_engine.data.adapters
=============================
用采系统适配器（与厂商 / 协议解耦的核心设计）。

各地用采系统（699.45 / 主站库 / 厂商私有）数据，统一转换为标准 MeterReading，
核心算法零改动。新增一种数据源 = 新增一个适配器（可配置字段映射），无需改算法。

包含的适配器：
    - SyntheticAdapter      : 直接透传（合成数据 / 演示）
    - MainStationDBAdapter  : 主站关系库行（dict）转换
    - DLMS69845Adapter      : DL/T 698.45 面向对象数据交换协议风格（OAD→字段，可配置）
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from ..schemas import MeterReading


def _parse_ts(ts: Any) -> datetime:
    if isinstance(ts, datetime):
        return ts
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(float(ts))
    if isinstance(ts, str):
        s = ts.strip().replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(s)
        except ValueError:
            # 尝试无冒号时区
            return datetime.fromisoformat(s.replace("+0000", "+00:00"))
    raise ValueError(f"无法解析 timestamp: {ts!r}")


class BaseAdapter:
    def to_reading(self, raw: Any) -> MeterReading:
        raise NotImplementedError


class SyntheticAdapter(BaseAdapter):
    """合成数据 / 演示：传入即 MeterReading，直接透传。"""
    def to_reading(self, raw: MeterReading) -> MeterReading:
        return raw


class MainStationDBAdapter(BaseAdapter):
    """
    主站关系库行 → MeterReading。
    raw 形如：{'meter_id': 'xxx', 'ts': '2026-01-01T00:00:00', 'u': 220.0,
               'ia': 5.0, 'in': 4.95, 'p': 1056.0, 'q': 660.0, 'pf': 0.85,
               'station': 'S1', 'line': 'L1'}
    """
    def to_reading(self, row: Dict[str, Any]) -> MeterReading:
        return MeterReading(
            meter_id=str(row["meter_id"]),
            timestamp=_parse_ts(row["ts"] if "ts" in row else row.get("timestamp")),
            voltage=float(row.get("u", row.get("voltage", 220.0))),
            i_phase=_opt(row, "ia", "i_phase"),
            i_neutral=_opt(row, "in", "i_neutral"),
            i_b=_opt(row, "ib", "i_b"),
            i_c=_opt(row, "ic", "i_c"),
            active_power=_opt(row, "p", "active_power"),
            reactive_power=_opt(row, "q", "reactive_power"),
            power_factor=_opt(row, "pf", "power_factor"),
            i_residual=_opt(row, "ires", "i_residual"),
            station_id=row.get("station") or row.get("station_id"),
            line_10kv=row.get("line") or row.get("line_10kv"),
            is_station_master=bool(row.get("is_station_master", False)),
            is_residual_sensor=bool(row.get("is_residual_sensor", False)),
        )


class DLMS69845Adapter(BaseAdapter):
    """
    DL/T 698.45 面向对象数据交换协议风格适配器。

    698.45 用 OAD（对象属性描述符）寻址数据。实际部署时，各厂商 OAD 不完全一致，
    因此 mapping 做成可配置：{标准字段名: OAD字符串}。

    示例 raw（紧凑 dict）：
        {'40010200': 5.0, '40010201': 4.95, '40020200': 1056.0, '3000': '2026-01-01T00:00:00'}
    """
    DEFAULT_MAPPING = {
        "i_phase": "40010200",
        "i_neutral": "40010201",
        "i_b": "40010202",
        "i_c": "40010203",
        "active_power": "40020200",
        "reactive_power": "40020201",
        "power_factor": "40030200",
        "voltage": "40000100",
        "i_residual": "40040200",
        "timestamp": "3000",
        "meter_id": "meter_id",   # 由外层上下文提供
    }

    def __init__(self, mapping: Optional[Dict[str, str]] = None, default_meter_id: str = "unknown"):
        self.mapping = mapping or self.DEFAULT_MAPPING
        self.default_meter_id = default_meter_id

    def to_reading(self, msg: Dict[str, Any], meter_id: Optional[str] = None) -> MeterReading:
        m = self.mapping
        get = lambda f, raw_f=None: msg.get(m.get(f, raw_f or f))
        return MeterReading(
            meter_id=str(meter_id or msg.get("meter_id", self.default_meter_id)),
            timestamp=_parse_ts(get("timestamp")),
            voltage=_f(get("voltage")) or 220.0,
            i_phase=_f(get("i_phase")),
            i_neutral=_f(get("i_neutral")),
            i_b=_f(get("i_b")),
            i_c=_f(get("i_c")),
            active_power=_f(get("active_power")),
            reactive_power=_f(get("reactive_power")),
            power_factor=_f(get("power_factor")),
            i_residual=_f(get("i_residual")),
        )


def _opt(row: Dict[str, Any], *keys: str) -> Optional[float]:
    for k in keys:
        if k in row and row[k] is not None:
            try:
                return float(row[k])
            except (TypeError, ValueError):
                return None
    return None


def _f(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
