"""
leakage_engine.core.baseline
=============================
逐回路 / 逐户基线学习（EWMA 滚动统计）。

解决核心难题：「阻性漏电 ≡ 新开阻性电器，单表不可区分」。
通过逐户学习正常态的 (P, pf, Q) 统计分布，将「无对应负荷事件却持续
偏移 / 缓变漂移」识别为异常，抑制「开个电器」造成的同形误报。

采用 EWMA（指数加权移动平均）适应季节性/日内节律，无需长期存储全量数据。
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class MetricStat:
    mean: float = float("nan")
    std: float = 0.0
    n: int = 0

    def update(self, x: float, alpha: float = 0.05) -> None:
        if math.isnan(x):
            return
        if self.n == 0 or math.isnan(self.mean):
            self.mean = x
            self.std = 0.0
        else:
            prev = self.mean
            self.mean = alpha * x + (1 - alpha) * prev
            # Welford 式增量方差（EWMA 近似）
            var = (1 - alpha) * (self.std * self.std + alpha * (x - prev) * (x - prev))
            self.std = math.sqrt(max(0.0, var))
        self.n += 1

    def zscore(self, x: float) -> float:
        if math.isnan(x) or self.n < 2 or math.isnan(self.mean):
            return 0.0
        # std 下限：防止「基线过于平稳(std→0)」导致 z-score 失效/爆炸。
        # 取 max(实测std, 0.1%·|mean|, 1e-6)，兼顾平稳负荷与真实噪声。
        std_eff = max(self.std, abs(self.mean) * 0.001, 1e-6)
        return (x - self.mean) / std_eff

    def to_dict(self) -> dict:
        return {"mean": self.mean, "std": self.std, "n": self.n}

    @classmethod
    def from_dict(cls, d: dict) -> "MetricStat":
        return cls(mean=d.get("mean", float("nan")), std=d.get("std", 0.0), n=d.get("n", 0))


# 学习的指标
_METRICS = ("power_factor", "reactive_power", "active_power", "phase_neutral_diff")


class BaselineLearner:
    """按 meter_id 维护多指标 EWMA 基线。"""

    def __init__(self, alpha: float = 0.05, min_samples: int = 48):
        self.alpha = alpha
        self.min_samples = min_samples
        # meter_id -> {metric: MetricStat}
        self._data: Dict[str, Dict[str, MetricStat]] = defaultdict(
            lambda: {m: MetricStat() for m in _METRICS}
        )

    def update(self, meter_id: str, features: Dict[str, float]) -> None:
        store = self._data[meter_id]
        for m in _METRICS:
            if m in features and not math.isnan(features[m]):
                store[m].update(features[m], self.alpha)

    def ready(self, meter_id: str) -> bool:
        """基线是否足以判定（样本数达标）。"""
        for m in _METRICS:
            if self._data[meter_id][m].n >= self.min_samples:
                return True
        return False

    def get_stat(self, meter_id: str, metric: str) -> Optional["MetricStat"]:
        """安全读取某指标统计（封装私有 _data，避免外部直接访问）。

        指标名见 _METRICS；查询不存在的户表或指标返回 None。
        """
        store = self._data.get(meter_id)
        if store is None:
            return None
        return store.get(metric)

    def zscores(self, meter_id: str, features: Dict[str, float]) -> Dict[str, float]:
        out = {}
        store = self._data[meter_id]
        for m in _METRICS:
            if m in features:
                out[m] = store[m].zscore(features[m])
        return out

    def serialize(self) -> str:
        return json.dumps(
            {mid: {m: s.to_dict() for m, s in store.items()} for mid, store in self._data.items()}
        )

    def load(self, payload: str) -> None:
        raw = json.loads(payload)
        for mid, store in raw.items():
            self._data[mid] = {m: MetricStat.from_dict(d) for m, d in store.items()}
