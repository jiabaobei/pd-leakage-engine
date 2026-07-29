"""
leakage_engine.output.export
=============================
管理端导出：按任意时间段 / 10kV线路 / 台区 / 用户 导出漏电监测数据。

默认 CSV（开源通用）；若环境装有 openpyxl 则支持 .xlsx（WPS 友好）。
"""
from __future__ import annotations

import csv
from typing import List


def export_csv(rows: List[dict], path: str) -> None:
    if not rows:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write("")
        return
    cols = list(rows[0].keys())
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c) for c in cols})


def export_xlsx(rows: List[dict], path: str) -> None:
    try:
        from openpyxl import Workbook
    except ImportError as e:
        raise RuntimeError(
            "导出 .xlsx 需要 openpyxl，请先安装：pip install openpyxl（CSV 导出无需依赖）"
        ) from e
    wb = Workbook()
    ws = wb.active
    ws.title = "漏电监测数据"
    if rows:
        cols = list(rows[0].keys())
        ws.append(cols)
        for r in rows:
            ws.append([r.get(c) for c in cols])
    wb.save(path)
