#!/usr/bin/env python3
"""EasyEDA Pro Schematic <-> PCB Cross-Verification & PCB Revision Diff Engine.

Zero-dependency Python 3.10+ tool supporting:
  1. Schematic (.esch2) <-> PCB (.epcb2) cross-verification inside an `.eprj3` project:
     - Detects schematic components missing from PCB (unplaced)
     - Detects orphan PCB components missing from schematic
     - Detects LCSC Supplier Part / value drift between schematic and PCB
  2. PCB Revision Diff (`--diff old.epcb2 new.epcb2`):
     - Summarizes added/removed/moved components, changed LCSC parts,
       netlist changes, and track/via/silkscreen deltas between revisions.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import parse_epcb2
from lib.easyeda_sch_parser import parse_schematic_project


@dataclass
class Finding:
    rule: str
    severity: str  # "ERROR" | "WARN"
    item: str
    message: str


def cross_verify_project(project_dir: Path) -> dict[str, Any]:
    sch = parse_schematic_project(project_dir)
    pcb = parse_epcb2(project_dir)

    sch_map = {c["des"]: c for c in sch["components"] if c.get("des")}
    pcb_map = {c["des"]: c for c in pcb["components"] if c.get("des")}

    findings: list[Finding] = []
    all_des = sorted(set(sch_map) | set(pcb_map))

    for des in all_des:
        sc = sch_map.get(des)
        pc = pcb_map.get(des)
        if sc and not pc:
            findings.append(
                Finding("CROSS_MISSING_IN_PCB", "ERROR", des, f"Schematic component {des} ({sc['title']}) is not placed on PCB")
            )
        elif pc and not sc:
            findings.append(
                Finding("CROSS_ORPHAN_IN_PCB", "ERROR", des, f"PCB component {des} ({pc['title']}) does not exist in schematic")
            )
        elif sc and pc:
            s_lcsc = (sc.get("supplierId") or "").upper()
            p_lcsc = (pc.get("supplierId") or "").upper()
            if s_lcsc and p_lcsc and s_lcsc != p_lcsc:
                findings.append(
                    Finding(
                        "CROSS_LCSC_DRIFT",
                        "ERROR",
                        des,
                        f"LCSC part mismatch: schematic={s_lcsc} vs PCB={p_lcsc} (re-run Import Changes)",
                    )
                )
            elif sc.get("title") and pc.get("title") and sc["title"] != pc["title"]:
                findings.append(
                    Finding(
                        "CROSS_DEVICE_DRIFT",
                        "WARN",
                        des,
                        f"Device name drift: schematic='{sc['title']}' vs PCB='{pc['title']}'",
                    )
                )

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    return {
        "summary": {
            "schematic_pages": sch["pages"],
            "schematic_components": len(sch_map),
            "pcb_components": len(pcb_map),
            "matched_components": len(set(sch_map) & set(pcb_map)),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "findings": [asdict(f) for f in findings],
    }


def diff_pcbs(old_path: Path, new_path: Path) -> dict[str, Any]:
    old = parse_epcb2(old_path)
    new = parse_epcb2(new_path)

    old_c = {c["des"]: c for c in old["components"]}
    new_c = {c["des"]: c for c in new["components"]}

    added = sorted(set(new_c) - set(old_c))
    removed = sorted(set(old_c) - set(new_c))
    moved: list[dict[str, Any]] = []
    part_changed: list[dict[str, Any]] = []

    for des in sorted(set(old_c) & set(new_c)):
        a, b = old_c[des], new_c[des]
        dist = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
        if dist > 1.0 or abs(b["rot"] - a["rot"]) > 0.5 or b["layer"] != a["layer"]:
            moved.append(
                {
                    "des": des,
                    "from": [round(a["x"], 1), round(a["y"], 1), a["rot"], a["layer"]],
                    "to": [round(b["x"], 1), round(b["y"], 1), b["rot"], b["layer"]],
                    "delta_mil": round(dist, 1),
                }
            )
        if a.get("supplierId") != b.get("supplierId"):
            part_changed.append({"des": des, "from": a.get("supplierId"), "to": b.get("supplierId")})

    old_nets = {p["net"] for p in old["pads"] if p.get("net")}
    new_nets = {p["net"] for p in new["pads"] if p.get("net")}

    return {
        "old_source": old["sourceFile"],
        "new_source": new["sourceFile"],
        "components": {
            "added": added,
            "removed": removed,
            "moved": moved,
            "part_changed": part_changed,
        },
        "nets": {
            "added": sorted(new_nets - old_nets),
            "removed": sorted(old_nets - new_nets),
        },
        "counts_delta": {
            "tracks": len(new["tracks"]) - len(old["tracks"]),
            "vias": len(new["viaData"]) - len(old["viaData"]),
            "pours": len(new["pours"]) - len(old["pours"]),
            "silkscreen_strings": len(new["strData"]) - len(old["strData"]),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Schematic-PCB Cross-Verifier & Revision Diff")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 project directory (or old .epcb2 with --diff)")
    ap.add_argument("--diff", type=Path, default=None, help="Compare INPUT (old .epcb2) against NEW (.epcb2)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    if args.diff:
        res = diff_pcbs(args.input, args.diff)
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            c = res["components"]
            print(
                f"[DIFF] Added={len(c['added'])}, Removed={len(c['removed'])}, "
                f"Moved={len(c['moved'])}, PartChanged={len(c['part_changed'])}, "
                f"Delta={res['counts_delta']}"
            )
        return 0

    res = cross_verify_project(args.input)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        s = res["summary"]
        print(
            f"[{s['verdict']}] Sch<->PCB Cross-Verify: {s['matched_components']}/{s['schematic_components']} matched "
            f"(pages={','.join(s['schematic_pages'])}) -> ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for f in res["findings"]:
            print(f"  [{f['severity']:5s}] {f['rule']} | {f['item']} | {f['message']}")
    return 0 if res["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
