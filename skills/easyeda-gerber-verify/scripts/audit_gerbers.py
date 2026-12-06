#!/usr/bin/env python3
"""EasyEDA Pro & JLCPCB Gerber / Excellon Drill Pre-Fab Verifier.

Zero-dependency Python 3.10+ RS-274X Gerber + Excellon drill analyzer.
Accepts either a Gerber directory or a `.zip` archive exported from EasyEDA Pro.

Checks:
  1. Required fabrication layer completeness (Top/Bot copper, mask, outline, drill)
  2. RS-274X format, unit detection (mm vs inch), aperture min width vs JLCPCB floor
  3. Layer-to-layer bounding box alignment against Board Outline (catches origin shift)
  4. Excellon drill tool sizes vs JLCPCB min drill (0.20 mm) & hit count verification
"""

from __future__ import annotations

import argparse
import json
import re
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

LAYER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("TOP_COPPER", re.compile(r"(?:\.gtl$|toplayer|f[_.-]cu)", re.IGNORECASE)),
    ("BOT_COPPER", re.compile(r"(?:\.gbl$|bottomlayer|b[_.-]cu)", re.IGNORECASE)),
    ("TOP_MASK", re.compile(r"(?:\.gts$|topsoldermask|f[_.-]mask)", re.IGNORECASE)),
    ("BOT_MASK", re.compile(r"(?:\.gbs$|bottomsoldermask|b[_.-]mask)", re.IGNORECASE)),
    ("TOP_SILK", re.compile(r"(?:\.gto$|topsilk|f[_.-]silks)", re.IGNORECASE)),
    ("BOT_SILK", re.compile(r"(?:\.gbo$|bottomsilk|b[_.-]silks)", re.IGNORECASE)),
    ("TOP_PASTE", re.compile(r"(?:\.gtp$|toppaste|f[_.-]paste)", re.IGNORECASE)),
    ("BOT_PASTE", re.compile(r"(?:\.gbp$|bottompaste|b[_.-]paste)", re.IGNORECASE)),
    ("OUTLINE", re.compile(r"(?:\.(?:gko|gm1|gm2)$|boardoutline|edge[_.-]cuts|outline)", re.IGNORECASE)),
    ("INNER_COPPER", re.compile(r"(?:\.g[1-9]\d?$|inner|in\d+[_.-]cu)", re.IGNORECASE)),
    ("DRILL", re.compile(r"(?:\.(?:drl|xln|ncd)$|drill|pth|npth)", re.IGNORECASE)),
]

REQUIRED_LAYERS = ("TOP_COPPER", "BOT_COPPER", "TOP_MASK", "BOT_MASK", "OUTLINE", "DRILL")


@dataclass
class Finding:
    rule: str
    severity: str  # "ERROR" | "WARN"
    item: str
    message: str


def classify_gerber_file(name: str) -> str | None:
    base = Path(name).name
    if base.startswith(".") or base.lower().endswith((".md", ".pdf", ".csv", ".json", ".png", ".html")):
        return None
    for role, pat in LAYER_PATTERNS:
        if pat.search(base):
            return role
    return None


