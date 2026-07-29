"""核心算法层（core）。

包含：
- estimator：漏电值估算（4 法）+ T1/T2/T3 可调阈值分级
- features：特征工程
- baseline：逐回路/逐户基线学习（EWMA）
- anomaly：异常检测（规则 + 统计 + 可选 ML）
- classify：漏电类型分类（阻性/容性/线路/窃电）
- localize：台区剩余电流 × 各户负荷相关性定位
- fingerprint：数据指纹判别（Tier1b）
"""
