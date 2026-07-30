"""
leakage_engine.api.app
========================
FastAPI 服务：把算法引擎挂到网上，提供秒级实时接入与对外标准接口。

端点：
    POST /ingest             单表读数实时分析（Tier1）
    POST /analyze/station    台区对账分析（Tier2）
    POST /localize           相关性定位（Tier3）
    GET  /export             管理端导出（时间段/线路/台区/用户 → CSV/xlsx）
    GET  /health             健康检查

运行：uvicorn leakage_engine.api.app:app --reload --port 8000
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from datetime import datetime
from typing import Dict, List, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

# 既可作为包(leakage_engine.api.app)运行，也可被直接脚本调用。
# 推荐通过 `pip install -e .` 后以绝对导入访问；此处保留 sys.path 兼容回退（问题10）。
try:
    from leakage_engine.engine import Engine
    from leakage_engine.schemas import ExportRequest, MeterReading
    from leakage_engine.output.export import export_csv, export_xlsx
    from leakage_engine.output.sms import SMSComposer
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "src"))
    from leakage_engine.engine import Engine
    from leakage_engine.schemas import ExportRequest, MeterReading
    from leakage_engine.output.export import export_csv, export_xlsx
    from leakage_engine.output.sms import SMSComposer

logger = logging.getLogger(__name__)

app = FastAPI(title="配电网低压漏电 AI 监测引擎", version="0.1.0")
engine = Engine()


# ----------------------------------------------------------------------
# 可选 Bearer Token 认证（问题15）。
# 在 config.api_token 或环境变量 API_TOKEN 中设置后启用；置空则放行
#（内网隔离/可信网络场景）。启用后所有业务端点要求
# `Authorization: Bearer <token>`。
# ----------------------------------------------------------------------
_EXPECTED_TOKEN = engine.cfg.api_token or os.getenv("API_TOKEN")


def require_token(authorization: Optional[str] = Header(default=None)) -> None:
    if not _EXPECTED_TOKEN:
        return  # 未配置鉴权 → 放行
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="缺少或无效的 Authorization Bearer Token")
    if authorization[len("Bearer "):].strip() != _EXPECTED_TOKEN:
        raise HTTPException(status_code=403, detail="Token 不正确")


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
def ingest(reading: MeterReading, _: None = Depends(require_token)):
    """流式接入：自动学习基线 + 就绪后实时判定（学习期返回 alert=None）。"""
    alert = engine.process(reading)
    return {"alert": alert.model_dump() if alert else None}


@app.post("/analyze/station")
def analyze_station(payload: StationAnalyzeIn, _: None = Depends(require_token)):
    alert = engine.analyze_station_reconciliation(payload.master, payload.households)
    return {"alert": alert.model_dump() if alert else None}


@app.post("/localize")
def localize(payload: LocalizeIn, _: None = Depends(require_token)):
    result = engine.localize(payload.residual, payload.households, payload.rho)
    return {"localization": [{"meter_id": m, "rho": round(r, 4)} for m, r in result]}


@app.get("/export")
def export(
    background_tasks: BackgroundTasks,
    _: None = Depends(require_token),
    line_10kv: Optional[str] = None,
    station_id: Optional[str] = None,
    meter_id: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    only_alerts: bool = False,
    fmt: str = "csv",
):
    try:
        req = ExportRequest(
            line_10kv=line_10kv,
            station_id=station_id,
            meter_id=meter_id,
            start=datetime.fromisoformat(start) if start else None,
            end=datetime.fromisoformat(end) if end else None,
            only_alerts=only_alerts,
        )
    except ValueError:
        # 时间格式非法（如缺时间部分的日期、错拼）返回 400 而非 500（问题7）。
        raise HTTPException(
            status_code=400,
            detail="时间格式错误，请使用 ISO 8601（如 2026-01-01T00:00:00）",
        )
    rows = engine.storage.query_export(req)
    suffix = ".csv" if fmt == "csv" else ".xlsx"
    fd, path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    if fmt == "csv":
        export_csv(rows, path)
    else:
        export_xlsx(rows, path)
    # 响应发送后清理临时文件，避免长期运行磁盘泄漏（问题2）。
    background_tasks.add_task(os.remove, path)
    return FileResponse(
        path, filename=f"leakage_export{suffix}", media_type="application/octet-stream"
    )
