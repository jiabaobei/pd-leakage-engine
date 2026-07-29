"""
leakage_engine.api.app
========================
FastAPI 服务：把算法引擎挂到网上，提供秒级实时接入与对外标准接口。

端点：
    POST /ingest             单表读数实时分析（Tier1）
    POST /analyze/station    台区对账分析（Tier2）
    GET  /localize           相关性定位（Tier3）
    GET  /export             管理端导出（时间段/线路/台区/用户 → CSV/xlsx）
    GET  /health             健康检查

运行：uvicorn leakage_engine.api.app:app --reload --port 8000
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime
from typing import Dict, List, Optional

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "src"))

from ..engine import Engine
from ..schemas import ExportRequest, MeterReading
from ..output.export import export_csv, export_xlsx
from ..output.sms import SMSComposer


app = FastAPI(title="配电网低压漏电 AI 监测引擎", version="0.1.0")
engine = Engine()


class StationAnalyzeIn(BaseModel):
    master: MeterReading
    households: List[MeterReading]


class LocalizeIn(BaseModel):
    residual: List[float]
    households: Dict[str, List[float]]
    rho: float = 0.7


@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.post("/ingest")
def ingest(reading: MeterReading):
    """流式接入：自动学习基线 + 就绪后实时判定（学习期返回 alert=None）。"""
    alert = engine.process(reading)
    return {"alert": alert.model_dump() if alert else None}


@app.post("/analyze/station")
def analyze_station(payload: StationAnalyzeIn):
    alert = engine.analyze_station_reconciliation(payload.master, payload.households)
    return {"alert": alert.model_dump() if alert else None}


@app.post("/localize")
def localize(payload: LocalizeIn):
    result = engine.localize(payload.residual, payload.households, payload.rho)
    return {"localization": [{"meter_id": m, "rho": round(r, 4)} for m, r in result]}


@app.get("/export")
def export(
    line_10kv: Optional[str] = None,
    station_id: Optional[str] = None,
    meter_id: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    only_alerts: bool = False,
    fmt: str = "csv",
):
    req = ExportRequest(
        line_10kv=line_10kv,
        station_id=station_id,
        meter_id=meter_id,
        start=datetime.fromisoformat(start) if start else None,
        end=datetime.fromisoformat(end) if end else None,
        only_alerts=only_alerts,
    )
    rows = engine.storage.query_export(req)
    suffix = ".csv" if fmt == "csv" else ".xlsx"
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    if fmt == "csv":
        export_csv(rows, path)
    else:
        export_xlsx(rows, path)
    return FileResponse(
        path, filename=f"leakage_export{suffix}", media_type="application/octet-stream"
    )
