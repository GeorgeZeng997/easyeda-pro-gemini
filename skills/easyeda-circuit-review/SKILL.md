---
name: easyeda-circuit-review
description: >-
  Native EasyEDA Pro (.eprj3 / .epcb2) circuit topology and EMC pre-compliance
  reviewer. Parses EasyEDA Pro V3 project files directly offline (no client
  required) to verify USB-C 5.1k CC pulldowns, USB ESD diode placement order,
  I2C pull-ups, LDO/Buck input & output capacitors, MCU EN/RST pull-ups,
  single-pin dangling nets, board-edge copper pullback, GND via stitching, and
  differential pair length & via symmetry. Use whenever reviewing an EasyEDA Pro
  hardware design for real electrical or EMC bugs before fabrication.
---

# EasyEDA Pro Circuit Topology & EMC Pre-Compliance Reviewer

Operates directly on any local EasyEDA Pro `.eprj3` project folder or `.epcb2` file — no open GUI or third-party dependencies required.

## What It Verifies

### Electrical & Circuit Topology
- **USB-C Compliance (`USBC_CC_CHECK`)**: Verifies every USB-C connector's `CC` net has a `5.1kΩ` (±5%) pulldown to `GND` and checks `USB_DP`/`USB_DN` ESD protection presence.
- **I2C Pull-ups (`I2C_PULLUP_CHECK`)**: Detects `SCL`/`SDA` nets and verifies pull-up resistors (`1kΩ–10kΩ`) tied to a valid power rail.
- **Regulator Bypass (`REGULATOR_CAP_MISSING`)**: Identifies LDO/DC-DC regulators from embedded LCSC metadata and checks input/output decoupling capacitors to `GND`.
- **MCU Strapping (`MCU_RESET_PULLUP`)**: Verifies MCU `EN`/`RST` nets are properly pulled up.
- **Dangling Nets (`SINGLE_PIN_NET`)**: Flags unintentional 1-pin nets.

### EMC Pre-Compliance (Real Copper Geometry)
- **ESD Placement Order (`EMC_ESD_ORDER`)**: Verifies USB TVS/ESD diodes sit closer to the USB connector than to the MCU.
- **Board-Edge Copper Pullback (`EMC_EDGE_PULLBACK`)**: Measures every routed copper track against the exact Layer-11 board outline polygon.
- **GND Reference & Stitching (`EMC_NO_GND_POUR`, `EMC_RETURN_VIA`)**: Verifies active GND pours and nearby GND return vias for high-speed layer transitions.
- **USB Differential Pair (`EMC_DIFF_SKEW`, `EMC_DIFF_VIA_MISMATCH`)**: Computes exact routed length skew and via-count symmetry across all real tracks.

## Usage

```powershell
# Run directly on an EasyEDA Pro project folder or .epcb2 file
py -3.10 <skill-path>/scripts/audit_circuit_emc.py "C:\path\to\YourProject"

# Or run the full 4-in-1 pre-fab scorecard across all auditors
py -3.10 <plugin-root>/scripts/audit_project.py "C:\path\to\YourProject"
```
