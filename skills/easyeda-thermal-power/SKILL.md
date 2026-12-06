---
name: easyeda-thermal-power
description: >-
  IPC-2221 copper trace ampacity, via barrel current capacity, and LDO linear
  regulator power dissipation / junction temperature (Tj) estimator for EasyEDA
  Pro (.eprj3 / .epcb2) boards. Use when verifying power rail sizing (1oz/2oz)
  or checking whether an LDO like RT9013 / AMS1117 will overheat under Wi-Fi/MCU
  peak load.
---

# EasyEDA Pro Thermal & IPC-2221 Power Auditor

Calculates real physical current limits and regulator junction temperature directly from EasyEDA Pro `.epcb2` copper widths, drill sizes, and rail voltages.

## Usage

```powershell
# Default: 1oz copper, 350mA average load, 25°C ambient
py -3.10 <skill-path>/scripts/audit_thermal_power.py "C:\path\to\YourProject" --oz 1.0 --load-ma 350

# Peak Wi-Fi TX stress test (500mA at 40°C enclosure ambient)
py -3.10 <skill-path>/scripts/audit_thermal_power.py "C:\path\to\YourProject" --oz 1.0 --load-ma 500 --ambient 40
```

## Checks
- **IPC-2221 Trace Ampacity**: Outer (`k=0.048`) and inner (`k=0.024`) layers at 10°C and 20°C rise.
- **Via Current Capacity**: Estimates single/parallel via barrel ampacity at 20 µm plating wall.
- **LDO Junction Temp (`Tj`)**: Computes `(Vin - Vout) × I_load × θ_JA + T_amb` using package-aware `θ_JA` (`SOT-23-5`, `SOT-223`, `QFN/DFN`, `TO-220`), warning above 105°C and failing above 125°C.
