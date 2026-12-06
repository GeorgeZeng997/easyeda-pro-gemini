#!/usr/bin/env python3
"""EasyEDA Pro BOM & JLCPCB Pre-Fab Readiness Auditor.

Zero-dependency Python 3.10+ checker validating EasyEDA Pro component exports:
  - Unique, non-empty reference designators
  - LCSC Part Number (Cxxxxx) presence & format for SMT BOM items
  - Component side distribution (warns if mixed Top+Bottom triggers JLCPCB Standard SMT)
  - Basic vs Extended part summary & unique LCSC BOM rollup
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data

LCSC_RE = re.compile(r"^C\d{4,}$", re.IGNORECASE)


@dataclass
class Finding:
    rule: str
    severity: str  # "ERROR" | "WARN"
    item: str
    message: str


def audit_bom(data: dict[str, Any]) -> dict[str, Any]:
    payload = data["data"] if isinstance(data.get("data"), dict) else data
    comps_raw = payload.get("components")
    if comps_raw is None and isinstance(payload.get("compMap"), dict):
        comps_raw = list(payload["compMap"].values())
    comps_raw = comps_raw or []

    findings: list[Finding] = []
    des_counter: Counter[str] = Counter()
    lcsc_set: set[str] = set()
    basic_lcsc: set[str] = set()
    extended_lcsc: set[str] = set()
    datasheet_count = 0
    sides: set[int] = set()
    bom_items = 0

    for idx, c in enumerate(comps_raw):
        des = str(c.get("des") or c.get("designator") or "").strip()
        add_bom = c.get("addIntoBom", True)
        layer = int(c.get("layer", 1))
        lcsc = str(c.get("supplierId") or c.get("lcsc") or "").strip()
        jlc_class = str(c.get("jlcpcbClass") or "").strip().lower()
        if c.get("datasheet"):
            datasheet_count += 1

        if not des:
            findings.append(
                Finding(
                    rule="DESIGNATOR_EMPTY",
                    severity="ERROR",
                    item=f"COMP[{idx}]",
                    message="Component has an empty reference designator",
                )
            )
        else:
            des_counter[des] += 1

        if not add_bom:
            continue

        bom_items += 1
        sides.add(layer)

        if not lcsc:
            findings.append(
                Finding(
                    rule="LCSC_MISSING",
                    severity="WARN",
                    item=des or f"COMP[{idx}]",
                    message="Missing LCSC part number (supplierId); required for JLCPCB SMT auto-matching",
                )
            )
        elif not LCSC_RE.match(lcsc):
            findings.append(
                Finding(
                    rule="LCSC_INVALID",
                    severity="ERROR",
                    item=des or f"COMP[{idx}]",
                    message=f"Invalid LCSC part number '{lcsc}' (expected format Cxxxxx)",
                )
            )
        else:
            code = lcsc.upper()
            lcsc_set.add(code)
            if "basic" in jlc_class:
                basic_lcsc.add(code)
            elif "extended" in jlc_class:
                extended_lcsc.add(code)

    for des, count in sorted(des_counter.items()):
        if count > 1:
            findings.append(
                Finding(
                    rule="DESIGNATOR_DUPLICATE",
                    severity="ERROR",
                    item=des,
                    message=f"Duplicate designator '{des}' appears {count} times",
                )
            )

    if 1 in sides and 2 in sides:
        findings.append(
            Finding(
                rule="JLCPCB_DUAL_SIDE_SMT",
                severity="WARN",
                item="BOARD",
                message="Components placed on both Top and Bottom layers — requires JLCPCB Standard (dual-side) SMT",
            )
        )

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    return {
        "summary": {
            "total_components": len(comps_raw),
            "bom_components": bom_items,
            "unique_lcsc_parts": len(lcsc_set),
            "basic_parts": len(basic_lcsc),
            "extended_parts": len(extended_lcsc),
            "est_extended_fee_usd": len(extended_lcsc) * 3,
            "datasheet_links": datasheet_count,
            "sides_populated": sorted(sides),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "findings": [asdict(f) for f in findings],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro BOM & JLCPCB Pre-Fab Auditor")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory, .epcb2 file, or JSON dump")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    raw = load_pcb_data(args.input)
    result = audit_bom(raw)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(
            f"[{s['verdict']}] BOM Audit: {s['bom_components']}/{s['total_components']} BOM parts, "
            f"{s['unique_lcsc_parts']} unique LCSC IDs -> ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for f in result["findings"]:
            print(f"  [{f['severity']}] {f['rule']} | {f['item']} | {f['message']}")

    return 0 if result["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
