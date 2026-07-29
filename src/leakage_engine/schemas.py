"""标准数据模型（schemas）。

设计要点（面向全国可复用）：
- MeterReading 是引擎统一输入契约。各地用采系统（698.45 / 主站库 / 厂商私有）
  只需通过适配器转换为本结构，核心算法零改动。
- i_neutral（零线电流）、i_residual（台区剩余电流）均为“可选字段”：
  有则点亮 Tier1a / Tier3，无则自动降级 Tier1b / Tier2，全国不同配置均可跑。
- 电流单位统一为安培(A)，漏电阈值/输出统一为毫安(mA)。
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class MeterReading(BaseModel):
    """单只表计的某一时刻读数（用采系统一行数据经适配器转换后的标准形态）。"""

    meter_id: str
    timestamp: datetime

    # ---- 电压 ----
    voltage: float = Field(..., description="相电压(V)。单相即火线-零压；三相取 A 相或线电压按配置。")

    # ---- 相电流 ----
    i_phase: Optional[float] = Field(None, description="火线电流(A)。单相=火线；三相= A 相。串 CT，必测。")
    i_neutral: Optional[float] = Field(None, description="零线电流(A)。现代国网表可选；有则点亮 Tier1a。")
    i_b: Optional[float] = Field(None, description="三相 B 相电流(A)，可选。")
    i_c: Optional[float] = Field(None, description="三相 C 相电流(A)，可选。")

    # ---- 功率 ----
    active_power: Optional[float] = Field(None, description="有功功率 P(W)。")
    reactive_power: Optional[float] = Field(None, description="无功功率 Q(var)。负=容性(超前)。")
    power_factor: Optional[float] = Field(None, description="功率因数 pf（滞后为正）。")

    # ---- 剩余电流（Tier3，台区总漏保通信型）----
    i_residual: Optional[float] = Field(None, description="台区剩余电流(A)。来自通信型总漏保/剩余CT；可选。")

    # ---- 谐波（可选，用于指纹判别）----
    harmonics: Optional[Dict[int, float]] = Field(None, description="谐波频谱 {次数: 含有率%}。")

    # ---- 拓扑（用于导出筛选与定位）----
    station_id: Optional[str] = Field(None, description="所属台区 ID。")
    line_10kv: Optional[str] = Field(None, description="所属 10kV 线路/分段 ID。")

    # ---- 辅助 ----
    is_station_master: bool = Field(False, description="是否为台区总表（Tier2 对账用）。")
    is_residual_sensor: bool = Field(False, description="是否台区剩余电流传感器（Tier3 用）。")

    model_config = ConfigDict(extra="allow")  # 容忍各省多余字段，适配器不丢数据


class LeakageAlert(BaseModel):
    """标准化的漏电预警对象——所有输出通道（短信/工单/看板/API/总保）共享此结构。"""

    alert_id: str
    meter_id: str
    station_id: Optional[str] = None
    line_10kv: Optional[str] = None
    timestamp: datetime

    tier: str = Field(..., description="T1(<100mA) / T2(100~300mA) / T3(>300mA)。")
    leakage_ma: float = Field(..., description="估算等效剩余电流(mA)。")
    method: str = Field(..., description="判定所用的层：tier1a/tier1b_r/tier1b_c/tier2/tier3。")
    leak_type: str = Field(..., description="阻性漏电/容性绝缘受潮/线路侧漏电/窃电/未知。")
    confidence: float = Field(..., description="置信度 0~1（多源融合与指纹匹配度）。")
    evidence: Dict = Field(default_factory=dict, description="关键证据：pf/Q/相零差/相关ρ等。")
    suggestion: str = Field("", description="建议处置措施。")
    fingerprint_deviation: Optional[float] = Field(None, description="Tier1b 数据指纹偏离度。")

    def short(self) -> str:
        return (f"[{self.tier}] {self.station_id or '-'}/{self.meter_id} "
                f"漏电≈{self.leakage_ma:.0f}mA 类型={self.leak_type} 置信={self.confidence:.2f}")


class ExportRequest(BaseModel):
    """管理端导出查询条件（全部可选，留空=全部）。"""

    start: Optional[datetime] = None
    end: Optional[datetime] = None
    line_10kv: Optional[str] = None
    station_id: Optional[str] = None
    meter_id: Optional[str] = None
    only_alerts: bool = False


class FeedbackRecord(BaseModel):
    """现场核查反馈——闭环优化基线、降误报。"""

    alert_id: str
    is_true_leakage: bool
    note: str = ""
    operator: str = ""
    timestamp: datetime
