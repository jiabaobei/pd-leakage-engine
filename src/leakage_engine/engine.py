"""
leakage_engine.engine
=====================
引擎编排：单表分析(Tier1) → 台区对账(Tier2) → 相关性定位(Tier3) → 落盘/输出。

三层级融合，补 RCD 盲区；所有阈值可调；与用采系统通过适配器解耦。
"""
from __future__ import annotations

import logging
import math
from typing import Dict, List, Optional

from .schemas import LeakageAlert, MeterReading

logger = logging.getLogger(__name__)
from .config import EngineConfig, load_config
from .core import estimator
from .core.features import single_meter_features
from .core.baseline import BaselineLearner
from .core.anomaly import detect_anomaly
from .core.classify import classify_leak_type
from .core.localize import localize_leakage
from .core.fingerprint import FingerprintStore
from .storage.base import StorageAdapter
from .storage.sqlite_store import SQLiteStore


class Engine:
    def __init__(
        self,
        cfg: Optional[EngineConfig] = None,
        storage: Optional[StorageAdapter] = None,
    ):
        self.cfg = cfg or load_config()
        self.storage = storage or SQLiteStore(self.cfg.storage.dsn)
        self.baseline = BaselineLearner(min_samples=self.cfg.baseline_min_samples)
        self.fingerprint = FingerprintStore()
        self._last_power: Dict[str, float] = {}  # 上一拍有功，用于计算暂态跳变

    # ------------------------------------------------------------------
    # 基线学习（喂正常数据，建立逐户正常态）
    # ------------------------------------------------------------------
    def update_baseline(self, r: MeterReading) -> None:
        feats = single_meter_features(r)
        self.baseline.update(r.meter_id, feats)
        # 暂态跳变：相邻拍有功功率跳变幅度，作为「无暂态」判别输入，
        # 让数据指纹的暂态检测真正工作（问题4修复）。
        p = r.active_power or 0.0
        last = self._last_power.get(r.meter_id)
        transient = abs(p - last) if last is not None else 0.0
        self._last_power[r.meter_id] = p
        self.fingerprint.learn(
            r.meter_id, p, r.power_factor or 1.0,
            feats.get("thd", 0.0) or 0.0, transient=transient,
        )

    # ------------------------------------------------------------------
    # 流式处理入口（推荐）：学习 + 分析一体
    # ------------------------------------------------------------------
    def process(self, r: MeterReading) -> Optional[LeakageAlert]:
        """
        秒级流式入口：基线未就绪时只学习不判定；就绪后先判定，
        正常读数继续滚动学习（适应季节/负荷变化），异常读数不回灌基线
        （防止漏电状态污染「正常态」）。
        """
        if not self.baseline.ready(r.meter_id):
            self.update_baseline(r)
            self.storage.save_aggregated(r, None, None, None, None)
            return None
        alert = self.analyze_single(r)
        if alert is None:
            self.update_baseline(r)
        return alert

    # ------------------------------------------------------------------
    # 单表分析（Tier1）
    # ------------------------------------------------------------------
    def analyze_single(self, r: MeterReading) -> Optional[LeakageAlert]:
        feats = single_meter_features(r)
        if not self.baseline.ready(r.meter_id):
            self.storage.save_aggregated(r, None, None, None, None)
            return None
        score, rules, max_z = detect_anomaly(
            r, feats, self.baseline, self.cfg.zscore_threshold
        )
        if score < self.cfg.alert_score_threshold:
            self.storage.save_aggregated(r, None, None, None, None)
            return None
        method, i_leak = self._estimate(r, feats, rules)
        # NaN 防御：基线缺失等异常不应产生告警，更不可虚报最高危 T3（问题1）。
        if i_leak <= 0 or math.isnan(i_leak):
            self.storage.save_aggregated(r, None, None, None, None)
            return None
        tier = estimator.classify_leakage(i_leak, self.cfg.thresholds)
        leak_type = classify_leak_type(
            method, r, feats, self.baseline, self.cfg.zscore_threshold
        )
        conf = round(min(1.0, 0.5 + score * 0.4), 2)
        alert = LeakageAlert(
            alert_id=f"{r.meter_id}@{int(r.timestamp.timestamp())}",
            meter_id=r.meter_id, station_id=r.station_id, line_10kv=r.line_10kv,
            timestamp=r.timestamp, tier=tier, leakage_ma=round(i_leak * 1000, 1),
            method=method, leak_type=leak_type, confidence=conf,
            evidence={
                "score": round(score, 3), "rules": rules, "max_z": round(max_z, 2),
                "phase_neutral_diff_A": feats.get("phase_neutral_diff"),
            },
            suggestion=self._suggest(tier),
        )
        self.storage.save_aggregated(r, alert.leakage_ma, tier, method, leak_type)
        self.storage.save_alert(alert)
        logger.info("漏电告警 %s | 户表=%s 台区=%s tier=%s %.0fmA 类型=%s 置信=%.2f",
                    alert.alert_id, r.meter_id, r.station_id, tier,
                    alert.leakage_ma, leak_type, conf)
        return alert

    def _estimate(self, r, feats, rules=()):
        # Tier1a：有零线电流，相零差 + P/Q 矢量修正（最强）
        if r.i_neutral is not None and r.i_phase is not None:
            return "tier1a", estimator.estimate_residual_phase_neutral(
                r.i_phase, r.i_neutral,
                p_w=r.active_power, q_var=r.reactive_power,
                u_v=r.voltage or self.cfg.nominal_voltage,
            )
        # Tier1b：无零线电流，pf 抬升 / Q 漂移反演
        # 通过 get_stat 安全读取基线（不再直接访问私有 _data，问题9）；
        # 任一关键基线缺失(NaN)即安全回退，避免 NaN 传播后被误分级为 T3（问题1）。
        pf_stat = self.baseline.get_stat(r.meter_id, "power_factor")
        p_stat = self.baseline.get_stat(r.meter_id, "active_power")
        q_stat = self.baseline.get_stat(r.meter_id, "reactive_power")
        pf_mean = pf_stat.mean if pf_stat is not None else float("nan")
        p_mean = p_stat.mean if p_stat is not None else float("nan")
        q_base = q_stat.mean if q_stat is not None else float("nan")
        if math.isnan(pf_mean) or math.isnan(p_mean) or math.isnan(q_base):
            # 基线不足：无法可靠反演，安全返回零（不告警），交由学习期继续累积。
            return "tier1b_r", 0.0
        u = r.voltage or self.cfg.nominal_voltage
        # 路由优先级：Q 容性漂移是「容性绝缘受潮」的特异性信号；
        # 容性漂移发生时 pf 也会连带变化，此时 pf 反演公式的
        # 「无功不变」前提被破坏、会给出虚高值，故先判容性。
        if "reactive_drift_capacitive" in rules:
            i_c = estimator.estimate_residual_from_reactive_shift(
                q_base, r.reactive_power, u
            ) or 0.0
            return "tier1b_c", i_c
        i_load = (p_mean / (u * pf_mean)) if (not math.isnan(pf_mean) and p_mean > 0) else (r.i_phase or 0.0)
        i_r = estimator.estimate_residual_from_pf_perturbation(
            i_load, pf_mean, r.power_factor or pf_mean
        ) or 0.0
        return "tier1b_r", i_r

    # ------------------------------------------------------------------
    # 台区对账（Tier2）：检测线路侧漏电 / 窃电
    # ------------------------------------------------------------------
    def analyze_station_reconciliation(
        self, master: MeterReading, households: List[MeterReading],
        normal_line_loss_ratio: Optional[float] = None,
    ) -> Optional[LeakageAlert]:
        p_total = master.active_power or 0.0
        p_sum = sum(h.active_power or 0.0 for h in households)
        ratio = normal_line_loss_ratio if normal_line_loss_ratio is not None else self.cfg.normal_line_loss_ratio
        i_leak = estimator.estimate_residual_from_reconciliation(
            p_total, p_sum, ratio, master.voltage or self.cfg.nominal_voltage
        )
        # 不论是否告警，均落盘台区总表聚合，供管理端导出历史（问题6修复）。
        agg_tier = estimator.classify_leakage(i_leak, self.cfg.thresholds) if i_leak > 0 else None
        self.storage.save_aggregated(
            master, round(i_leak * 1000, 1) if i_leak > 0 else None,
            agg_tier, "tier2", "线路侧漏电",
        )
        if i_leak <= 0:
            return None
        tier = estimator.classify_leakage(i_leak, self.cfg.thresholds)
        alert = LeakageAlert(
            alert_id=f"{master.station_id}-RECON@{int(master.timestamp.timestamp())}",
            meter_id=master.meter_id, station_id=master.station_id,
            line_10kv=master.line_10kv, timestamp=master.timestamp,
            tier=tier, leakage_ma=round(i_leak * 1000, 1), method="tier2",
            leak_type="线路侧漏电", confidence=0.85,
            evidence={
                "p_total_W": round(p_total, 1),
                "p_households_sum_W": round(p_sum, 1),
                "line_loss_ratio": ratio,
            },
            suggestion=self._suggest(tier),
        )
        self.storage.save_alert(alert)
        logger.info("台区对账告警 %s | 台区=%s 线路=%s tier=%s %.0fmA",
                    alert.alert_id, master.station_id, master.line_10kv, tier, alert.leakage_ma)
        return alert

    # ------------------------------------------------------------------
    # 相关性定位（Tier3）：台区剩余电流 × 各户负荷
    # ------------------------------------------------------------------
    def localize(
        self, residual_series: List[float],
        household_load_series: Dict[str, List[float]],
        rho_threshold: Optional[float] = None,
    ) -> List:
        return localize_leakage(
            residual_series, household_load_series,
            rho_threshold or self.cfg.localization_rho,
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _suggest(tier: str) -> str:
        return {
            "T1": "纳入周报趋势观察，暂不派单",
            "T2": "派发工单，安排现场核查",
            "T3": "实时预警，经审批后可建议分闸处置",
        }[tier]
