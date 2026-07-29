"""
leakage_engine.storage.base
=============================
存储抽象接口（双模兼容）。

开发期用免费云库 / 本地 SQLite；生产期用内网自建库（数据不出网）。
两者实现同一接口，核心算法与接口零改动，仅切换适配器配置。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional

from ..schemas import ExportRequest, LeakageAlert, MeterReading


class StorageAdapter(ABC):
    @abstractmethod
    def save_aggregated(
        self,
        reading: MeterReading,
        leakage_ma: Optional[float],
        tier: Optional[str],
        method: Optional[str],
        leak_type: Optional[str],
    ) -> None:
        """落盘 15 分钟聚合记录（秒级原始仅短窗，不持久）。"""
        ...

    @abstractmethod
    def save_alert(self, alert: LeakageAlert) -> None:
        """持久化预警事件（全量，价值高，永久保留）。"""
        ...

    @abstractmethod
    def query_export(self, req: ExportRequest) -> List[dict]:
        """按时间段/线路/台区/用户导出（管理端导出功能底层）。"""
        ...

    @abstractmethod
    def purge_expired(self, retention_days: int) -> int:
        """清理超过保留期的聚合记录（默认 30 天）。返回清理条数。"""
        ...
