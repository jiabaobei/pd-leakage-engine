# 配电网低压漏电 AI 监测引擎
### Distribution Network Low-Voltage Leakage AI Monitoring Engine

> 不加装任何硬件，仅用 **用电信息采集系统（用采/AMI）已有数据**，实现户内漏电、
> 线路侧漏电与窃电的 AI 监测、分级预警与漏电户定位。
> **定位：RCD（剩余电流保护器）的补充，不是替代。**

[![Tests](https://img.shields.io/badge/tests-14%20passed-brightgreen)]()
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)]()
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()

---

## 为什么需要它

- RCD 会拒动、老化、被人为退出；农村/老旧台区大量存在保护死区。
- 漏电初期（几十~几百 mA）不会跳闸，但已在耗电、腐蚀接地体、威胁人身安全。
- 用采系统每天都在采集电流/功率/功率因数——这些数据里**已经藏着漏电的痕迹**。

## 三层检测体系

| 层级 | 方法 | 依赖数据 | 检测对象 |
|------|------|----------|----------|
| **Tier1a** | 相零电流差 + P/Q 矢量修正 | 相线电流 + 零线电流（现代国网表常见） | 户内漏电（最强） |
| **Tier1b** | pf 抬升反演 / Q 容性漂移反演 | 电流 + 功率 + 功率因数（所有智能表都有） | 户内阻性/容性漏电 |
| **Tier2** | 台区总户对账（扣正常线损） | 台区总表 + 各户表 | 线路侧漏电 / 窃电 |
| **Tier3** | 剩余电流×各户负荷 Pearson 相关 | 通信型总漏保（若有） | 漏电户精确定位 |

**分级阈值（默认，完全可配置）**：T1 < 100mA（观察）｜T2 100~300mA（派单核查）｜T3 ≥ 300mA（实时预警）

**误报抑制**：逐户 EWMA 基线学习 + 数据指纹判别，区分「新开阻性电器」与「阻性漏电」。

## 快速开始

```bash
pip install -r requirements.txt

# 全量自检（合成数据端到端验证，无需任何外部数据）
pytest tests/ -v

# 启动服务
uvicorn leakage_engine.api.app:app --port 8000 --app-dir src
```

## API

| 端点 | 方法 | 说明 |
|------|------|------|
| `/ingest` | POST | 秒级流式接入单表读数（自动学基线 + 就绪后实时判定） |
| `/analyze/station` | POST | 台区总户对账（Tier2） |
| `/localize` | POST | 漏电户相关性定位（Tier3） |
| `/export` | GET | 管理导出：时间/线路/台区/户 筛选 → CSV / xlsx |
| `/health` | GET | 健康检查 |

## 接入用采系统

适配器模式，算法零改动：

- `SyntheticAdapter` — 合成数据（开箱自检/演示）
- `MainStationDBAdapter` — 用采主站库直读（配置 SQL 映射即可）
- `DLMS69845Adapter` — DL/T 698.45 规约对接（OAD 映射可配置）

任何数据源只要能填出 `MeterReading`（表号/时间/电压/电流/功率/pf），即可接入。

## 存储

双模：开发用 SQLite（零依赖），生产可替换为内网自建库（实现 `StorageAdapter` 即可）。
15 分钟聚合 × 30 天保留，秒级原始数据仅短窗口，告警全量持久化。

## 输出

短信（T2 按台区日汇总 / T3 实时）、工单、看板、API、总保联动 5 通道；
复用营销系统台区经理↔台区映射。

## 许可

Apache License 2.0 — 全国同行可自由使用、修改、商用，欢迎共建。

## 免责声明

本引擎是数据侧监测手段，**不能替代 RCD 等硬件保护装置**。任何分闸处置建议
须经人工审批。检测能力受表计数据质量、采集频率与覆盖率约束。
