"""
leakage_engine.core.estimator
=================================
配电网低压漏电 AI 监测引擎 —— 漏电值估算与严重度分级核心算法

功能：
    通过用采系统可监测的变量（相线电流、零线电流、功率因数、无功功率、
    有功功率，以及可选的总表 / 通信型总漏保数据），估算用户侧或线路侧的
    **等效漏电电流**，并依据可调阈值将漏电事件划分为 T1 / T2 / T3 三级。

设计要点：
    1. 与硬件解耦：
       - 有零线电流互感器（现代国网表常见）→ Tier1a 直接相零电流差；
       - 无零线电流 → Tier1b 通过 pf / Q 扰动反演等效漏电电流。
    2. 阈值默认按用户要求（T1<100mA / T2 100~300mA / T3>300mA），
       但完全可配置（ThresholdConfig，可供各单位按管理要求注入）。
    3. 所有估算值均为「等效剩余电流」，内部以安培(A)计算，分级时换算为毫安(mA)。
    4. 每种估算方法都标注了适用条件与盲点，便于上层融合裁决。

单位约定：电流一律 A（安培），电压 V（伏特），功率 W（瓦特），无功 var（乏）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional


# ===========================================================================
# 1. 阈值配置（默认按用户要求，可调）
# ===========================================================================
@dataclass
class ThresholdConfig:
    """
    漏电严重度分级阈值（单位：毫安 mA）。

        T1: 漏电 <  t1_max_ma            （默认 < 100mA，绝缘早期 / 轻微）
        T2: t1_max_ma <= 漏电 < t2_max_ma（默认 100~300mA，线路侧 / 需现场核查）
        T3: 漏电 >= t2_max_ma           （默认 >= 300mA，高危 / 建议分闸）

    默认值即用户指定值；各单位可按管理要求通过构造参数或配置文件覆盖。
    """

    t1_max_ma: float = 100.0
    t2_max_ma: float = 300.0
    _EPS_MA: float = 1e-6  # 容差：吸收浮点边界误差（1e-6 mA ≈ 1e-9 A，远小于实际分辨率）

    def classify(self, leakage_ma: float) -> str:
        """将漏电电流(mA)映射到 T1 / T2 / T3。

        边界约定（按用户要求）：T1<100 / T2 100~300 / T3>300。
        采用严格边界（<100→T1，[100,300)→T2，>=300→T3），
        与用户定义一致；浮点边界毛刺由上游估算精度自然吸收。
        """
        if math.isnan(leakage_ma):
            # 上游应已拦截 NaN；此处作为最后防线，绝不虚报最高危 T3
            # —— 降级为最低危 T1，交由运维核查而非误派高危工单。
            return "T1"
        if leakage_ma < self.t1_max_ma - self._EPS_MA:
            return "T1"
        if leakage_ma < self.t2_max_ma - self._EPS_MA:
            return "T2"
        return "T3"

    def describe(self) -> str:
        return (
            f"T1=<{self.t1_max_ma:.0f}mA | "
            f"T2={self.t1_max_ma:.0f}~{self.t2_max_ma:.0f}mA | "
            f"T3>={self.t2_max_ma:.0f}mA"
        )


# ===========================================================================
# 2. Tier1a —— 有零线电流：直接相零电流差
# ===========================================================================
def estimate_residual_phase_neutral(
    i_phase_a: float,
    i_neutral_a: float,
    p_w: Optional[float] = None,
    q_var: Optional[float] = None,
    u_v: Optional[float] = None,
) -> float:
    """
    通过「相线电流 - 零线电流」估算等效漏电电流（Tier1a，最强、覆盖最广）。

    原理：单相 220V 中，零线承载相线的回流电流。当设备漏电经大地（而非中性线）
    回流时，零线只承载负载电流，相线 = 负载 + 漏电（矢量和）。

    (1) 幅值差近似（仅有电流幅值时）：
            I_res ≈ |I_phase - I_neutral|
        注意：负载 pf<1 且漏电为阻性时，两矢量不共线，幅值差会**低估**
        真实漏电（如 pf=0.85、漏 300mA 时幅值差仅 ≈260mA）。

    (2) 矢量修正（有 P/Q/U 时，推荐）：
        阻性漏电与电压同相、只贡献有功；负载无功全部经零线回流，故
            I_load_active = sqrt(I_neutral² - (Q/U)²)
            I_leak        = P/U - I_load_active
        该式在阻性漏电下**精确**恢复漏电幅值。

    实现：两法都算，取较大者（容性漏电时 (2) 失效趋 0，由 (1) 兜底）。

    适用：表计具备零线电流互感器（现代国网智能电表常见）。

    参数：i_phase_a / i_neutral_a 电流幅值(A)；p_w 有功(W)、q_var 无功(var)、
          u_v 电压(V) 可选，提供后启用矢量修正。
    返回（A）：等效剩余电流幅值。
    """
    est_scalar = abs(i_phase_a - i_neutral_a)
    est_vector = 0.0
    if p_w is not None and q_var is not None and u_v and u_v > 0:
        i_load_reactive = abs(q_var) / u_v
        i_load_active_sq = i_neutral_a * i_neutral_a - i_load_reactive * i_load_reactive
        if i_load_active_sq >= 0.0:
            est_vector = max(0.0, p_w / u_v - math.sqrt(i_load_active_sq))
    return max(est_scalar, est_vector)


# ===========================================================================
# 3. Tier1b-1 —— 无零线电流：阻性漏电的 pf 抬升反演
# ===========================================================================
def estimate_residual_from_pf_perturbation(
    i_load_a: float, pf_load: float, pf_measured: float
) -> Optional[float]:
    """
    无零线电流时，通过功率因数向 1.0 抬升反演等效「阻性」漏电电流（Tier1b）。

    电路模型：感性负载 I_L(pf_L) 上并联一个与电压同相的阻性漏电 I_leak。
        I_r    = I_L * sin(phi_L)                 # 无功分量不变（阻性漏电不加无功）
        I_a    = I_r * pf_m / sqrt(1 - pf_m^2)    # 由实测 pf 反推总有功分量
        I_leak = I_a - I_L * pf_L

    反演成立的前提：负载本身有「无功基线」（带电机的冰箱/空调/洗衣机等）。
    纯阻性负载(pf=1.0)发生纯阻性漏电时 pf 不变 —— 该情形为单表盲点，
    须由 Tier2 / Tier3 兜底（详见 blind_spot_note）。

    参数（A / 无量纲）：
        i_load_a    : 基线负荷电流幅值（由逐回路基线学习得到）
        pf_load     : 基线负荷功率因数（感性滞后，0 < pf <= 1）
        pf_measured : 实测功率因数（应 > pf_load，漏电使其向 1 抬升）
    返回（A）：等效阻性漏电电流；若 pf 无抬升或参数无效，返回 None。
    """
    if pf_load <= 0 or pf_measured <= pf_load or pf_measured >= 1.0:
        return None
    i_r = i_load_a * math.sqrt(max(0.0, 1.0 - pf_load * pf_load))
    denom = math.sqrt(max(1e-12, 1.0 - pf_measured * pf_measured))
    i_a = i_r * pf_measured / denom
    i_leak = i_a - i_load_a * pf_load
    return max(0.0, i_leak)


# ===========================================================================
# 4. Tier1b-2 —— 无零线电流：容性绝缘受潮的 Q 漂移反演
# ===========================================================================
def estimate_residual_from_reactive_shift(
    q_baseline_var: float, q_measured_var: float, u_v: float
) -> Optional[float]:
    """
    通过无功功率向容性（超前 / 变负）漂移反演等效「容性」绝缘漏电电流（Tier1b）。

    适用：负载或线路受潮，产生并联电容支路（容性泄漏）。
    模型：绝缘受潮引入并联电容，使无功电流超前。等效漏电电流
        I_leak ≈ |ΔQ| / U，其中 ΔQ = q_baseline - q_measured（容性使 Q 下降/变负）。
    仅当 Q 明显向容性漂移（ΔQ > 0，即实测更容性）时有效。

    参数：q_baseline_var 基线无功(var)；q_measured_var 实测无功(var)；u_v 标称电压(V)。
    返回（A）：等效容性漏电电流；无漂移返回 0.0。
    """
    if u_v <= 0:
        return None
    dq = q_baseline_var - q_measured_var  # 容性使 Q 下降 => dq > 0
    if dq <= 0:
        return 0.0
    return dq / u_v


# ===========================================================================
# 5. Tier2 —— 总户对账：台区总表功率 - 各户表功率之和
# ===========================================================================
def estimate_residual_from_reconciliation(
    p_total_w: float,
    p_households_sum_w: float,
    normal_line_loss_ratio: float,
    u_v: float,
) -> float:
    """
    总户对账：检测「不走任何户表的电流」—— 即供电线路/表前侧漏电或绕表窃电（Tier2）。

    模型：
        正常线损  P_loss0 = p_total * normal_line_loss_ratio
        异常漏电功 P_leak = max(0, (p_total - p_households_sum) - P_loss0)
        等效漏电  I_leak ≈ P_leak / U
    仅「超出正常线损的部分」才计入漏电，以抑制线损自然波动引起的误报。

    参数：p_total_w 台区总表总有功(W)；p_households_sum_w 各户表有功之和(W)；
          normal_line_loss_ratio 正常线损率（国网台区一般 0~10%）；u_v 标称相电压(V)。
    返回（A）：等效线路侧漏电电流。
    """
    if u_v <= 0:
        return 0.0
    line_gap = p_total_w - p_households_sum_w
    loss0 = p_total_w * normal_line_loss_ratio
    p_leak = max(0.0, line_gap - loss0)
    return p_leak / u_v


# ===========================================================================
# 6. Tier3 —— 通信型总漏保：剩余电流传感器直接读数
# ===========================================================================
def estimate_residual_from_sensor(i_residual_a: float) -> float:
    """通信型总漏保/台区剩余电流传感器的直接读数（Tier3）。单位 A。"""
    return abs(i_residual_a)


# ===========================================================================
# 7. 统一分级入口
# ===========================================================================
def classify_leakage(
    estimated_leakage_a: float, cfg: Optional[ThresholdConfig] = None
) -> str:
    """
    将估算出的等效漏电电流(A)映射为 T1 / T2 / T3 等级。
    cfg 为 None 时使用默认阈值（T1<100 / T2 100~300 / T3>300 mA）。
    """
    cfg = cfg or ThresholdConfig()
    return cfg.classify(estimated_leakage_a * 1000.0)


# ===========================================================================
# 8. 盲点提示（供上层融合裁决参考）
# ===========================================================================
def blind_spot_note() -> str:
    return (
        "单表 pf/Q 法(Tier1b)对『纯阻性负载 + 纯阻性故障』不可分辨"
        "（pf 恒为 1.0、Q 不变）。该情形须由 Tier1a(零线电流) / "
        "Tier2(总户对账) / Tier3(剩余电流相关定位) 兜底。"
    )


if __name__ == "__main__":
    cfg = ThresholdConfig()
    print("默认分级阈值:", cfg.describe())
    print("相零差 0.3A ->", classify_leakage(0.3, cfg))
    print("pf反演 0.101A ->", classify_leakage(0.101, cfg))
    print("容性 0.3A ->", classify_leakage(0.3, cfg))
    print(blind_spot_note())
