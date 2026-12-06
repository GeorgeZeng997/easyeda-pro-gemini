# EasyEDA Pro PCB & DFM Guardrails

These rules are always enforced while `easyeda-pro-gemini` is enabled. Apply them to every EasyEDA Pro schematic, PCB layout, silkscreen edit, routing pass, and JLCPCB fabrication export.

## 1. Silkscreen Hard Rules (Zero Pad Overlap)

Default EasyEDA Pro DRC does **not** catch silkscreen-to-pad overlap. Never finish a PCB without enforcing:

- **Zero Pad Overlap**: Every component designator (`Designator` attribute) and standalone silkscreen string (`PCB_PrimitiveString`) on Top Silkscreen (Layer 3) or Bottom Silkscreen (Layer 4) must keep **≥ 15 mil (0.38 mm)** clearance from every pad on the matching side (`Layer 3` vs Pads `1/12`; `Layer 4` vs Pads `2/12`).
- **Zero Board-Edge Clipping**: Keep all silkscreen **≥ 15 mil (0.38 mm)** inside the board outline (including corner chamfers and slots).
- **Zero Text-to-Text Collision**: Keep **≥ 10 mil (0.25 mm)** between adjacent silkscreen labels on the same layer.
- **Via Clearance**: Keep **≥ 6 mil (0.15 mm)** from via annular rings so ink does not bridge onto untented or exposed drills.
- **JLCPCB Crispness Floor**: Use **line width ≥ 6 mil (0.15 mm)**, **font height ≥ 28–30 mil (0.71–0.76 mm)**, and centered alignment (`alignMode = 5`) for predictable rotation.
- **Live Netlist Pinout Check**: Before printing any header pinout text (`GND TX RX`, `1:GND..8:K1`, etc.), always read back the live pad coordinates and net names from EasyEDA Pro — never guess pin order from memory.

## 2. Routing, Power & RF Rules

- **JLCPCB 2-Layer Trace Widths**:
  - Power nets (`VBUS`, `5V`, `3V3`, `VCC`, `VDD`, high-current `GND` trunks): **≥ 15–20 mil** (minimum **12 mil** in short IC fanouts; never `< 8 mil`).
  - General signals (GPIO, I2C, UART, SPI): **6–10 mil** (never `< 5 mil` on 2-layer boards).
- **Critical Nets First**: Route and lock USB `D+/D-` differential pairs (short, parallel, length-matched, minimal vias), crystal loops, and decoupling paths before running the autorouter.
- **Clean Trace Geometry**: Zero acute angles (`< 85°`, acid traps); prefer 45° bends and avoid unnecessary 90° sharp bends on high-speed signals.
- **Autorouter & Copper Pour Sequence**: Delete copper pours before running `autoroute` (`existingPrimitiveMode: 'REMOVE'`), wait for `state === 'completed'`, then recreate pours and rebuild copper regions (`rebuildAllCopperRegions()`).
- **RF / Antenna Keepout**: Keep Wi-Fi/BLE/GNSS antenna clearance areas strictly free of tracks, vias, and copper pours on **all** copper layers.

## 3. Mandatory Pre-Fab Release Gate

Before declaring an EasyEDA Pro PCB ready for JLCPCB fabrication, confirm and report all four checks:

1. `eda.pcb_Document.getRatlines()` returns **0** unrouted ratlines.
2. `eda.pcb_Drc.checkDetailed({ includeGroups: true })` returns **0** violations.
3. `audit_silkscreen.py` and `audit_routing_dfm.py` return **`[PASS]` (`ERRORS = 0`)** against a fresh live JSON dump of the active PCB.
4. `audit_bom_jlcpcb.py` confirms all active BOM components have valid LCSC part numbers (`Cxxxxx`) and unique designators.
