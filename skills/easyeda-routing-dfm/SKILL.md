---
name: easyeda-routing-dfm
description: >-
  EasyEDA Pro routing quality, power trace width, acute acid-trap bend,
  high-speed 90-degree bend, differential pair length-skew, decoupling
  capacitor proximity, and RF/antenna copper keepout DFM auditor tailored for
  JLCPCB 2-layer and 4-layer PCBs. Use after routing, before copper pours, or
  during pre-fabrication PCB review.
---

# EasyEDA Pro Routing & RF Keepout DFM Auditor

Verifies routing and copper hygiene rules that standard DRC does not catch automatically.

## Rules Checked

| Rule ID | Severity | Baseline | Purpose |
|---------|----------|----------|---------|
| `TRACE_MIN_WIDTH` | ERROR | ≥ 5.0 mil (2L) / ≥ 3.5 mil (4L) | JLCPCB standard fabrication floor |
| `POWER_TRACE_WIDTH` | ERROR / WARN | Error < 8 mil, Warn < 12 mil | Prevents excessive voltage drop / heating on `VBUS/5V/3V3/VCC/VDD/GND` |
| `ACUTE_BEND` | ERROR | < 85° | Prevents acid traps during copper etching |
| `HIGHSPEED_90DEG` | WARN | 85°–95° on USB/CLK/SPI/SDIO | Encourages 45° miters on high-speed signals |
| `DIFF_PAIR_SKEW` | WARN | > 50 mil (configurable) | Flags unmatched differential pair lengths (`*_DP/*_DN`, `*_P/*_N`) |
| `KEEPOUT_COPPER` | ERROR | Any track, via, or pour in box | Enforces RF/Wi-Fi/BLE antenna copper keepout across all layers |
| `DECOUPLING_DISTANCE` | WARN | > 350 mil (~9 mm) to nearest IC pin | Ensures bypass caps sit close to IC power rails |

## Usage

```powershell
# Audit live EasyEDA Pro dump with RF antenna keepout zone (in mil)
py -3.10 <skill-path>/scripts/audit_routing_dfm.py pcb_dump.json --layers 2 --keepout 1960,0,2205,1102

# JSON output for automated pipelines
py -3.10 <skill-path>/scripts/audit_routing_dfm.py pcb_dump.json --layers 2 --max-diff-skew 20 --json
```

## Safe EasyEDA Pro Routing Workflow

1. Route and lock critical nets first (`USB_DP`/`USB_DN`, crystals, switching loops, decoupling caps).
2. Remove existing copper pours before invoking `autoroute` with `existingPrimitiveMode: 'REMOVE'`.
3. Poll `getAutoJobStatus` until `state === 'completed'`.
4. Recreate Top/Bottom GND pours (staying strictly outside RF keepout boxes) and call `rebuildAllCopperRegions()`.
5. Run `audit_routing_dfm.py` + `eda.pcb_Document.getRatlines()` (`0`) + `eda.pcb_Drc.checkDetailed({ includeGroups: true })` (`0`).
