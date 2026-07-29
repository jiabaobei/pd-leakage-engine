"""核心算法单元测试：阈值分级 / 四种估算 / 相关性定位。"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import math

from leakage_engine.core.estimator import (
    ThresholdConfig,
    estimate_residual_phase_neutral,
    estimate_residual_from_pf_perturbation,
    estimate_residual_from_reactive_shift,
    estimate_residual_from_reconciliation,
)
from leakage_engine.core.localize import pearson, localize_leakage


def test_threshold_defaults():
    cfg = ThresholdConfig()
    assert cfg.classify(50) == "T1"
    assert cfg.classify(99) == "T1"
    assert cfg.classify(100) == "T2"
    assert cfg.classify(299) == "T2"
    assert cfg.classify(300) == "T3"
    assert cfg.classify(500) == "T3"


def test_threshold_configurable():
    cfg = ThresholdConfig(t1_max_ma=100, t2_max_ma=500)
    assert cfg.classify(300) == "T2"
    assert cfg.classify(500) == "T3"


def test_tier1a_phaseneutral():
    assert abs(estimate_residual_phase_neutral(5.3, 5.0) - 0.3) < 1e-9


def test_tier1b_pf():
    import math
    # 基线 5A pf0.85，注入 100mA 阻性后的真实 pf（由物理模型反算）
    I, pfL, leak = 5.0, 0.85, 0.1
    Ir = I * math.sin(math.acos(pfL))
    Iact = I * pfL + leak
    pf_m = Iact / math.sqrt(Iact ** 2 + Ir ** 2)
    i_leak = estimate_residual_from_pf_perturbation(5.0, 0.85, pf_m)
    assert i_leak is not None
    assert abs(i_leak - 0.1) < 1e-6


def test_tier1b_capacitive():
    # Q 由 660 变 594（ΔQ=66=U*0.3），i_leak=0.3
    assert abs(estimate_residual_from_reactive_shift(660, 594, 220) - 0.3) < 1e-9


def test_tier2_reconciliation():
    # gap=500, loss0=500 -> 0
    assert estimate_residual_from_reconciliation(10000, 9500, 0.05, 220) == 0.0
    # gap=1500, loss0=550 -> 950/220
    assert abs(
        estimate_residual_from_reconciliation(11000, 9500, 0.05, 220) - 950 / 220
    ) < 1e-6


def test_pearson():
    assert abs(pearson([1, 2, 3, 4, 5], [2, 4, 6, 8, 10]) - 1.0) < 1e-9
    assert abs(pearson([1, 2, 3], [3, 2, 1]) + 1.0) < 1e-9


def test_localize():
    h1 = [5.0 + 0.5 * math.sin(i / 5) for i in range(60)]
    others = {
        f"H{k}": [3.0 + 0.3 * math.sin(i / 3 + k) for i in range(60)]
        for k in range(2, 5)
    }
    residual = list(h1)  # 断零场景：剩余电流 = H1 负荷
    res = localize_leakage(residual, {"H1": h1, **others}, 0.7)
    assert res and res[0][0] == "H1"
    assert res[0][1] > 0.9
