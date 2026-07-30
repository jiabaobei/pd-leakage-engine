"""
leakage_engine.storage.sqlite_store
====================================
SQLite 实现（本地 / 内网自托管 / 开发期免费档兜底）。

落盘策略（与容量测算结论一致）：
    - 原始秒级读数不持久（流式管道用完即弃）；
    - 仅存 15 分钟聚合 × retention_days（默认 30 天）；
    - 预警/事件全量持久（体积小、价值高）。

生产环境可换成 TimescaleDB / InfluxDB，实现同一 StorageAdapter 接口即可。
"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timedelta
from typing import List, Optional

from ..schemas import ExportRequest, LeakageAlert, MeterReading
from .base import StorageAdapter

_DDL = """
CREATE TABLE IF NOT EXISTS agg (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meter_id TEXT,
    ts_bucket TEXT,
    voltage REAL,
    i_phase REAL,
    i_neutral REAL,
    active_power REAL,
    reactive_power REAL,
    power_factor REAL,
    i_residual REAL,
    station_id TEXT,
    line_10kv TEXT,
    leakage_ma REAL,
    tier TEXT,
    method TEXT,
    leak_type TEXT
);
CREATE INDEX IF NOT EXISTS idx_agg_meter ON agg(meter_id, ts_bucket);
CREATE INDEX IF NOT EXISTS idx_agg_station ON agg(station_id, ts_bucket);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    meter_id TEXT,
    station_id TEXT,
    line_10kv TEXT,
    timestamp TEXT,
    tier TEXT,
    leakage_ma REAL,
    method TEXT,
    leak_type TEXT,
    confidence REAL,
    evidence TEXT,
    suggestion TEXT
);
"""


def _bucket(ts: datetime, minutes: int = 15) -> str:
    # 向下取整到 15 分钟桶
    m = (ts.minute // minutes) * minutes
    b = ts.replace(minute=m, second=0, microsecond=0)
    return b.isoformat()


class SQLiteStore(StorageAdapter):
    def __init__(self, dsn: str = "sqlite://./leakage.db"):
        path = dsn.replace("sqlite:///", "").replace("sqlite://", "")
        path = path.lstrip("/") if path.endswith(":memory:") else path
        if ":memory:" in path:
            path = ":memory:"
        elif path:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.executescript(_DDL)
        self.conn.commit()
        # SQLite 连接对象非线程安全；FastAPI 多协程并发下必须串行化所有访问。
        self._lock = threading.Lock()

    def save_aggregated(self, reading, leakage_ma, tier, method, leak_type):
        with self._lock:
            self.conn.execute(
                """INSERT INTO agg
                   (meter_id, ts_bucket, voltage, i_phase, i_neutral, active_power,
                    reactive_power, power_factor, i_residual, station_id, line_10kv,
                    leakage_ma, tier, method, leak_type)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    reading.meter_id, _bucket(reading.timestamp), reading.voltage,
                    reading.i_phase, reading.i_neutral, reading.active_power,
                    reading.reactive_power, reading.power_factor, reading.i_residual,
                    reading.station_id, reading.line_10kv,
                    leakage_ma, tier, method, leak_type,
                ),
            )
            # 每写必提交以保证持久性（生产环境可改为批量事务提升吞吐）。
            self.conn.commit()

    def save_alert(self, alert: LeakageAlert):
        with self._lock:
            self.conn.execute(
                """INSERT OR REPLACE INTO alerts
                   (alert_id, meter_id, station_id, line_10kv, timestamp, tier,
                    leakage_ma, method, leak_type, confidence, evidence, suggestion)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    alert.alert_id, alert.meter_id, alert.station_id, alert.line_10kv,
                    alert.timestamp.isoformat(), alert.tier, alert.leakage_ma,
                    alert.method, alert.leak_type, alert.confidence,
                    str(alert.evidence), alert.suggestion,
                ),
            )
            self.conn.commit()

    def query_export(self, req: ExportRequest) -> List[dict]:
        sql = "SELECT meter_id, ts_bucket, line_10kv, station_id, voltage, i_phase, i_neutral, active_power, reactive_power, power_factor, i_residual, leakage_ma, tier, method, leak_type FROM agg WHERE 1=1"
        params = []
        if req.start:
            sql += " AND ts_bucket >= ?"; params.append(req.start.isoformat())
        if req.end:
            sql += " AND ts_bucket <= ?"; params.append(req.end.isoformat())
        if req.line_10kv:
            sql += " AND line_10kv = ?"; params.append(req.line_10kv)
        if req.station_id:
            sql += " AND station_id = ?"; params.append(req.station_id)
        if req.meter_id:
            sql += " AND meter_id = ?"; params.append(req.meter_id)
        if req.only_alerts:
            sql += " AND tier IS NOT NULL"
        sql += " ORDER BY ts_bucket"
        with self._lock:
            cur = self.conn.execute(sql, params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def purge_expired(self, retention_days: int) -> int:
        with self._lock:
            cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat()
            cur = self.conn.execute("DELETE FROM agg WHERE ts_bucket < ?", (cutoff,))
            self.conn.commit()
            return cur.rowcount
