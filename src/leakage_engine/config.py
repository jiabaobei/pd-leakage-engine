"""
leakage_engine.config
========================
统一配置加载（YAML）。所有阈值 / 线损率 / 保留期 / 适配器选择均可配置，
各单位按管理要求覆盖默认 yaml，核心算法零改动。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

import yaml

from .core.estimator import ThresholdConfig


@dataclass
class StorageConfig:
    mode: str = "sqlite"            # sqlite（内网/本地）| postgres | timescaledb（生产内网）
    dsn: str = "sqlite://./leakage.db"
    retention_days: int = 30        # 15min 聚合留存天数（默认1个月）
    raw_window_hours: int = 72      # 原始秒级短窗留存（内存/流式，落盘仅短窗）


@dataclass
class OutputConfig:
    sms_enabled: bool = True
    sms_daily_time: str = "08:00"   # 每日汇总短信发送时刻
    notify_customer: bool = False   # 默认不直接通知用电客户
    feeder_auto_trip: bool = False  # 总保联动默认人工确认（不自动分闸）


@dataclass
class EngineConfig:
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)
    normal_line_loss_ratio: float = 0.05   # 台区正常线损率默认 5%
    baseline_min_samples: int = 48         # 基线学习最少样本（≈1天15min聚合）
    zscore_threshold: float = 4.0           # 异常检测 z 分数阈值
    localization_rho: float = 0.7          # 相关性定位阈值
    nominal_voltage: float = 220.0         # 标称相电压(V)
    alert_score_threshold: float = 0.3     # 判定为漏电告警的最低异常分(0~1)
    fingerprint_plausible_min_a: float = 0.03  # 漏电指纹等效漏电下限(A)≈30mA
    fingerprint_plausible_max_a: float = 0.30  # 漏电指纹等效漏电上限(A)≈300mA
    api_token: Optional[str] = None        # 内网 REST 接口 Bearer Token；置空=不鉴权
    storage: StorageConfig = field(default_factory=StorageConfig)
    output: OutputConfig = field(default_factory=OutputConfig)


def load_config(path: Optional[str] = None) -> EngineConfig:
    """加载配置。path 为 None 时尝试 config/default.yaml，再回退默认。"""
    cfg = EngineConfig()
    candidates = [path, os.path.join(os.path.dirname(__file__), "..", "..", "config", "default.yaml")]
    for p in candidates:
        if p and os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            _apply_yaml(cfg, data)
            break
    return cfg


def _apply_yaml(cfg: EngineConfig, data: dict) -> None:
    thr = data.get("thresholds")
    if thr:
        cfg.thresholds = ThresholdConfig(
            t1_max_ma=float(thr.get("t1_max_ma", cfg.thresholds.t1_max_ma)),
            t2_max_ma=float(thr.get("t2_max_ma", cfg.thresholds.t2_max_ma)),
        )
    if "normal_line_loss_ratio" in data:
        cfg.normal_line_loss_ratio = float(data["normal_line_loss_ratio"])
    if "nominal_voltage" in data:
        cfg.nominal_voltage = float(data["nominal_voltage"])
    if "baseline_min_samples" in data:
        cfg.baseline_min_samples = int(data["baseline_min_samples"])
    if "zscore_threshold" in data:
        cfg.zscore_threshold = float(data["zscore_threshold"])
    if "localization_rho" in data:
        cfg.localization_rho = float(data["localization_rho"])
    sto = data.get("storage")
    if sto:
        cfg.storage.mode = sto.get("mode", cfg.storage.mode)
        cfg.storage.dsn = sto.get("dsn", cfg.storage.dsn)
        cfg.storage.retention_days = int(sto.get("retention_days", cfg.storage.retention_days))
    out = data.get("output")
    if out:
        cfg.output.sms_enabled = bool(out.get("sms_enabled", cfg.output.sms_enabled))
        cfg.output.sms_daily_time = out.get("sms_daily_time", cfg.output.sms_daily_time)
        cfg.output.notify_customer = bool(out.get("notify_customer", cfg.output.notify_customer))
        cfg.output.feeder_auto_trip = bool(out.get("feeder_auto_trip", cfg.output.feeder_auto_trip))
