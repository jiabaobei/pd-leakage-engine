"""端到端测试：基线学习 → 注入已知漏电 → 检测/分类/分级/对账/定位/导出。"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from datetime import datetime

from leakage_engine.engine import Engine
from leakage_engine.storage.sqlite_store import SQLiteStore
from leakage_engine.data.synthetic import (
    make_normal_reading,
    inject_resistive_leakage,
    inject_capacitive_leakage,
    generate_station_dataset,
)
from leakage_engine.schemas import ExportRequest
from leakage_engine.output.sms import SMSComposer


def _eng():
    return Engine(storage=SQLiteStore("sqlite:///:memory:"))


def test_e2e_tier1a_resistive():
    """有零线 + 300mA 阻性漏电 → T3 / tier1a / ≈300mA。"""
    eng = _eng()
    for i in range(50):
        rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 0, i), 5.0, 0.85, has_neutral=True)
        eng.update_baseline(rd)
    rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 1, 0), 5.0, 1.0, has_neutral=True)
    rd2 = inject_resistive_leakage(rd, 0.3)
    alert = eng.analyze_single(rd2)
    assert alert is not None
    assert alert.tier == "T3"
    assert alert.method == "tier1a"
    assert abs(alert.leakage_ma - 300) < 5


def test_e2e_tier1b_resistive():
    """无零线 + 100mA 阻性漏电 → T2 / tier1b_r / ≈100mA。"""
    eng = _eng()
    for i in range(50):
        rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 0, i), 5.0, 0.85, has_neutral=False)
        eng.update_baseline(rd)
    rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 1, 0), 5.0, 0.85, has_neutral=False)
    rd2 = inject_resistive_leakage(rd, 0.1)
    alert = eng.analyze_single(rd2)
    assert alert is not None
    assert alert.tier == "T2"
    assert alert.method == "tier1b_r"
    assert abs(alert.leakage_ma - 100) < 15


def test_e2e_tier1b_capacitive():
    """无零线 + 300mA 容性绝缘受潮 → T3 / tier1b_c。"""
    eng = _eng()
    for i in range(50):
        rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 0, i), 5.0, 0.85, has_neutral=False)
        eng.update_baseline(rd)
    rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 1, 0), 5.0, 0.85, has_neutral=False)
    rd2 = inject_capacitive_leakage(rd, 0.3)
    alert = eng.analyze_single(rd2)
    assert alert is not None
    assert alert.tier == "T3"
    assert alert.method == "tier1b_c"


def test_e2e_tier2_reconciliation():
    """线路侧漏电 200mA → T2 / tier2 / ≈200mA。"""
    ds = generate_station_dataset("S1", "L1", n_households=3, steps=5, line_leak_a=0.2)
    master = ds["station_master"][0]
    households = [hh[0] for hh in ds["households"].values()]
    eng = _eng()
    alert = eng.analyze_station_reconciliation(master, households)
    assert alert is not None
    assert alert.method == "tier2"
    assert alert.tier == "T2"
    assert abs(alert.leakage_ma - 200) < 10


def test_e2e_full_station_with_export():
    """完整：基线 + 单表 300mA 漏电 + 导出落盘。"""
    ds = generate_station_dataset(
        "S1", "L1", n_households=4, steps=60,
        leak_household=0, leak_a=0.3, leak_kind="resistive", has_neutral=True,
    )
    eng = _eng()
    ds0 = generate_station_dataset("S1", "L1", n_households=4, steps=50)
    for hh in ds0["households"].values():
        for rd in hh:
            eng.update_baseline(rd)
    alert = eng.analyze_single(ds["households"]["S1-H1"][0])
    assert alert is not None
    assert alert.tier == "T3"
    # 导出验证
    rows = eng.storage.query_export(ExportRequest(station_id="S1"))
    assert len(rows) >= 1
    assert any(r["tier"] == "T3" for r in rows)


def test_sms_compose():
    """T3 实时短信编制。"""
    eng = _eng()
    for i in range(50):
        rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 0, i), 5.0, 0.85, has_neutral=True)
        eng.update_baseline(rd)
    rd = make_normal_reading("H1", datetime(2026, 1, 1, 0, 1, 0), 5.0, 1.0, has_neutral=True)
    rd2 = inject_resistive_leakage(rd, 0.3)
    alert = eng.analyze_single(rd2)
    sms = SMSComposer.compose_realtime_t3(alert)
    assert "高危" in sms and "300" in sms
