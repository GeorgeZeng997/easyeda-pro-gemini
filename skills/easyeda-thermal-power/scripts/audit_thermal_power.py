#!/usr/bin/env python3
"""EasyEDA Pro Thermal Dissipation & IPC-2221 Trace/Via Ampacity Auditor.

Zero-dependency Python 3.10+ engineering calculator:
  1. IPC-2221 outer/inner copper trace ampacity (I = k * dT^0.44 * A^0.725)
  2. Via barrel current capacity based on drill diameter & plating wall thickness
  3. Linear regulator (LDO) power dissipation & junction temperature estimation
     (P_diss = (Vin - Vout) * I_load; T_j = T_amb + P_diss * theta_JA)
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data

POWER_RE = re.compile(
    r"^(?:\+|-)?(?:VBUS|5V|3V3|3\.3V|1V8|1\.8V|12V|24V|VCC|VDD|VIN|VOUT|VBAT|VSYS)(?:_.*)?$",
    re.IGNORECASE,
)


@dataclass
class Finding:
    rule: str
    severity: str  # "ERROR" | "WARN"
    item: str
    message: str


def ipc2221_ampacity(width_mil: float, oz: float = 1.0, delta_t_c: float = 10.0, outer: bool = True) -> float:
    """IPC-2221 trace current capacity in Amps."""
    if width_mil <= 0:
        return 0.0
    thickness_mil = oz * 1.37
    area_sq_mil = width_mil * thickness_mil
    k = 0.048 if outer else 0.024
    return k * (delta_t_c ** 0.44) * (area_sq_mil ** 0.725)


def via_ampacity(drill_mil: float, plating_mil: float = 0.8, delta_t_c: float = 10.0) -> float:
    """Approximate cylindrical via copper barrel ampacity (IPC-2221 outer equivalent)."""
    if drill_mil <= 0:
        return 0.0
    area_sq_mil = math.pi * drill_mil * plating_mil
    return 0.048 * (delta_t_c ** 0.44) * (area_sq_mil ** 0.725)


def infer_voltage(net: str) -> float | None:
    u = net.upper()
    for token, v in (
        ("24V", 24.0), ("12V", 12.0), ("9V", 9.0), ("VBUS", 5.0), ("5V", 5.0),
        ("VBAT", 4.2), ("3V3", 3.3), ("3.3V", 3.3), ("1V8", 1.8), ("1.8V", 1.8),
    ):
        if token in u:
            return v
    return None


def estimate_theta_ja(comp: dict[str, Any]) -> tuple[float, str]:
    blob = f"{comp.get('title', '')} {comp.get('description', '')} {comp.get('mpn', '')}".lower()
    if any(k in blob for k in ("to-220", "to220", "d2pak", "to-263")):
        return 35.0, "TO-220/D2PAK"
    if any(k in blob for k in ("sot-223", "sot223", "d-pak", "to-252")):
        return 60.0, "SOT-223/TO-252"
    if any(k in blob for k in ("qfn", "dfn", "sop-8-ep", "esop")):
        return 48.0, "QFN/DFN/EP"
    if any(k in blob for k in ("sot-89", "sot89")):
        return 110.0, "SOT-89"
    if any(k in blob for k in ("sot-23", "sot23", "sc-70", "rt9013", "me6211", "ap2112")):
        return 200.0, "SOT-23-5"
    return 150.0, "Generic SMD"


def audit_thermal_power(
    data: dict[str, Any],
    *,
    copper_oz: float = 1.0,
    load_ma: float = 350.0,
    ambient_c: float = 25.0,
    delta_t_c: float = 10.0,
) -> dict[str, Any]:
    comps = data.get("components") or list((data.get("compMap") or {}).values())
    pads = data.get("pads") or []
    tracks = data.get("tracks") or []
    vias = data.get("viaData") or data.get("vias") or []

    findings: list[Finding] = []
    rail_reports: list[dict[str, Any]] = []
    ldo_reports: list[dict[str, Any]] = []

    target_a = load_ma / 1000.0

    # 1. Power rail IPC-2221 ampacity audit
    rail_widths: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    for tr in tracks:
        net = str(tr.get("net") or "")
        if net and POWER_RE.match(net):
            w = float(tr.get("width") or 0.0)
            outer = int(tr.get("layer", 1)) in (1, 2)
            rail_widths[net].append((w, outer))

    for net, entries in sorted(rail_widths.items()):
        min_w, is_outer = min(entries, key=lambda x: ipc2221_ampacity(x[0], copper_oz, delta_t_c, x[1]))
        amp_10 = ipc2221_ampacity(min_w, copper_oz, 10.0, is_outer)
        amp_20 = ipc2221_ampacity(min_w, copper_oz, 20.0, is_outer)
        rail_reports.append(
            {
                "net": net,
                "min_width_mil": round(min_w, 2),
                "ampacity_10c_a": round(amp_10, 2),
                "ampacity_20c_a": round(amp_20, 2),
            }
        )
        if amp_20 < target_a:
            findings.append(
                Finding(
                    "IPC2221_OVERLOAD",
                    "ERROR",
                    f"NET:{net}",
                    f"Min width {min_w:g} mil ({copper_oz:g}oz) carries {amp_20:.2f}A @20°C rise < target {target_a:.2f}A",
                )
            )
        elif amp_10 < target_a:
            findings.append(
                Finding(
                    "IPC2221_MARGIN",
                    "WARN",
                    f"NET:{net}",
                    f"Min width {min_w:g} mil ({copper_oz:g}oz) carries {amp_10:.2f}A @10°C rise (< {target_a:.2f}A; ok up to {amp_20:.2f}A @20°C)",
                )
            )

    # 2. Power via capacity audit
    vias_by_net: dict[str, list[float]] = defaultdict(list)
    for v in vias:
        vnet = str(v.get("net") or "")
        if vnet and POWER_RE.match(vnet):
            vias_by_net[vnet].append(float(v.get("hd") or 12.0))

    for net, drills in sorted(vias_by_net.items()):
        total_cap = sum(via_ampacity(hd, delta_t_c=delta_t_c) for hd in drills)
        if total_cap < target_a:
            findings.append(
                Finding(
                    "VIA_AMPACITY",
                    "WARN",
                    f"VIA:{net}",
                    f"{len(drills)} via(s) on '{net}' carry ~{total_cap:.2f}A @10°C rise < target {target_a:.2f}A (add parallel stitching vias)",
                )
            )

    # 3. Linear regulator (LDO) thermal dissipation & junction temperature
    pads_by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in pads:
        if p.get("comp"):
            pads_by_comp[str(p["comp"])].append(p)

    for c in comps:
        blob = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('tags') or [])}".lower()
        if not any(k in blob for k in ("ldo", "linear", "rt9013", "ams1117", "me6211", "ap2112")):
            continue
        if any(k in blob for k in ("buck", "boost", "switching", "dc-dc")):
            continue
        nets = {str(p.get("net") or "") for p in pads_by_comp.get(c["des"], []) if p.get("net")}
        voltages = sorted({v for n in nets if (v := infer_voltage(n)) is not None})
        if len(voltages) >= 2:
            v_out, v_in = voltages[0], voltages[-1]
            p_diss = (v_in - v_out) * target_a
            theta_ja, pkg = estimate_theta_ja(c)
            t_j = ambient_c + p_diss * theta_ja
            ldo_reports.append(
                {
                    "des": c["des"],
                    "title": c.get("title", ""),
                    "package": pkg,
                    "vin_v": v_in,
                    "vout_v": v_out,
                    "load_ma": load_ma,
                    "p_diss_w": round(p_diss, 3),
                    "theta_ja_c_w": theta_ja,
                    "tj_est_c": round(t_j, 1),
                }
            )
            if t_j > 125.0:
                findings.append(
                    Finding(
                        "LDO_THERMAL_OVERLOAD",
                        "ERROR",
                        c["des"],
                        f"LDO {c['des']} ({pkg}) dissipates {p_diss:.2f}W ({v_in:g}V->{v_out:g}V @ {load_ma:g}mA) -> Tj ≈ {t_j:.0f}°C (> 125°C limit!)",
                    )
                )
            elif t_j > 105.0:
                findings.append(
                    Finding(
                        "LDO_THERMAL_HOT",
                        "WARN",
                        c["des"],
                        f"LDO {c['des']} ({pkg}) dissipates {p_diss:.2f}W ({v_in:g}V->{v_out:g}V @ {load_ma:g}mA) -> Tj ≈ {t_j:.0f}°C (warm; add thermal copper/vias or consider buck)",
                    )
                )

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    return {
        "summary": {
            "copper_oz": copper_oz,
            "assumed_load_ma": load_ma,
            "ambient_c": ambient_c,
            "power_rails_checked": len(rail_reports),
            "ldos_checked": len(ldo_reports),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "power_rails": rail_reports,
        "ldos": ldo_reports,
        "findings": [asdict(f) for f in findings],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Thermal & IPC-2221 Ampacity Auditor")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory, .epcb2 file, or JSON dump")
    ap.add_argument("--oz", type=float, default=1.0, help="Copper weight in oz (default 1.0)")
    ap.add_argument("--load-ma", type=float, default=350.0, help="Estimated load current in mA (default 350)")
    ap.add_argument("--ambient", type=float, default=25.0, help="Ambient temperature in °C (default 25)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    data = load_pcb_data(args.input)
    result = audit_thermal_power(data, copper_oz=args.oz, load_ma=args.load_ma, ambient_c=args.ambient)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(
            f"[{s['verdict']}] Thermal & IPC-2221 ({s['copper_oz']:g}oz, {s['assumed_load_ma']:g}mA): "
            f"{s['power_rails_checked']} rails, {s['ldos_checked']} LDOs -> ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for r in result["power_rails"]:
            print(f"  [RAIL] {r['net']}: minWidth={r['min_width_mil']} mil -> {r['ampacity_10c_a']}A (@10°C) / {r['ampacity_20c_a']}A (@20°C)")
        for ldo in result["ldos"]:
            print(
                f"  [LDO]  {ldo['des']} ({ldo['package']}): {ldo['vin_v']}V->{ldo['vout_v']}V @ {ldo['load_ma']}mA = "
                f"{ldo['p_diss_w']}W -> Tj ≈ {ldo['tj_est_c']}°C"
            )
        for f in result["findings"]:
            print(f"  [{f['severity']:5s}] {f['rule']} | {f['item']} | {f['message']}")

    return 0 if result["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
