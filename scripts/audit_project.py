#!/usr/bin/env python3
"""Unified 7-Stage EasyEDA Pro Pre-Fab Release Gate CLI.

Runs all deterministic offline/live engineering auditors against any EasyEDA Pro
`.eprj3` project folder, `.epcb2` file, or MCP JSON dump:
  1. Schematic (.esch2) <-> PCB (.epcb2) Cross-Verification
  2. Deep Circuit Formulas & Extended EMC Pre-Compliance
  3. Thermal Dissipation & IPC-2221 Copper/Via Ampacity
  4. Silkscreen Collision Guard & Auto-Placement Solver
  5. Routing Width, Acid-Trap & RF Antenna Keepout DFM
  6. JLCPCB BOM, Basic/Extended SMT Cost (+ optional live LCSC stock)
  7. Optional Gerber/Excellon Package Verification & Datasheet Coverage
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data
from lib.easyeda_sch_parser import resolve_esch2_paths


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cross_mod = _load("audit_cross_diff", "skills/easyeda-cross-diff/scripts/audit_cross_diff.py")
circuit_mod = _load("audit_circuit_emc", "skills/easyeda-circuit-review/scripts/audit_circuit_emc.py")
thermal_mod = _load("audit_thermal_power", "skills/easyeda-thermal-power/scripts/audit_thermal_power.py")
silk_mod = _load("audit_silkscreen", "skills/easyeda-silkscreen-guard/scripts/audit_silkscreen.py")
route_mod = _load("audit_routing_dfm", "skills/easyeda-routing-dfm/scripts/audit_routing_dfm.py")
bom_mod = _load("audit_bom_jlcpcb", "skills/easyeda-jlcpcb-bom/scripts/audit_bom_jlcpcb.py")
lcsc_mod = _load("check_lcsc_stock", "skills/easyeda-jlcpcb-bom/scripts/check_lcsc_stock.py")
gerber_mod = _load("audit_gerbers", "skills/easyeda-gerber-verify/scripts/audit_gerbers.py")
ds_mod = _load("datasheet_cache", "skills/easyeda-spice-datasheets/scripts/datasheet_cache.py")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro 7-Stage Pre-Fab Release Gate")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 project folder, .epcb2 file, or MCP JSON dump")
    ap.add_argument("--layers", type=int, default=2, choices=[2, 4, 6], help="PCB copper layers (default 2)")
    ap.add_argument("--oz", type=float, default=1.0, help="Copper weight in oz (default 1.0)")
    ap.add_argument("--load-ma", type=float, default=350.0, help="Estimated load current in mA (default 350)")
    ap.add_argument("--keepout", action="append", type=route_mod._parse_keepout, default=[], help="RF keepout X1,Y1,X2,Y2 in mil")
    ap.add_argument("--gerber", type=Path, default=None, help="Optional Gerber directory or .zip to verify")
    ap.add_argument("--datasheets", type=Path, default=None, help="Optional datasheets/ cache dir to audit")
    ap.add_argument("--check-lcsc", action="store_true", help="Query live JLCPCB/LCSC stock & pricing online")
    ap.add_argument("--suggest-fix", action="store_true", help="Compute auto-fix coordinates for colliding silkscreens")
    ap.add_argument("--json", action="store_true", help="Emit unified JSON scorecard")
    args = ap.parse_args(argv)

    data = load_pcb_data(args.input)
    board = data.get("board") or {}
    bw, bh = board.get("width"), board.get("height")

    stages: list[tuple[str, dict[str, Any]]] = []

    if args.input.is_dir() and resolve_esch2_paths(args.input):
        stages.append(("1. Sch<->PCB Cross-Verify", cross_mod.cross_verify_project(args.input)))

    r_circuit = circuit_mod.audit_circuit_emc(data)
    r_thermal = thermal_mod.audit_thermal_power(data, copper_oz=args.oz, load_ma=args.load_ma)
    r_silk = silk_mod.audit_silkscreen(data, board_w=bw, board_h=bh, suggest_fix=args.suggest_fix)
    r_route = route_mod.audit_routing_dfm(data, layers=args.layers, keepouts=args.keepout)
    r_bom = bom_mod.audit_bom(data)

    stages.extend(
        [
            ("2. Circuit Formulas & EMC", r_circuit),
            ("3. Thermal & IPC-2221", r_thermal),
            ("4. Silkscreen Guard", r_silk),
            ("5. Routing & RF Keepout", r_route),
            ("6. JLCPCB BOM & Cost", r_bom),
        ]
    )

    if args.gerber:
        stages.append(("7. Gerber & Drill Verify", gerber_mod.audit_gerbers(args.gerber, layers=args.layers)))

    lcsc_res = lcsc_mod.check_project_stock(args.input) if args.check_lcsc else None
    ds_res = ds_mod.audit_datasheet_coverage(args.input, args.datasheets) if args.datasheets else None

    total_errors = sum(res["summary"]["errors"] for _, res in stages) + (lcsc_res["summary"]["errors"] if lcsc_res else 0)
    total_warnings = (
        sum(res["summary"]["warnings"] for _, res in stages)
        + (lcsc_res["summary"]["warnings"] if lcsc_res else 0)
        + (len(ds_res["findings"]) if ds_res else 0)
    )
    overall = "PASS" if total_errors == 0 else "FAIL"

    report: dict[str, Any] = {
        "source": str(data.get("sourceFile") or args.input),
        "verdict": overall,
        "total_errors": total_errors,
        "total_warnings": total_warnings,
        "stages": {name: res for name, res in stages},
    }
    if lcsc_res:
        report["lcsc_live_stock"] = lcsc_res
    if ds_res:
        report["datasheets"] = ds_res

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print("=" * 76)
        print(f"EASYEDA PRO FULL PRE-FAB SCORECARD: [{overall}]  ERRORS={total_errors}  WARNINGS={total_warnings}")
        print(f"Source: {report['source']}")
        print("=" * 76)
        for title, res in stages:
            s = res["summary"]
            print(f"\n[{s['verdict']}] {title} (ERRORS={s['errors']}, WARNINGS={s['warnings']})")
            for ok_msg in res.get("passed", []):
                print(f"  [OK]   {ok_msg}")
            for r in res.get("power_rails", []):
                print(f"  [RAIL] {r['net']}: min={r['min_width_mil']} mil -> {r['ampacity_10c_a']}A(@10°C) / {r['ampacity_20c_a']}A(@20°C)")
            for ldo in res.get("ldos", []):
                print(f"  [LDO]  {ldo['des']}({ldo['package']}): {ldo['vin_v']}V->{ldo['vout_v']}V @ {ldo['load_ma']}mA = {ldo['p_diss_w']}W -> Tj≈{ldo['tj_est_c']}°C")
            for f in res.get("findings", []):
                print(f"  [{f['severity']:5s}] {f['rule']} | {f['item']} | {f['message']}")
        bs = r_bom["summary"]
        print(
            f"\nJLCPCB SMT Summary: {bs['unique_lcsc_parts']} unique LCSC parts "
            f"(Basic: {bs.get('basic_parts', 0)}, Extended: {bs.get('extended_parts', 0)}, "
            f"Est. Extended Feeder Fee: ${bs.get('est_extended_fee_usd', 0)}, "
            f"Datasheet URLs: {bs.get('datasheet_links', 0)}/{bs['total_components']})"
        )
        if lcsc_res:
            ls = lcsc_res["summary"]
            print(f"LCSC Live Stock: {ls['unique_lcsc_checked']} parts checked (ERRORS={ls['errors']}, WARNINGS={ls['warnings']})")
        if ds_res:
            dss = ds_res["summary"]
            print(f"Datasheet Cache: {dss['cached_specs']}/{dss['unique_parts']} ({dss['coverage_pct']}%)")

    return 0 if total_errors == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