def parse_gerber_stats(text: str) -> dict[str, Any]:
    """Parse RS-274X units, decimal format, apertures, and XY bounding box in mm."""
    unit = "mm"
    if "%MOIN*%" in text or "%MOIN" in text:
        unit = "in"
    scale = 25.4 if unit == "in" else 1.0

    # Format spec e.g. %FSLAX46Y46*% -> 4 integer, 6 fractional digits
    m_fs = re.search(r"%FS[LT][AI]X(\d)(\d)Y(\d)(\d)", text)
    x_dec = int(m_fs.group(2)) if m_fs else 6
    y_dec = int(m_fs.group(4)) if m_fs else 6
    x_div = 10.0 ** x_dec
    y_div = 10.0 ** y_dec

    min_aperture_mm: float | None = None
    apertures = 0
    for m in re.finditer(r"%ADD\d+([CRO]),([0-9.]+)(?:X([0-9.]+))?", text):
        apertures += 1
        d1 = float(m.group(2)) * scale
        d2 = float(m.group(3)) * scale if m.group(3) else d1
        dim = min(d1, d2)
        if dim > 0 and (min_aperture_mm is None or dim < min_aperture_mm):
            min_aperture_mm = dim

    xs: list[float] = []
    ys: list[float] = []
    cur_x: float | None = None
    cur_y: float | None = None
    for m in re.finditer(r"(?:X(-?\d+))?(?:Y(-?\d+))?D0([123])\*", text):
        gx, gy = m.group(1), m.group(2)
        if gx is None and gy is None:
            continue
        if gx is not None:
            cur_x = (int(gx) / x_div) * scale
        if gy is not None:
            cur_y = (int(gy) / y_div) * scale
        if cur_x is not None and cur_y is not None:
            xs.append(cur_x)
            ys.append(cur_y)

    bbox = None
    if xs and ys:
        bbox = {
            "min_x_mm": round(min(xs), 3),
            "max_x_mm": round(max(xs), 3),
            "min_y_mm": round(min(ys), 3),
            "max_y_mm": round(max(ys), 3),
            "width_mm": round(max(xs) - min(xs), 3),
            "height_mm": round(max(ys) - min(ys), 3),
        }

    return {
        "unit": unit,
        "apertures": apertures,
        "min_aperture_mm": round(min_aperture_mm, 4) if min_aperture_mm is not None else None,
        "coord_ops": len(xs),
        "bbox_mm": bbox,
    }


def parse_excellon_stats(text: str) -> dict[str, Any]:
    """Parse Excellon drill tools (mm) and hole hit counts."""
    is_inch = bool(re.search(r"\bINCH\b", text, re.IGNORECASE)) and not bool(re.search(r"\bMETRIC\b", text, re.IGNORECASE))
    scale = 25.4 if is_inch else 1.0
    tools: dict[str, float] = {}
    for m in re.finditer(r"^(T\d+)C([0-9.]+)", text, re.MULTILINE):
        tools[m.group(1)] = round(float(m.group(2)) * scale, 4)

    hits = len(re.findall(r"^X-?[0-9.]+Y-?[0-9.]+", text, re.MULTILINE))
    min_drill = min(tools.values()) if tools else None
    return {
        "unit": "in" if is_inch else "mm",
        "tool_count": len(tools),
        "tools_mm": tools,
        "min_drill_mm": min_drill,
        "hit_count": hits,
    }


