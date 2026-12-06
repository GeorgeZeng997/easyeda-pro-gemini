# easyeda-pro-gemini

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(stdlib%20only)-brightgreen.svg)]()
[![Release](https://img.shields.io/badge/Version-v1.0.0-orange.svg)](https://github.com/GeorgeZeng997/easyeda-pro-gemini/releases)

**Full-stack hardware design review, EMC pre-compliance, and DFM guardrail plugin for EasyEDA Pro V3 (`.eprj3` / `.esch2` / `.epcb2`) and JLCPCB — built natively for Google Antigravity and Gemini CLI.**

> **Zero third-party dependencies (Python 3.10+ stdlib only) · Offline native `.eprj3`/`.esch2`/`.epcb2` parsers · No running EDA client required.**  
> Default EasyEDA Pro DRC catches copper spacing and net connectivity, but misses **silkscreen overlapping pads, out-of-board designators, undersized power traces, acid traps, missing USB-C CC pulldowns, split-plane EMI crossings, and LDO thermal overload**. `easyeda-pro-gemini` enforces a deterministic 7-stage pre-fab release gate before you ever upload Gerbers to JLCPCB.

---

## Feature Matrix (9 Native Skills · 2 Offline V3 Parsers · 7-Stage Pre-Fab Gate)

| Stage / Module | What It Checks & Automates | Entrypoint |
|---|---|---|
| **Offline V3 Parsers** | Directly parses EasyEDA Pro `.epcb2` (world pad accuracy `< 0.05 mil` vs live client, all tracks, vias, pours, beveled board outlines, silkscreen, embedded LCSC metadata) and `.esch2` schematic sheets | [`lib/easyeda_parser.py`](lib/easyeda_parser.py), [`lib/easyeda_sch_parser.py`](lib/easyeda_sch_parser.py) |
| **1. `easyeda-cross-diff`** | **Schematic ↔ PCB Cross-Verify & Revision Diff**: detects unplaced schematic parts, orphan PCB footprints, LCSC/device drift, and computes component/net/track/via/silkscreen deltas (`--diff`) | [`audit_cross_diff.py`](skills/easyeda-cross-diff/scripts/audit_cross_diff.py) |
| **2. `easyeda-circuit-review`** | **Circuit Formulas & Extended EMC Pre-Compliance**: USB-C 5.1kΩ CC pulldowns, USB ESD placement order, I2C pull-ups, LDO caps, MCU EN/RST, MLCC voltage derating (`≥ 2×`), RC delay/cutoff, voltage dividers, LED current, crystal load caps, Buck/LDO feedback `Vout`, MOSFET/BJT gate/base drive, relay flyback diodes, CAN/RS-485 120Ω termination, Op-Amp feedback, TP4056/MCP73831 charge current, DC input protection + board-edge copper pullback, split-plane crossings, GND stitch density, USB diff-pair skew & via symmetry | [`audit_circuit_emc.py`](skills/easyeda-circuit-review/scripts/audit_circuit_emc.py), [`advanced_detectors.py`](skills/easyeda-circuit-review/scripts/advanced_detectors.py) |
| **3. `easyeda-thermal-power`** | **Thermal & IPC-2221 Ampacity**: 1oz/2oz outer & inner copper current capacity (`@10°C / 20°C` rise), via barrel ampacity, and package-aware LDO dissipation & junction temperature (`Tj`) estimation | [`audit_thermal_power.py`](skills/easyeda-thermal-power/scripts/audit_thermal_power.py) |
| **4. `easyeda-silkscreen-guard`** | **Silkscreen Collision Guard + Auto-Placement Solver**: zero silkscreen-on-pad (`≥ 15 mil`), via clearance (`≥ 6 mil`), beveled board-edge inset (`≥ 15 mil`), text-to-text clearance (`≥ 10 mil`), JLCPCB 6 mil / 28 mil legibility floor, plus **`--suggest-fix`** collision-free coordinate solver | [`audit_silkscreen.py`](skills/easyeda-silkscreen-guard/scripts/audit_silkscreen.py) |
| **5. `easyeda-routing-dfm`** | **Routing & RF Keepout DFM**: JLCPCB 2/4-layer trace width floors, per-net power rail width rollups, acute acid-trap bends (`< 85°`), high-speed 90° corners, differential length skew, decoupling cap distance, and RF/antenna copper keepout enforcement | [`audit_routing_dfm.py`](skills/easyeda-routing-dfm/scripts/audit_routing_dfm.py) |
| **6. `easyeda-jlcpcb-bom`** | **JLCPCB BOM, SMT Fee & Live Stock**: unique designators, valid LCSC (`Cxxxxx`) IDs, Basic vs Extended part breakdown & feeder fee estimate (`$3 × Extended parts`), plus optional live JLCPCB/LCSC stock & pricing lookup | [`audit_bom_jlcpcb.py`](skills/easyeda-jlcpcb-bom/scripts/audit_bom_jlcpcb.py), [`check_lcsc_stock.py`](skills/easyeda-jlcpcb-bom/scripts/check_lcsc_stock.py) |
| **7. `easyeda-gerber-verify`** | **Gerber & Excellon Drill Verifier**: inspects exported Gerber directories or `.zip` packages for layer completeness, min aperture & drill floors, and layer-to-outline alignment | [`audit_gerbers.py`](skills/easyeda-gerber-verify/scripts/audit_gerbers.py) |
| **8. `easyeda-spice-datasheets`** | **SPICE Corners, What-If Simulator & Datasheet Cache**: generates parameterized `.cir` testbenches with ±1%/±10% tolerance corners (`ngspice` runner), runs in-memory What-If value/load simulations (`what_if.py`), and tracks embedded LCSC datasheet URLs & `DS-001/DS-002` cache coverage | [`generate_spice.py`](skills/easyeda-spice-datasheets/scripts/generate_spice.py), [`what_if.py`](skills/easyeda-spice-datasheets/scripts/what_if.py), [`datasheet_cache.py`](skills/easyeda-spice-datasheets/scripts/datasheet_cache.py) |
| **9. `easyeda-pro-workflow`** | **EasyEDA Pro v4.x MCP Playbook** + always-on plugin guardrails ([`rules/AGENTS.md`](rules/AGENTS.md)) | [`SKILL.md`](skills/easyeda-pro-workflow/SKILL.md) |

---

## Installation

### Google Antigravity (Recommended)

Clone and copy this repository into your global Antigravity plugins directory. The plugin ships turned off by default (`"disabled": true` in `plugin.json`) so non-hardware workspaces stay completely clean — simply toggle **EasyEDA Pro Full-Stack PCB Guardian** on in Antigravity Customizations whenever you are designing or reviewing a PCB.

```powershell
# Windows PowerShell
git clone https://github.com/GeorgeZeng997/easyeda-pro-gemini.git
Copy-Item -Recurse -Force .\easyeda-pro-gemini "$env:USERPROFILE\.gemini\config\plugins\easyeda-pro-gemini"
```

```bash
# macOS / Linux
git clone https://github.com/GeorgeZeng997/easyeda-pro-gemini.git
cp -r ./easyeda-pro-gemini ~/.gemini/config/plugins/easyeda-pro-gemini
```

### Gemini CLI

Run Gemini CLI inside the cloned repository (auto-loads [`GEMINI.md`](GEMINI.md)) or add `skills/` to your Gemini CLI skill paths.

---

## Quick Start

All scripts require only **Python 3.10+** (no `pip install`). Use `py -3.10` on Windows or `python3` on Linux/macOS.

### 1. Run the 7-Stage Pre-Fab Scorecard on an EasyEDA Pro Project

```bash
python3 scripts/audit_project.py /path/to/YourEasyEDAProject \
  --layers 2 --oz 1.0 --load-ma 200 \
  --keepout 1980,0,2205,1102
```

Add optional flags for full manufacturing sign-off:

```bash
# Include live JLCPCB/LCSC stock lookup, Gerber ZIP check, and silkscreen auto-fix coordinates
python3 scripts/audit_project.py /path/to/YourEasyEDAProject \
  --check-lcsc --gerber /path/to/Gerber.zip --suggest-fix
```

### 2. Run In-Memory What-If Sensitivity Simulations

Test changing resistor/capacitor values or peak load current without editing `.epcb2`:

```bash
python3 skills/easyeda-spice-datasheets/scripts/what_if.py /path/to/YourEasyEDAProject \
  --set R4=4.7k --set C8=100nF --base-load-ma 200 --load-ma 400
```

Example output:

```text
=== EASYEDA PRO WHAT-IF DELTA ===
  [OVERRIDE] C8: 1uF -> 100nF
  [OVERRIDE] R4: 10kΩ -> 4.7k
  [LOAD]     200.0 mA -> 400.0 mA
  [RC:MCU_EN] tau: 10.0 ms -> 0.47 ms | fc: 15.92 Hz -> 338.63 Hz
  [LDO:U3] P_diss: 0.34W -> 0.68W | Tj: 93.0°C -> 161.0°C
  [+NEW ISSUE] ['LDO_THERMAL_OVERLOAD', 'U3', 'ERROR']
```

### 3. Run the Unit Test Suite

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## Repository Layout

```text
easyeda-pro-gemini/
├── plugin.json                      # Google Antigravity plugin manifest
├── GEMINI.md                        # Gemini CLI root context
├── rules/AGENTS.md                  # Always-on silkscreen, routing & pre-fab guardrails
├── lib/
│   ├── easyeda_parser.py            # Native offline .epcb2 / .eprj3 parser
│   └── easyeda_sch_parser.py        # Native offline .esch2 schematic parser
├── scripts/
│   └── audit_project.py             # Unified 7-stage pre-fab release gate CLI
├── skills/                          # 9 modular EasyEDA Pro skills + zero-dep scripts
└── tests/
    └── test_auditors.py             # Unit tests covering all auditors & solvers
```

## License

MIT License — Copyright (c) 2026 GeorgeZeng997. See [LICENSE](LICENSE).
