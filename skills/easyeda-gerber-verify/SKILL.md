---
name: easyeda-gerber-verify
description: >-
  Zero-dependency RS-274X Gerber and Excellon drill verifier for EasyEDA Pro
  and JLCPCB fabrication packages (directory or .zip). Validates layer
  completeness (Top/Bot copper, mask, outline, drill), minimum aperture and
  drill sizes against JLCPCB 2/4-layer rules, and layer-to-layer bounding-box
  alignment against the board outline before ordering.
---

# EasyEDA Pro Gerber & Excellon Pre-Fab Verifier

Independently verifies exported manufacturing packages (folder or `.zip`) before uploading to JLCPCB.

## Usage

```powershell
# Verify a Gerber ZIP exported from EasyEDA Pro
py -3.10 <skill-path>/scripts/audit_gerbers.py "C:\path\to\Gerber_PCB1.zip" --layers 2

# Or verify an unpacked Gerber directory
py -3.10 <skill-path>/scripts/audit_gerbers.py "C:\path\to\gerbers" --layers 2 --json
```
