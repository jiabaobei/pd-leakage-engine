# pd-leakage-monitor

**AI-powered low-voltage leakage monitoring for distribution networks.**  
Detects in-home leakage, line-side leakage, and electricity theft using only existing AMI (smart meter) data — no extra hardware required.  
Positioned as a complement to RCDs (Residual Current Devices), not a replacement.

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-14%20passed-brightgreen)]()

---

## Why this exists

- RCDs can fail, age, or be manually disabled — leaving protection gaps in rural / old transformer areas
- Early-stage leakage (tens to hundreds of mA) doesn't trip breakers, but already wastes energy, corrodes grounding, and threatens personal safety
- AMI systems already collect current / power / power factor every 15 minutes — **the leakage signature is already in the data**

## Three-tier detection system

| Tier | Method | Data required | Detects |
|------|--------|---------------|---------|
| **Tier1a** | Phase-neutral current difference + P/Q vector correction | Phase + neutral current (modern smart meters) | In-home leakage (strongest) |
| **Tier1b** | PF elevation inversion / Q capacitive drift inversion | Current + power + power factor (all smart meters) | In-home resistive / capacitive leakage |
| **Tier2** | Station total vs. per-meter reconciliation (after normal line loss deduction) | Station total meter + all household meters | Line-side leakage / theft |
| **Tier3** | Residual current × per-household load Pearson correlation | Communication-type total leakage protector (if available) | Precise leakage household localization |

**Default thresholds (fully configurable)**:  
T1 < 100mA (observe) ｜ T2 100–300mA (dispatch for inspection) ｜ T3 ≥ 300mA (real-time alert)

**False-positive suppression**: per-household EWMA baseline learning + data fingerprinting to distinguish "new resistive appliance" from "resistive leakage".

## Quick start

```bash
pip install -r requirements.txt

# Full self-check (synthetic data, end-to-end verification, no external data needed)
pytest tests/ -v

# Start API service
uvicorn leakage_engine.api.app:app --port 8000 --app-dir src
```

## API endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/ingest` | POST | Real-time single-meter reading ingestion (auto-learns baseline) |
| `/analyze/station` | POST | Station total vs. households reconciliation (Tier2) |
| `/localize` | POST | Leakage household correlation localization (Tier3) |
| `/export` | GET | Admin export: time / line / station / household filters → CSV / xlsx |
| `/health` | GET | Health check |

## AMI integration

Adapter pattern — algorithm unchanged:

- `SyntheticAdapter` — synthetic data (out-of-box self-check / demo)
- `MainStationDBAdapter` — direct read from AMI master station DB (configure SQL mapping)
- `DLMS69845Adapter` — DL/T 698.45 protocol对接 (OAD mapping configurable)

Any data source that can produce `MeterReading` (meter ID / time / voltage / current / power / pf) can be connected.

## Storage

Dual-mode: SQLite for development (zero dependencies), replaceable with internal network DB for production (implement `StorageAdapter`).  
15-minute aggregation × 30-day retention; raw second-level data kept in short windows only; all alerts fully persisted.

## Output channels

SMS (T2 per-station daily summary / T3 real-time), work orders, dashboard, API, total-protector linkage — 5 channels.  
Reuses marketing system's station-manager ↔ station mapping.

## License

Apache License 2.0 — free for national peers to use, modify, and commercialize. Contributions welcome.

## Disclaimer

This engine is a data-side monitoring method. **It cannot replace RCDs or other hardware protection devices.** Any breaker-operation recommendation must be approved by a human operator. Detection capability is constrained by meter data quality, collection frequency, and coverage.
