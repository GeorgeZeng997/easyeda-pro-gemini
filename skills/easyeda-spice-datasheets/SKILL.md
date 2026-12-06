---
name: easyeda-spice-datasheets
description: >-
  Auto-SPICE subcircuit testbench generator (RC filters, voltage dividers,
  ngspice batch runner) and structured PDF datasheet cache manager for EasyEDA
  Pro (.eprj3 / .epcb2) projects. Extracts embedded LCSC datasheet URLs, scores
  datasheet verification coverage (DS-001/DS-002), and guides Gemini/Antigravity
  multimodal PDF extraction via read_file and invoke_subagent.
---

# EasyEDA Pro SPICE & Datasheet Extraction Skill

## 1. Auto-SPICE Testbench Generation (with ±1%/±10% Tolerance Corners)

Extracts RC filters, reset delay networks, and voltage dividers directly from `.epcb2` and generates standard `.cir` SPICE files with worst-case tolerance corners (auto-running `ngspice` when available):

```powershell
py -3.10 <skill-path>/scripts/generate_spice.py "C:\path\to\YourProject" --out-dir spice_out --run
```

## 2. What-If Component & Load Sensitivity Simulator

Simulate changing resistor/capacitor values or load current in memory without modifying `.epcb2`:

```powershell
py -3.10 <skill-path>/scripts/what_if.py "C:\path\to\YourProject" --set R4=4.7k --set C8=100nF --load-ma 400
```

## 3. Structured Datasheet Coverage & Gemini PDF Extraction

Extracts all embedded LCSC datasheet URLs from `.epcb2`, audits cache coverage (`DS-001`/`DS-002`), and scaffolds `datasheets/manifest.json`:

```powershell
py -3.10 <skill-path>/scripts/datasheet_cache.py "C:\path\to\YourProject" --cache-dir datasheets --init-manifest
```

### Gemini / Antigravity Multimodal Extraction Recipe
1. For each critical IC (`MCU`, `LDO`, `ESD`, `USB-C`), download or place its PDF in `datasheets/`.
2. Dispatch parallel `invoke_subagent` (`TypeName: "research"`, `Role: "Datasheet Extractor"`) workers to read target PDF pages with `read_file` and save `<LCSC>.json` containing `{ "mpn", "abs_max_v", "vref_v", "imax_ma", "theta_ja", "pins": [...] }`.
3. Never claim a pinout or voltage rating is "datasheet-verified" if `DS-001` is active — label it as consistency-checked until the JSON spec is cached.
