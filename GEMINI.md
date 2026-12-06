# easyeda-pro-gemini (v1.0.0)

Native **Google Antigravity** & **Gemini CLI** full-stack hardware engineering suite for **EasyEDA Pro V3** and **JLCPCB**. Zero third-party Python dependencies (Python 3.10+ stdlib-only).

## Native Offline Parsers (`lib/`)

- `lib/easyeda_parser.py` — Native `.epcb2` / `.eprj3` parser (0.05 mil accuracy vs live editor API): components, embedded LCSC metadata (`Basic`/`Extended`, datasheet URLs, values), rotated pads, live netlist, all tracks, vias, copper pours, beveled board outlines, and silkscreen.
- `lib/easyeda_sch_parser.py` — Native `.esch2` schematic sheet parser for Schematic ↔ PCB cross-verification.

## Included Skills (9)

| Skill | Capabilities | Primary Script(s) |
|-------|-------------|-------------------|
| `easyeda-circuit-review` | USB-C 5.1k CC, ESD path order, I2C pull-ups, LDO caps, MCU EN/RST, MLCC voltage derating, RC cutoff/tau, voltage dividers, LED current, crystal load caps, Buck/LDO feedback Vout, MOSFET/BJT drive, relay flyback, CAN/RS-485 120Ω, Op-Amp, Li-Ion charger I_chg, DC input protection + Extended EMC (edge pullback, split-plane crossing, GND stitch density, diff-pair symmetry) | `audit_circuit_emc.py`, `advanced_detectors.py` |
| `easyeda-thermal-power` | IPC-2221 outer/inner copper ampacity (1oz/2oz), via barrel current capacity, LDO power dissipation & junction temperature (`Tj`) | `audit_thermal_power.py` |
| `easyeda-silkscreen-guard` | Zero silkscreen-on-pad/via/edge/text collisions, JLCPCB 6 mil/28 mil legibility floor, live netlist pinout check, `--suggest-fix` solver | `audit_silkscreen.py` |
| `easyeda-routing-dfm` | 2/4-layer min trace widths, power rail widths, acute acid-trap bends, high-speed 90° corners, diff-pair skew, decoupling distance, RF keepouts | `audit_routing_dfm.py` |
| `easyeda-gerber-verify` | RS-274X Gerber & Excellon drill ZIP/directory verifier (layer completeness, alignment vs outline, min aperture & drill floor) | `audit_gerbers.py` |
| `easyeda-cross-diff` | Schematic `.esch2` ↔ PCB `.epcb2` cross-verification + PCB revision diff (`--diff`) | `audit_cross_diff.py` |
| `easyeda-jlcpcb-bom` | LCSC (`Cxxxxx`) audit, Basic vs Extended SMT feeder fee estimator, optional live LCSC stock/price lookup (`check_lcsc_stock.py`) | `audit_bom_jlcpcb.py`, `check_lcsc_stock.py` |
| `easyeda-spice-datasheets` | Auto-SPICE `.cir` testbench generator with ±1%/±10% tolerance corners (`ngspice` runner), `what_if.py` virtual parameter/load simulator, and structured `datasheets/` cache | `generate_spice.py`, `what_if.py`, `datasheet_cache.py` |
| `easyeda-pro-workflow` | EasyEDA Pro v4.x MCP/CLI automation best practices & pitfalls | MCP reference |

## One-Command 7-Stage Pre-Fab Release Gate

```powershell
py -3.10 scripts/audit_project.py "C:\path\to\YourProject" --layers 2 --oz 1.0 --load-ma 350 --keepout 1980,0,2205,1102
```
