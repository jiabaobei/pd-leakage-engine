"""
leakage_engine.output.sms
============================
短信分级编制（复用用采/营销现有短信通道，按管理者辖区台区汇总）。

分级频率（用户确认）：
    T1 低：无短信（仅看板 + 周报）
    T2 中：每日 1 条，按管理者辖区台区汇总
    T3 高：实时单条插播（约 5 分钟内），不进日汇总
"""
from __future__ import annotations

from typing import Dict, List

from ..schemas import LeakageAlert


class SMSComposer:
    @staticmethod
    def compose_daily_summary(manager: str, station_reports: Dict[str, List[LeakageAlert]]) -> str:
        """按管理者辖区台区汇总编制每日短信。"""
        lines = [f"【漏电监测日报】{manager} 您好，今日辖区台区漏电汇总："]
        total = 0
        for sid, alerts in station_reports.items():
            t2 = [a for a in alerts if a.tier == "T2"]
            t3 = [a for a in alerts if a.tier == "T3"]
            if not t2 and not t3:
                continue
            total += len(t2) + len(t3)
            lines.append(f"· 台区{sid}：中危(T2){len(t2)}条、高危(T3){len(t3)}条")
            for a in (t3 + t2)[:3]:
                lines.append(f"    - {a.meter_id} 漏电≈{a.leakage_ma:.0f}mA {a.leak_type}")
        if total == 0:
            return f"【漏电监测日报】{manager} 您好，今日辖区内无新增中/高危漏电告警。"
        lines.append("请登录系统核查处置，详情见导出报表。")
        return "\n".join(lines)

    @staticmethod
    def compose_realtime_t3(alert: LeakageAlert) -> str:
        """T3 高危实时插播短信。"""
        return (
            f"【高危漏电预警】{alert.station_id or '-'}/{alert.meter_id} "
            f"疑似{alert.leak_type}，漏电≈{alert.leakage_ma:.0f}mA，"
            f"置信度{alert.confidence:.0%}。"
            f"请立即现场核查，必要时经审批后建议分闸。"
        )
