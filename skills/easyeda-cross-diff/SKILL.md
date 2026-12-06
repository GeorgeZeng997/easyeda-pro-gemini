---
name: easyeda-cross-diff
description: >-
  Schematic (.esch2) to PCB (.epcb2) cross-verification and PCB revision diff
  engine for EasyEDA Pro (.eprj3) projects. Detects unplaced schematic parts,
  orphan PCB parts, LCSC/device drift between schematic and layout, and
  summarizes component/net/track/via/silkscreen deltas between board revisions.
---

# EasyEDA Pro Cross-Verification & Revision Diff

## Usage

```powershell
# 1. Cross-verify Schematic (.esch2) <-> PCB (.epcb2) sync
py -3.10 <skill-path>/scripts/audit_cross_diff.py "C:\path\to\YourProject"

# 2. Compare two PCB revisions
py -3.10 <skill-path>/scripts/audit_cross_diff.py old\PCB1.epcb2 --diff new\PCB1.epcb2 --json
```
