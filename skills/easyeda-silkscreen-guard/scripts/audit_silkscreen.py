#!/usr/bin/env python3
"""EasyEDA Pro Silkscreen Collision Guard & Auto-Placement Solver.

Zero-dependency Python 3.10+ auditor for EasyEDA Pro PCB JSON dumps.
Checks:
  - Silkscreen vs SMD / TH pads (Layer 3 -> 1/12, Layer 4 -> 2/12)
  - Silkscreen vs board outline & right-edge corner chamfers
  - Silkscreen vs silkscreen text-to-text collisions
  - Silkscreen vs via annular rings
  - JLCPCB silkscreen legibility floor (lineWidth >= 5.9 mil, fontSize >= 28 mil)
  - Optional --suggest-fix solver that proposes collision-free coordinates
    for every colliding component designator.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data


@dataclass
class BBox:
    min_x: float
    max_x: float
    min_y: float
    max_y: float


@dataclass
class Finding:
    rule: str
    severity: str  # "ERROR" | "WARN"
    item: str
    message: str


def intersects(a: BBox, b: BBox, margin: float = 0.0) -> bool:
    return not (
        a.max_x + margin < b.min_x
        or a.min_x - margin > b.max_x
        or a.max_y + margin < b.min_y
        or a.min_y - margin > b.max_y
    )


def pad_bbox(p: dict[str, Any]) -> BBox:
    shape = p.get("pad")
    w, h = 40.0, 40.0
    if isinstance(shape, list) and shape:
        kind = shape[0]
        if kind in ("RECT", "ELLIPSE", "OVAL") and len(shape) >= 3:
            w, h = float(shape[1]), float(shape[2])
        elif kind == "POLYGON":
            xs: list[float] = []
            ys: list[float] = []
            for i in range(1, len(shape) - 1, 2):
                if isinstance(shape[i], (int, float)) and isinstance(shape[i + 1], (int, float)):
                    xs.append(float(shape[i]))
                    ys.append(float(shape[i + 1]))
            if xs:
                w = max(xs) - min(xs)
                h = max(ys) - min(ys)
    rad = math.radians(float(p.get("rot") or 0.0))
    c, s = abs(math.cos(rad)), abs(math.sin(rad))
    bw = w * c + h * s
    bh = w * s + h * c
    x, y = float(p["x"]), float(p["y"])
    return BBox(x - bw / 2.0, x + bw / 2.0, y - bh / 2.0, y + bh / 2.0)


def text_bbox(t: dict[str, Any]) -> BBox:
    txt = str(t.get("text") if t.get("text") is not None else (t.get("val") or ""))
    sz = float(t.get("fontSize") or 30.0)
    lw = float(t.get("lineWidth") or 6.0)
    w = len(txt) * sz * 0.90 + lw
    h = sz * 1.15 + lw
    align = int(t.get("align") or t.get("alignMode") or 5)

    if align in (1, 2, 3):
        lx0, lx1 = 0.0, w
    elif align in (4, 5, 6):
        lx0, lx1 = -w / 2.0, w / 2.0
    else:
        lx0, lx1 = -w, 0.0

    if align in (1, 4, 7):
        ly0, ly1 = -h, 0.0
    elif align in (2, 5, 8):
        ly0, ly1 = -h / 2.0, h / 2.0
    else:
        ly0, ly1 = 0.0, h

    rad = math.radians(float(t.get("rot") if t.get("rot") is not None else (t.get("rotation") or 0.0)))
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    tx, ty = float(t["x"]), float(t["y"])
    xs: list[float] = []
    ys: list[float] = []
    for cx, cy in ((lx0, ly0), (lx1, ly0), (lx1, ly1), (lx0, ly1)):
        xs.append(tx + cx * cos_a - cy * sin_a)
        ys.append(ty + cx * sin_a + cy * cos_a)
    return BBox(min(xs), max(xs), min(ys), max(ys))


def silk_matches_pad_layer(silk_layer: int, pad_layer: int) -> bool:
    if silk_layer == 3:
        return pad_layer in (1, 12)
    if silk_layer == 4:
        return pad_layer in (2, 12)
    return False


def is_inside_board(
    box: BBox,
    board_w: float,
    board_h: float,
    inset: float,
    bevel_right: float = 0.0,
) -> bool:
    if (
        box.min_x < inset
        or box.max_x > board_w - inset
        or box.min_y < inset
        or box.max_y > board_h - inset
    ):
        return False
    if bevel_right > 0.0:
        diag = inset * math.sqrt(2.0)
        if box.max_x - box.min_y > (board_w - bevel_right) - diag:
            return False
        if box.max_x + box.max_y > (board_w + board_h - bevel_right) - diag:
            return False
    return True


def _suggest_clean_position(
    des: str,
    layer: int,
    comp_box: BBox,
    pad_entries: list[dict[str, Any]],
    via_entries: list[dict[str, Any]],
    occupied_boxes: list[tuple[int, BBox]],
    *,
    board_w: float | None,
    board_h: float | None,
    bevel_right: float,
    pad_margin: float,
    via_margin: float,
    text_margin: float,
    edge_inset: float,
    target_size: float = 30.0,
    target_lw: float = 6.0,
) -> dict[str, Any] | None:
    """Search clean candidate positions around a component bounding box."""
    cx = (comp_box.min_x + comp_box.max_x) / 2.0
    cy = (comp_box.min_y + comp_box.max_y) / 2.0
    half_w = (comp_box.max_x - comp_box.min_x) / 2.0
    half_h = (comp_box.max_y - comp_box.min_y) / 2.0

    # Spiral outward offsets around N/S/E/W and slight shifts
    for extra in (22.0, 35.0, 50.0, 70.0, 95.0, 125.0):
        candidates: list[tuple[float, float, float]] = [
            (cx, comp_box.max_y + pad_margin + extra, 0.0),
            (cx, comp_box.min_y - pad_margin - extra, 0.0),
            (comp_box.min_x - pad_margin - extra, cy, 0.0),
            (comp_box.max_x + pad_margin + extra, cy, 0.0),
            (comp_box.min_x - pad_margin - extra, cy, 90.0),
            (comp_box.max_x + pad_margin + extra, cy, 90.0),
            (cx - half_w * 0.5, comp_box.max_y + pad_margin + extra, 0.0),
            (cx + half_w * 0.5, comp_box.max_y + pad_margin + extra, 0.0),
            (cx - half_w * 0.5, comp_box.min_y - pad_margin - extra, 0.0),
            (cx + half_w * 0.5, comp_box.min_y - pad_margin - extra, 0.0),
            (comp_box.min_x - pad_margin - extra, cy + half_h * 0.5, 90.0),
            (comp_box.max_x + pad_margin + extra, cy - half_h * 0.5, 90.0),
        ]
        for x, y, rot in candidates:
            spec = {
                "x": round(x, 1),
                "y": round(y, 1),
                "val": des,
                "fontSize": target_size,
                "lineWidth": target_lw,
                "align": 5,
                "rot": rot,
            }
            box = text_bbox(spec)
            if board_w is not None and board_h is not None:
                if not is_inside_board(box, board_w, board_h, edge_inset, bevel_right):
                    continue
            if any(
                silk_matches_pad_layer(layer, p["layer"]) and intersects(box, p["box"], pad_margin)
                for p in pad_entries
            ):
                continue
            if any(intersects(box, v["box"], via_margin) for v in via_entries):
                continue
            if any(ol == layer and intersects(box, ob, text_margin) for ol, ob in occupied_boxes):
                continue
            return {
                "layer": layer,
                "x": round(x, 1),
                "y": round(y, 1),
                "rotation": rot,
                "fontSize": target_size,
                "lineWidth": target_lw,
                "alignMode": 5,
                "mirror": layer == 4,
            }
    return None


def audit_silkscreen(
    data: dict[str, Any],
    *,
    board_w: float | None = None,
    board_h: float | None = None,
    bevel_right: float = 0.0,
    pad_margin: float = 15.0,
    via_margin: float = 6.0,
    text_margin: float = 10.0,
    edge_inset: float = 15.0,
    min_silk_lw: float = 5.9,
    min_silk_size: float = 28.0,
    strict_via: bool = False,
    suggest_fix: bool = False,
) -> dict[str, Any]:
    payload = data["data"] if isinstance(data.get("data"), dict) and "pads" in data["data"] else data

    pads_raw = payload.get("pads") or []
    vias_raw = payload.get("viaData") or payload.get("vias") or []
    strings_raw = payload.get("strData") or payload.get("strings") or []
    attrs_raw = payload.get("attrData") or payload.get("attrs") or []

    pad_entries: list[dict[str, Any]] = []
    comp_pad_boxes: dict[str, BBox] = {}
    for p in pads_raw:
        box = pad_bbox(p)
        comp = str(p.get("comp", "?"))
        pad_entries.append(
            {"comp": comp, "num": str(p.get("num", "?")), "layer": int(p.get("layer", 1)), "box": box}
        )
        if comp not in comp_pad_boxes:
            comp_pad_boxes[comp] = BBox(box.min_x, box.max_x, box.min_y, box.max_y)
        else:
            cb = comp_pad_boxes[comp]
            cb.min_x = min(cb.min_x, box.min_x)
            cb.max_x = max(cb.max_x, box.max_x)
            cb.min_y = min(cb.min_y, box.min_y)
            cb.max_y = max(cb.max_y, box.max_y)

    via_entries = [
        {
            "x": float(v["x"]),
            "y": float(v["y"]),
            "d": float(v.get("d", 24.0)),
            "box": BBox(
                float(v["x"]) - float(v.get("d", 24.0)) / 2.0,
                float(v["x"]) + float(v.get("d", 24.0)) / 2.0,
                float(v["y"]) - float(v.get("d", 24.0)) / 2.0,
                float(v["y"]) + float(v.get("d", 24.0)) / 2.0,
            ),
        }
        for v in vias_raw
    ]

    text_entries: list[dict[str, Any]] = []
    for s in strings_raw:
        layer = int(s.get("layer", 3))
        if layer not in (3, 4):
            continue
        text_entries.append(
            {
                "kind": "STR",
                "id": s.get("id"),
                "des": None,
                "label": f"STR:{s.get('text', '')}",
                "layer": layer,
                "fontSize": float(s.get("fontSize") or 0.0),
                "lineWidth": float(s.get("lineWidth") or 0.0),
                "box": text_bbox(s),
            }
        )
    for a in attrs_raw:
        layer = int(a.get("layer", 3))
        if layer not in (3, 4):
            continue
        des = str(a.get("parentDes") or a.get("des") or a.get("val") or "?")
        text_entries.append(
            {
                "kind": "DES",
                "id": a.get("id"),
                "des": des,
                "label": f"DES:{des}",
                "layer": layer,
                "fontSize": float(a.get("fontSize") or 0.0),
                "lineWidth": float(a.get("lineWidth") or 0.0),
                "box": text_bbox(a),
            }
        )

    findings: list[Finding] = []
    failing_des: set[str] = set()

    for t in text_entries:
        box: BBox = t["box"]
        hit_pads = [
            f"{p['comp']}.{p['num']}"
            for p in pad_entries
            if silk_matches_pad_layer(t["layer"], p["layer"]) and intersects(box, p["box"], pad_margin)
        ]
        if hit_pads:
            if t["des"]:
                failing_des.add(t["des"])
            findings.append(
                Finding(
                    rule="SILK_PAD_OVERLAP",
                    severity="ERROR",
                    item=t["label"],
                    message=f"Within {pad_margin:g} mil of pad(s): {', '.join(hit_pads[:8])}",
                )
            )

        if board_w is not None and board_h is not None:
            if not is_inside_board(box, board_w, board_h, edge_inset, bevel_right):
                if t["des"]:
                    failing_des.add(t["des"])
                findings.append(
                    Finding(
                        rule="SILK_OUT_OF_BOARD",
                        severity="ERROR",
                        item=t["label"],
                        message=(
                            f"Exceeds {edge_inset:g} mil inset inside {board_w:g}x{board_h:g} mil: "
                            f"[{box.min_x:.0f}..{box.max_x:.0f}, {box.min_y:.0f}..{box.max_y:.0f}]"
                        ),
                    )
                )

        hit_vias = [
            f"({v['x']:.0f},{v['y']:.0f})"
            for v in via_entries
            if intersects(box, v["box"], via_margin)
        ]
        if hit_vias:
            if strict_via and t["des"]:
                failing_des.add(t["des"])
            findings.append(
                Finding(
                    rule="SILK_VIA_OVERLAP",
                    severity="ERROR" if strict_via else "WARN",
                    item=t["label"],
                    message=f"Within {via_margin:g} mil of via(s): {', '.join(hit_vias[:6])}",
                )
            )

        if t["lineWidth"] < min_silk_lw or t["fontSize"] < min_silk_size:
            findings.append(
                Finding(
                    rule="SILK_JLCPCB_SPEC",
                    severity="WARN",
                    item=t["label"],
                    message=(
                        f"fontSize={t['fontSize']:g} mil, lineWidth={t['lineWidth']:g} mil "
                        f"(JLCPCB floor: size >= {min_silk_size:g} mil, width >= {min_silk_lw:g} mil)"
                    ),
                )
            )

    for i in range(len(text_entries)):
        for j in range(i + 1, len(text_entries)):
            a, b = text_entries[i], text_entries[j]
            if a["layer"] == b["layer"] and intersects(a["box"], b["box"], text_margin):
                if a["des"]:
                    failing_des.add(a["des"])
                if b["des"]:
                    failing_des.add(b["des"])
                findings.append(
                    Finding(
                        rule="SILK_TEXT_OVERLAP",
                        severity="ERROR",
                        item=f"{a['label']} <-> {b['label']}",
                        message=f"Silkscreen text collision on layer {a['layer']} (margin {text_margin:g} mil)",
                    )
                )

    suggestions: dict[str, Any] = {}
    if suggest_fix and failing_des:
        occupied: list[tuple[int, BBox]] = [
            (t["layer"], t["box"])
            for t in text_entries
            if not (t["des"] and t["des"] in failing_des)
        ]
        for t in text_entries:
            des = t["des"]
            if not des or des not in failing_des or des not in comp_pad_boxes:
                continue
            sol = _suggest_clean_position(
                des,
                t["layer"],
                comp_pad_boxes[des],
                pad_entries,
                via_entries,
                occupied,
                board_w=board_w,
                board_h=board_h,
                bevel_right=bevel_right,
                pad_margin=pad_margin,
                via_margin=via_margin,
                text_margin=text_margin,
                edge_inset=edge_inset,
            )
            if sol:
                suggestions[des] = {"primitiveId": t["id"], **sol}
                occupied.append((sol["layer"], text_bbox({**sol, "val": des})))

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    out: dict[str, Any] = {
        "summary": {
            "pads_checked": len(pad_entries),
            "vias_checked": len(via_entries),
            "silkscreen_texts_checked": len(text_entries),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "findings": [asdict(f) for f in findings],
    }
    if suggest_fix:
        out["suggested_fixes"] = suggestions
    return out


def _parse_board(spec: str) -> tuple[float, float]:
    parts = re.split(r"[xX,]", spec.strip())
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("Board size must be WxH in mil, e.g. 2205x1102")
    return float(parts[0]), float(parts[1])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Silkscreen Guard & Auto-Placement Solver")
    ap.add_argument("input", type=Path, help="Path to PCB JSON dump from EasyEDA Pro MCP")
    ap.add_argument("--board", type=_parse_board, default=None, help="Board size WxH in mil")
    ap.add_argument("--bevel-right", type=float, default=0.0, help="Right-edge 45-deg bevel in mil")
    ap.add_argument("--pad-margin", type=float, default=15.0, help="Silkscreen-to-pad clearance in mil")
    ap.add_argument("--via-margin", type=float, default=6.0, help="Silkscreen-to-via clearance in mil")
    ap.add_argument("--text-margin", type=float, default=10.0, help="Silkscreen-to-silkscreen clearance in mil")
    ap.add_argument("--edge-inset", type=float, default=15.0, help="Board edge inset in mil")
    ap.add_argument("--strict-via", action="store_true", help="Treat silkscreen-on-via as ERROR")
    ap.add_argument("--suggest-fix", action="store_true", help="Compute collision-free coordinates for failing designators")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    raw = load_pcb_data(args.input)
    board = raw.get("board") or {}
    bw, bh = args.board if args.board else (board.get("width"), board.get("height"))
    result = audit_silkscreen(
        raw,
        board_w=bw,
        board_h=bh,
        bevel_right=args.bevel_right,
        pad_margin=args.pad_margin,
        via_margin=args.via_margin,
        text_margin=args.text_margin,
        edge_inset=args.edge_inset,
        strict_via=args.strict_via,
        suggest_fix=args.suggest_fix,
    )

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(
            f"[{s['verdict']}] Silkscreen Guard: {s['silkscreen_texts_checked']} texts vs "
            f"{s['pads_checked']} pads, {s['vias_checked']} vias -> ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for f in result["findings"]:
            print(f"  [{f['severity']}] {f['rule']} | {f['item']} | {f['message']}")
        if args.suggest_fix and result.get("suggested_fixes"):
            print(f"  [AUTO-FIX] Computed collision-free positions for {len(result['suggested_fixes'])} designator(s):")
            for des, cfg in result["suggested_fixes"].items():
                print(
                    f"    {des}: x={cfg['x']}, y={cfg['y']}, rot={cfg['rotation']}, "
                    f"size={cfg['fontSize']}, lw={cfg['lineWidth']}, align=5"
                )

    return 0 if result["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
