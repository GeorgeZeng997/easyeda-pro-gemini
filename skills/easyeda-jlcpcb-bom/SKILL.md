---
name: easyeda-jlcpcb-bom
description: >-
  EasyEDA Pro BOM, LCSC part number (Cxxxxx), and JLCPCB PCB/SMT pre-fab
  readiness auditor. Checks unique designators, valid LCSC supplier IDs,
  single-side vs dual-side SMT cost impact, and JLCPCB 2-layer / 4-layer
  fabrication and assembly checklists before ordering.
---

# EasyEDA Pro JLCPCB BOM & Pre-Fab Checker

Validates your live EasyEDA Pro component list before exporting Gerber, BOM, and Pick-and-Place (CPL) files for JLCPCB.

## Usage

```powershell
py -3.10 <skill-path>/scripts/audit_bom_jlcpcb.py pcb_dump.json
```

## JLCPCB Quick Reference (2-Layer Standard vs Economic SMT)

- **Trace / Space floor**: 5 mil / 5 mil (recommended ≥ 6 mil signal, ≥ 15–20 mil power).
- **Via floor**: 0.2 mm drill / 0.45 mm pad (recommended 0.3 mm / 0.6 mm ≈ 12 mil / 24 mil for reliable 2-layer cost-free fab).
- **Silkscreen floor**: ≥ 0.15 mm (6 mil) line width, ≥ 0.75–0.8 mm (30 mil) text height.
- **Economic SMT**: Top side only, SMD parts, 0402/0603 Basic parts avoid extended feeder fees (\$3 per unique extended part).
- **Pre-Fab Release Gate**:
  1. `0` ratlines & `0` DRC errors.
  2. `audit_silkscreen.py` → `[PASS]` (`ERRORS=0`).
  3. `audit_routing_dfm.py` → `[PASS]` (`ERRORS=0`).
  4. `audit_bom_jlcpcb.py` → `[PASS]` (`ERRORS=0`, valid `Cxxxxx` on all SMT items).