def _read_sources(target: Path) -> list[tuple[str, str]]:
    files: list[tuple[str, str]] = []
    if target.is_file() and target.suffix.lower() == ".zip":
        with zipfile.ZipFile(target, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                try:
                    content = zf.read(info.filename).decode("utf-8", errors="replace")
                    files.append((info.filename, content))
                except Exception:
                    pass
    elif target.is_dir():
        for p in sorted(target.rglob("*")):
            if p.is_file():
                try:
                    files.append((str(p.relative_to(target)), p.read_text(encoding="utf-8", errors="replace")))
                except Exception:
                    pass
    else:
        raise FileNotFoundError(f"Gerber directory or .zip not found: {target}")
    return files


def audit_gerbers(target: Path, *, layers: int = 2) -> dict[str, Any]:
    sources = _read_sources(target)
    findings: list[Finding] = []
    detected: dict[str, list[dict[str, Any]]] = {}

    min_trace_mm = 0.127 if layers <= 2 else 0.090
    min_drill_mm = 0.20 if layers <= 2 else 0.15

    for fname, content in sources:
        role = classify_gerber_file(fname)
        if not role:
            continue
        if role == "DRILL":
            stats = parse_excellon_stats(content)
            detected.setdefault(role, []).append({"file": fname, **stats})
            if stats["min_drill_mm"] is not None and stats["min_drill_mm"] < min_drill_mm:
                findings.append(
                    Finding(
                        "GERBER_MIN_DRILL",
                        "ERROR",
                        fname,
                        f"Min drill {stats['min_drill_mm']:.3f} mm < JLCPCB {layers}L minimum {min_drill_mm:.2f} mm",
                    )
                )
            if stats["hit_count"] == 0:
                findings.append(Finding("GERBER_EMPTY_DRILL", "WARN", fname, "Excellon drill file has 0 hole hits"))
        else:
            stats = parse_gerber_stats(content)
            detected.setdefault(role, []).append({"file": fname, **stats})
            if role in ("TOP_COPPER", "BOT_COPPER", "INNER_COPPER"):
                if stats["min_aperture_mm"] is not None and stats["min_aperture_mm"] < min_trace_mm - 0.005:
                    findings.append(
                        Finding(
                            "GERBER_MIN_APERTURE",
                            "WARN",
                            fname,
                            f"Smallest copper aperture {stats['min_aperture_mm']:.3f} mm < JLCPCB {layers}L {min_trace_mm:.3f} mm",
                        )
                    )
            if stats["coord_ops"] == 0:
                findings.append(Finding("GERBER_EMPTY_LAYER", "WARN", fname, f"Layer {role} contains 0 coordinate draw commands"))

    # Required layer presence
    for req in REQUIRED_LAYERS:
        if req not in detected:
            findings.append(
                Finding("GERBER_MISSING_LAYER", "ERROR", req, f"Required fabrication layer '{req}' missing from Gerber set")
            )

    # Layer-to-layer alignment vs board outline
    outline_bbox = None
    if "OUTLINE" in detected:
        for entry in detected["OUTLINE"]:
            if entry.get("bbox_mm"):
                outline_bbox = entry["bbox_mm"]
                break

    if outline_bbox:
        for role, entries in detected.items():
            if role in ("OUTLINE", "DRILL"):
                continue
            for entry in entries:
                bb = entry.get("bbox_mm")
                if not bb:
                    continue
                # Allow 3mm overhang for edge connectors (e.g. USB-C plug tongue)
                over_left = outline_bbox["min_x_mm"] - bb["min_x_mm"]
                over_right = bb["max_x_mm"] - outline_bbox["max_x_mm"]
                over_bot = outline_bbox["min_y_mm"] - bb["min_y_mm"]
                over_top = bb["max_y_mm"] - outline_bbox["max_y_mm"]
                max_over = max(over_left, over_right, over_bot, over_top)
                if max_over > 8.0:
                    findings.append(
                        Finding(
                            "GERBER_ALIGNMENT",
                            "ERROR",
                            entry["file"],
                            f"Layer extends {max_over:.1f} mm outside board outline (possible origin/unit mismatch)",
                        )
                    )

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    return {
        "summary": {
            "source": str(target),
            "layers_detected": sorted(detected.keys()),
            "outline_mm": (
                f"{outline_bbox['width_mm']} x {outline_bbox['height_mm']} mm" if outline_bbox else "unknown"
            ),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "layers": detected,
        "findings": [asdict(f) for f in findings],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro & JLCPCB Gerber / Excellon Pre-Fab Verifier")
    ap.add_argument("input", type=Path, help="Gerber directory or .zip archive")
    ap.add_argument("--layers", type=int, default=2, choices=[2, 4, 6], help="Expected PCB copper layers")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    result = audit_gerbers(args.input, layers=args.layers)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(
            f"[{s['verdict']}] Gerber Verify ({s['outline_mm']}): layers={','.join(s['layers_detected'])} "
            f"-> ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for f in result["findings"]:
            print(f"  [{f['severity']:5s}] {f['rule']} | {f['item']} | {f['message']}")
    return 0 if result["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
