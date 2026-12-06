#!/usr/bin/env python3
"""Native EasyEDA Pro V3 (.eprj3 / .epcb2) offline parser.

Zero-dependency Python 3.10+ parser that reads EasyEDA Pro V3 `.epcb2` files
directly from disk (or discovers `pcb/*.epcb2` inside an `.eprj3` project folder)
and emits a unified, normalized PCB + netlist + component catalog structure
consumed by all `easyeda-pro-gemini` auditors.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

ORIGIN_TO_ALIGN: dict[str, int] = {
    "LEFT_TOP": 1,
    "LEFT_MIDDLE": 2,
    "LEFT_BOTTOM": 3,
    "CENTER_TOP": 4,
    "CENTER_MIDDLE": 5,
    "CENTER": 5,
    "CENTER_BOTTOM": 6,
    "RIGHT_TOP": 7,
    "RIGHT_MIDDLE": 8,
    "RIGHT_BOTTOM": 9,
}


def parse_si_value(text: str) -> float | None:
    """Parse common resistor/capacitor engineering strings (e.g. '5.1kΩ', '100nF', '4.7k', '22R')."""
    if not text:
        return None
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*([pnuµμmkMGR]?)(?:Ω|ohm|ohms|F|H)?\b",
        text.strip(),
        re.IGNORECASE,
    )
    if not m:
        return None
    val = float(m.group(1))
    prefix = m.group(2)
    mults = {
        "p": 1e-12,
        "n": 1e-9,
        "u": 1e-6,
        "µ": 1e-6,
        "μ": 1e-6,
        "m": 1e-3,
        "r": 1.0,
        "R": 1.0,
        "": 1.0,
        "k": 1e3,
        "K": 1e3,
        "M": 1e6,
        "G": 1e9,
    }
    return val * mults.get(prefix, 1.0)


def _extract_poly_points(path: list[Any]) -> list[tuple[float, float]]:
    """Extract (x, y) vertices from an EasyEDA Pro path list like [x0, y0, 'L', x1, y1, ...]."""
    pts: list[tuple[float, float]] = []
    i = 0
    n = len(path)
    while i < n:
        tok = path[i]
        if isinstance(tok, str):
            if tok.upper() == "ARC":
                # ARC <sweepAngle> <endX> <endY>
                if i + 3 < n and isinstance(path[i + 2], (int, float)) and isinstance(path[i + 3], (int, float)):
                    pts.append((float(path[i + 2]), float(path[i + 3])))
                i += 4
                continue
            i += 1
            continue
        if i + 1 < n and isinstance(tok, (int, float)) and isinstance(path[i + 1], (int, float)):
            pts.append((float(tok), float(path[i + 1])))
            i += 2
        else:
            i += 1
    return pts


def _transform_pad(
    comp_x: float,
    comp_y: float,
    comp_angle: float,
    comp_layer: int,
    pad: dict[str, Any],
) -> tuple[float, float, float, int]:
    """Transform a footprint-local pad into PCB world coordinates (mil, +Y up, CCW)."""
    lx = float(pad.get("centerX") or 0.0)
    ly = float(pad.get("centerY") or 0.0)
    pad_layer = int(pad.get("layerId") or 1)
    pad_angle = float(pad.get("padAngle") or 0.0)

    if comp_layer == 2:
        # Bottom-side mounted component mirrors X and flips Top/Bottom layers
        lx = -lx
        if pad_layer == 1:
            pad_layer = 2
        elif pad_layer == 2:
            pad_layer = 1
        pad_angle = -pad_angle

    rad = math.radians(comp_angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    wx = comp_x + lx * cos_a - ly * sin_a
    wy = comp_y + lx * sin_a + ly * cos_a
    wrot = (comp_angle + pad_angle) % 360.0
    return wx, wy, wrot, pad_layer


def resolve_epcb2_path(target: Path) -> Path:
    """Resolve an `.epcb2` file path from either a direct file or an `.eprj3` project directory."""
    if target.is_file():
        return target
    if target.is_dir():
        candidates = sorted(target.glob("pcb/*.epcb2")) + sorted(target.glob("*.epcb2"))
        if candidates:
            return candidates[0]
    raise FileNotFoundError(f"No .epcb2 file found at: {target}")


def parse_epcb2(path: Path) -> dict[str, Any]:
    """Parse an EasyEDA Pro V3 `.epcb2` file into the normalized audit data model."""
    epcb_path = resolve_epcb2_path(path)
    lines = epcb_path.read_text(encoding="utf-8").splitlines()

    devices: dict[str, dict[str, Any]] = {}
    footprints: dict[str, list[dict[str, Any]]] = {}

    pcb_components: dict[str, dict[str, Any]] = {}
    pcb_attrs: list[dict[str, Any]] = []
    pcb_pad_nets: dict[tuple[str, str], str] = {}
    pcb_pad_nets_by_num: dict[tuple[str, str], str] = {}
    pcb_strings: list[dict[str, Any]] = []
    pcb_tracks: list[dict[str, Any]] = []
    pcb_vias: list[dict[str, Any]] = []
    pcb_pours: list[dict[str, Any]] = []
    outline_pts: list[tuple[float, float]] = []
    rule_template = ""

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

        if cur_doc_type == "FOOTPRINT" and rtype == "PAD" and cur_doc_uuid:
            footprints.setdefault(cur_doc_uuid, []).append({"elemId": h.get("id", ""), **p})
            continue

        if cur_doc_type != "PCB":
            continue

        if rtype == "RULE_TEMPLATE":
            rule_template = str(p.get("name") or "")
        elif rtype == "COMPONENT":
            cid = str(h.get("id") or "")
            pcb_components[cid] = {"id": cid, **p}
        elif rtype == "ATTR":
            pcb_attrs.append({"id": str(h.get("id") or ""), **p})
        elif rtype == "PAD_NET":
            # id format: '["PAD_NET","<compId>","<padNum>","<elemId>"]'
            try:
                id_arr = json.loads(str(h.get("id") or "[]"))
                if isinstance(id_arr, list) and len(id_arr) >= 4:
                    cid, pnum, eid = str(id_arr[1]), str(id_arr[2]), str(id_arr[3])
                    net = str(p.get("padNet") or "")
                    pcb_pad_nets[(cid, eid)] = net
                    pcb_pad_nets_by_num[(cid, pnum)] = net
            except Exception:
                pass
        elif rtype == "STRING":
            origin = str(p.get("origin") or "CENTER_MIDDLE")
            pcb_strings.append(
                {
                    "id": str(h.get("id") or ""),
                    "layer": int(p.get("layerId") or 3),
                    "x": float(p.get("x") or 0.0),
                    "y": float(p.get("y") or 0.0),
                    "text": str(p.get("text") or ""),
                    "fontSize": float(p.get("fontSize") or 30.0),
                    "lineWidth": float(p.get("strokeWidth") or 6.0),
                    "align": ORIGIN_TO_ALIGN.get(origin, 5),
                    "rot": float(p.get("angle") or 0.0),
                    "mirror": bool(p.get("mirror")),
                }
            )
        elif rtype == "LINE":
            layer = int(p.get("layerId") or 1)
            if layer in (1, 2, 15, 16, 17, 18):  # copper layers
                pcb_tracks.append(
                    {
                        "id": str(h.get("id") or ""),
                        "net": str(p.get("netName") or ""),
                        "layer": layer,
                        "width": float(p.get("width") or 0.0),
                        "x1": float(p.get("startX") or 0.0),
                        "y1": float(p.get("startY") or 0.0),
                        "x2": float(p.get("endX") or 0.0),
                        "y2": float(p.get("endY") or 0.0),
                    }
                )
        elif rtype == "VIA":
            pcb_vias.append(
                {
                    "id": str(h.get("id") or ""),
                    "net": str(p.get("netName") or ""),
                    "x": float(p.get("centerX") or 0.0),
                    "y": float(p.get("centerY") or 0.0),
                    "d": float(p.get("viaDiameter") or 24.0),
                    "hd": float(p.get("holeDiameter") or 12.0),
                }
            )
        elif rtype == "POLY" and int(p.get("layerId") or 0) == 11:
            pts = _extract_poly_points(p.get("path") or [])
            if len(pts) >= 3:
                outline_pts = pts
        elif rtype == "POUR":
            paths = p.get("path") or []
            all_pts: list[tuple[float, float]] = []
            for sub in paths:
                if isinstance(sub, list):
                    all_pts.extend(_extract_poly_points(sub))
            if all_pts:
                xs = [pt[0] for pt in all_pts]
                ys = [pt[1] for pt in all_pts]
                pcb_pours.append(
                    {
                        "id": str(h.get("id") or ""),
                        "name": str(p.get("name") or ""),
                        "net": str(p.get("netName") or ""),
                        "layer": int(p.get("layerId") or 1),
                        "minX": min(xs),
                        "maxX": max(xs),
                        "minY": min(ys),
                        "maxY": max(ys),
                        "points": all_pts,
                    }
                )

    # Map component child attributes (Designator, Footprint UUID, Device UUID)
    comp_des: dict[str, str] = {}
    comp_fp_uuid: dict[str, str] = {}
    comp_dev_uuid: dict[str, str] = {}
    visible_attrs: list[dict[str, Any]] = []

    for a in pcb_attrs:
        pid = str(a.get("parentId") or "")
        key = str(a.get("key") or "")
        val = str(a.get("value") or "")
        if key == "Designator":
            comp_des[pid] = val
        elif key == "Footprint":
            comp_fp_uuid[pid] = val
        elif key == "Device":
            comp_dev_uuid[pid] = val

    for a in pcb_attrs:
        if not (a.get("keyVisible") or a.get("valueVisible")):
            continue
        if a.get("x") is None or a.get("y") is None:
            continue
        pid = str(a.get("parentId") or "")
        origin = str(a.get("origin") or "CENTER_MIDDLE")
        visible_attrs.append(
            {
                "id": a["id"],
                "parentId": pid,
                "parentDes": comp_des.get(pid, "?"),
                "layer": int(a.get("layerId") or 3),
                "x": float(a["x"]),
                "y": float(a["y"]),
                "key": str(a.get("key") or ""),
                "val": str(a.get("value") or ""),
                "fontSize": float(a.get("fontSize") or 30.0),
                "lineWidth": float(a.get("strokeWidth") or 6.0),
                "align": ORIGIN_TO_ALIGN.get(origin, 5),
                "rot": float(a.get("angle") or 0.0),
                "mirror": bool(a.get("mirror")),
            }
        )

    # Assemble rich components list and world-transformed pads
    components: list[dict[str, Any]] = []
    comp_map: dict[str, dict[str, Any]] = {}
    pads: list[dict[str, Any]] = []

    for cid, c in pcb_components.items():
        des = comp_des.get(cid, "?")
        cattrs = c.get("attrs") or {}
        dev_uuid = comp_dev_uuid.get(cid)
        if not dev_uuid and cattrs.get("DeviceName"):
            try:
                dev_uuid = json.loads(cattrs["DeviceName"]).get("uuid")
            except Exception:
                pass
        dev = devices.get(dev_uuid or "", {})
        dattrs = dev.get("attributes") or {}

        fp_uuid = comp_fp_uuid.get(cid) or str(dattrs.get("Footprint") or "")
        lcsc_id = str(dattrs.get("Supplier Part") or cattrs.get("Supplier Part") or "").strip()
        jlc_class = str(dattrs.get("JLCPCB Part Class") or "").strip()
        add_bom_raw = str(dattrs.get("Add into BOM", "yes")).strip().lower()
        add_into_bom = add_bom_raw not in ("no", "false", "0")
        desc = str(cattrs.get("Description") or dattrs.get("Description") or "")
        value_hint = (
            str(dattrs.get("Resistance") or "")
            or str(dattrs.get("Capacitance") or "")
            or str(dattrs.get("Inductance") or "")
            or str(dattrs.get("Value") or "")
            or str(dev.get("title") or "")
        )

        comp_info = {
            "id": cid,
            "des": des,
            "title": str(dev.get("title") or ""),
            "tags": dev.get("tags") or [],
            "value": value_hint,
            "description": desc,
            "supplierId": lcsc_id,
            "jlcpcbClass": jlc_class,
            "manufacturer": str(dattrs.get("Manufacturer") or ""),
            "mpn": str(dattrs.get("Manufacturer Part") or dev.get("title") or ""),
            "datasheet": str(dattrs.get("Datasheet") or ""),
            "footprint": fp_uuid,
            "addIntoBom": add_into_bom,
            "layer": int(c.get("layerId") or 1),
            "x": float(c.get("x") or 0.0),
            "y": float(c.get("y") or 0.0),
            "rot": float(c.get("angle") or 0.0),
        }
        components.append(comp_info)
        comp_map[cid] = comp_info

        for fp_pad in footprints.get(fp_uuid, []):
            wx, wy, wrot, wlayer = _transform_pad(
                comp_info["x"], comp_info["y"], comp_info["rot"], comp_info["layer"], fp_pad
            )
            dp = fp_pad.get("defaultPad") or {}
            ptype = str(dp.get("padType") or "RECT").upper()
            pw = float(dp.get("width") or 40.0)
            ph = float(dp.get("height") or pw)
            prad = float(dp.get("radius") or 0.0)
            pad_shape: list[Any]
            if ptype == "ELLIPSE":
                pad_shape = ["ELLIPSE", pw, ph]
            elif ptype == "OVAL":
                pad_shape = ["OVAL", pw, ph]
            else:
                pad_shape = ["RECT", pw, ph, prad]

            elem_id = str(fp_pad.get("elemId") or "")
            pnum = str(fp_pad.get("num") or "")
            net = pcb_pad_nets.get((cid, elem_id)) or pcb_pad_nets_by_num.get((cid, pnum)) or ""
            pads.append(
                {
                    "comp": des,
                    "compId": cid,
                    "num": pnum,
                    "layer": wlayer,
                    "x": wx,
                    "y": wy,
                    "rot": wrot,
                    "pad": pad_shape,
                    "hole": fp_pad.get("hole"),
                    "net": net,
                }
            )

    board_info: dict[str, Any] = {"outline": outline_pts}
    if outline_pts:
        xs = [pt[0] for pt in outline_pts]
        ys = [pt[1] for pt in outline_pts]
        board_info.update(
            minX=min(xs),
            maxX=max(xs),
            minY=min(ys),
            maxY=max(ys),
            width=max(xs) - min(xs),
            height=max(ys) - min(ys),
        )

    return {
        "sourceFile": str(epcb_path),
        "ruleTemplate": rule_template,
        "board": board_info,
        "components": components,
        "compMap": comp_map,
        "pads": pads,
        "strData": pcb_strings,
        "attrData": visible_attrs,
        "tracks": pcb_tracks,
        "viaData": pcb_vias,
        "pours": pcb_pours,
    }


def load_pcb_data(path: Path) -> dict[str, Any]:
    """Load either an EasyEDA Pro `.epcb2`/`.eprj3` directory OR a JSON dump."""
    if path.is_dir() or path.suffix.lower() == ".epcb2":
        return parse_epcb2(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("data"), dict):
        return raw["data"]
    return raw
