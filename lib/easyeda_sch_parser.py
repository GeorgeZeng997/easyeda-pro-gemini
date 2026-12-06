#!/usr/bin/env python3
"""Native EasyEDA Pro V3 (.eprj3 / .esch2) offline schematic parser.

Zero-dependency Python 3.10+ parser that reads all `.esch2` schematic pages
inside an EasyEDA Pro V3 project folder (or a single `.esch2` file) and
extracts placed BOM/PCB components, embedded device metadata, wire counts,
and power/net flag names for Schematic-to-PCB cross-verification.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def resolve_esch2_paths(target: Path) -> list[Path]:
    """Find all `.esch2` schematic sheet files under a project folder or single file."""
    if target.is_file() and target.suffix.lower() == ".esch2":
        return [target]
    if target.is_dir():
        found = sorted(target.glob("sch/**/*.esch2")) + sorted(target.glob("*.esch2"))
        # Deduplicate preserving order
        seen: set[Path] = set()
        out: list[Path] = []
        for p in found:
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                out.append(p)
        return out
    return []


def parse_esch2_file(path: Path) -> dict[str, Any]:
    """Parse one EasyEDA Pro `.esch2` file."""
    lines = path.read_text(encoding="utf-8").splitlines()
    devices: dict[str, dict[str, Any]] = {}
    sch_comps: dict[str, dict[str, Any]] = {}
    comp_attrs: dict[str, dict[str, str]] = {}
    wire_count = 0
    page_title = path.stem

    cur_doc_type: str | None = None
    cur_doc_uuid: str | None = None

    for line in lines:
        if "||" not in line:
            continue
        h_str, rest = line.split("||", 1)
        try:
            h = json.loads(h_str)
            p = json.loads(rest.rstrip("|"))
        except Exception:
            continue

        rtype = h.get("type")
        if rtype == "DOCHEAD":
            cur_doc_type = p.get("docType")
            cur_doc_uuid = p.get("uuid")
            continue

        if cur_doc_type == "DEVICE" and rtype == "META" and cur_doc_uuid:
            devices[cur_doc_uuid] = {
                "uuid": cur_doc_uuid,
                "title": p.get("title") or "",
                "tags": p.get("tags") or [],
                "attributes": p.get("attributes") or {},
            }
            continue

        if cur_doc_type != "SCH_PAGE":
            continue

        if rtype == "META":
            page_title = str(p.get("title") or page_title)
        elif rtype == "COMPONENT":
            cid = str(h.get("id") or "")
            sch_comps[cid] = {"id": cid, **p}
        elif rtype == "ATTR":
            pid = str(p.get("parentId") or "")
            key = str(p.get("key") or "")
            val = str(p.get("value") or "")
            if pid and key:
                comp_attrs.setdefault(pid, {})[key] = val
        elif rtype == "WIRE":
            wire_count += 1

    components: list[dict[str, Any]] = []
    net_flags: set[str] = set()

    for cid, c in sch_comps.items():
        attrs = comp_attrs.get(cid, {})
        des = attrs.get("Designator", "").strip()
        dev_uuid = attrs.get("Device", "").strip()
        dev = devices.get(dev_uuid, {})
        dattrs = dev.get("attributes") or {}

        # Net flags / power ports / drawing frames do not have PCB designators
        conv_pcb = str(attrs.get("Convert to PCB", dattrs.get("Convert to PCB", "yes"))).strip().lower()
        if not des or conv_pcb in ("no", "false", "0"):
            name = attrs.get("Name", "").strip()
            if name and not name.startswith("={") and "Drawing" not in str(dev.get("title") or ""):
                net_flags.add(name)
            continue

        lcsc = str(attrs.get("Supplier Part") or dattrs.get("Supplier Part") or "").strip()
        jlc_class = str(dattrs.get("JLCPCB Part Class") or "").strip()
        add_bom = str(attrs.get("Add into BOM", dattrs.get("Add into BOM", "yes"))).strip().lower() not in (
            "no",
            "false",
            "0",
        )
        value_hint = (
            str(dattrs.get("Resistance") or "")
            or str(dattrs.get("Capacitance") or "")
            or str(dattrs.get("Inductance") or "")
            or str(attrs.get("Value") or "")
            or str(dev.get("title") or "")
        )
        components.append(
            {
                "id": cid,
                "page": page_title,
                "des": des,
                "title": str(dev.get("title") or ""),
                "tags": dev.get("tags") or [],
                "value": value_hint,
                "supplierId": lcsc,
                "jlcpcbClass": jlc_class,
                "mpn": str(dattrs.get("Manufacturer Part") or dev.get("title") or ""),
                "datasheet": str(dattrs.get("Datasheet") or ""),
                "addIntoBom": add_bom,
                "x": float(c.get("x") or 0.0),
                "y": float(c.get("y") or 0.0),
            }
        )

    return {
        "sourceFile": str(path),
        "pageTitle": page_title,
        "wireCount": wire_count,
        "netFlags": sorted(net_flags),
        "components": components,
    }


def parse_schematic_project(target: Path) -> dict[str, Any]:
    """Parse all schematic sheets in a project folder into one merged schematic model."""
    paths = resolve_esch2_paths(target)
    all_comps: list[dict[str, Any]] = []
    all_flags: set[str] = set()
    pages: list[str] = []
    total_wires = 0
    for p in paths:
        parsed = parse_esch2_file(p)
        pages.append(parsed["pageTitle"])
        all_comps.extend(parsed["components"])
        all_flags.update(parsed["netFlags"])
        total_wires += parsed["wireCount"]
    return {
        "files": [str(p) for p in paths],
        "pages": pages,
        "wireCount": total_wires,
        "netFlags": sorted(all_flags),
        "components": all_comps,
    }
