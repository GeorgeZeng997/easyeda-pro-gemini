#!/usr/bin/env python3
"""EasyEDA Pro Routing, Power, Differential Pair & RF Keepout DFM Auditor.

Zero-dependency Python 3.10+ verifier tailored for JLCPCB 2-layer and 4-layer PCBs.
Checks:
  1. JLCPCB minimum trace width (5.0 mil for 2-layer, 3.5 mil for 4-layer)
  2. Power rail trace widths (VBUS/5V/3V3/VCC/VDD/GND: error < 8 mil, warn < 12 mil)
  3. Acute trace angles / acid traps (< 85 deg) & sharp 90-deg bends on high-speed nets
  4. Differential pair total routed length skew (USB_DP/DN, *_P/*_N)
  5. RF / Antenna keepout copper intrusions (tracks, vias, and copper pours)
  6. Decoupling capacitor proximity to nearest IC power pin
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

POWER_NET_RE = re.compile(
    r"^(?:\+|-)?(?:VBUS|5V|3V3|3\.3V|1V8|1\.8V|12V|24V|VCC|VDD|VIN|VOUT|VBAT|VSYS|GND|AGND|DGND|PGND)(?:_.*)?$",
    re.IGNORECASE,
)
GND_NET_RE = re.compile(r"^(?:GND|AGND|DGND|PGND|VSS)(?:_.*)?$", re.IGNORECASE)
HIGHSPEED_NET_RE = re.compile(
    r"(?:USB|DP|DN|D\+|D-|CLK|SCLK|MCLK|XTAL|SDIO|QSPI|MIPI|ETH|CAN|LVDS)",
    re.IGNORECASE,
)
DIFF_POS_RE = re.compile(r"^(.+?)(?:_DP|_D\+|_P|\+)$", re.IGNORECASE)
DIFF_NEG_RE = re.compile(r"^(.+?)(?:_DN|_D-|_N|-)$", re.IGNORECASE)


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


def _segment_box(x1: float, y1: float, x2: float, y2: float) -> BBox:
    return BBox(min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2))


def audit_routing_dfm(
    data: dict[str, Any],
    *,
    layers: int = 2,
    power_warn_width: float = 12.0,
    power_err_width: float = 8.0,
    max_diff_skew: float = 50.0,
    max_decouple_dist: float = 350.0,
    keepouts: list[BBox] | None = None,
) -> dict[str, Any]:
    payload = data["data"] if isinstance(data.get("data"), dict) and ("pads" in data["data"] or "tracks" in data["data"]) else data

    tracks_raw = payload.get("tracks") or []
    vias_raw = payload.get("viaData") or payload.get("vias") or []
    pours_raw = payload.get("pours") or []
    pads_raw = payload.get("pads") or []

    min_trace_width = 5.0 if layers <= 2 else 3.5
    findings: list[Finding] = []
    net_lengths: dict[str, float] = {}
    endpoints: dict[tuple[int, str, int, int], list[tuple[float, float]]] = {}
    narrow_pwr_err: dict[str, list[float]] = {}
    narrow_pwr_warn: dict[str, list[float]] = {}

    # 1. Track width, keepout, length & adjacency
    for idx, tr in enumerate(tracks_raw):
        net = str(tr.get("net") or "")
        layer = int(tr.get("layer", 1))
        width = float(tr.get("width") or 0.0)
        x1, y1 = float(tr["x1"]), float(tr["y1"])
        x2, y2 = float(tr["x2"]), float(tr["y2"])
        label = f"TRACK[{idx}]:{net or 'UNASSIGNED'}@L{layer}"

        seg_len = math.hypot(x2 - x1, y2 - y1)
        if net:
            net_lengths[net] = net_lengths.get(net, 0.0) + seg_len

        if width < min_trace_width:
            findings.append(
                Finding(
                    rule="TRACE_MIN_WIDTH",
                    severity="ERROR",
                    item=label,
                    message=f"Width {width:g} mil < {min_trace_width:g} mil JLCPCB {layers}-layer minimum",
                )
            )
        elif net and POWER_NET_RE.match(net):
            if width < power_err_width:
                narrow_pwr_err.setdefault(net, []).append(width)
            elif width < power_warn_width:
                narrow_pwr_warn.setdefault(net, []).append(width)

        if keepouts:
            sbox = _segment_box(x1, y1, x2, y2)
            for ki, kbox in enumerate(keepouts):
                if intersects(sbox, kbox, width / 2.0):
                    findings.append(
                        Finding(
                            rule="KEEPOUT_COPPER",
                            severity="ERROR",
                            item=label,
                            message=f"Copper track enters RF/antenna keepout zone #{ki + 1}",
                        )
                    )

        if seg_len > 1e-3:
            dx, dy = (x2 - x1) / seg_len, (y2 - y1) / seg_len
            k1 = (layer, net, round(x1 * 10), round(y1 * 10))
            k2 = (layer, net, round(x2 * 10), round(y2 * 10))
            endpoints.setdefault(k1, []).append((dx, dy))
            endpoints.setdefault(k2, []).append((-dx, -dy))

    for net, widths in sorted(narrow_pwr_err.items()):
        findings.append(
            Finding(
                rule="POWER_TRACE_WIDTH",
                severity="ERROR",
                item=f"NET:{net}",
                message=f"{len(widths)} segment(s) on power net '{net}' have min width {min(widths):g} mil (< {power_err_width:g} mil floor)",
            )
        )
    for net, widths in sorted(narrow_pwr_warn.items()):
        findings.append(
            Finding(
                rule="POWER_TRACE_WIDTH",
                severity="WARN",
                item=f"NET:{net}",
                message=f"{len(widths)} segment(s) on power net '{net}' have min width {min(widths):g} mil (< {power_warn_width:g} mil recommended)",
            )
        )

    # 2. Acute bends (<85 deg) & sharp 90-deg bends on high-speed nets
    pad_centers = [(float(p["x"]), float(p["y"])) for p in pads_raw if "x" in p and "y" in p]
    for (layer, net, rx, ry), vecs in endpoints.items():
        if len(vecs) < 2:
            continue
        nx, ny = rx / 10.0, ry / 10.0
        on_pad = any(abs(nx - px) < 12.0 and abs(ny - py) < 12.0 for px, py in pad_centers)
        for i in range(len(vecs)):
            for j in range(i + 1, len(vecs)):
                dot = max(-1.0, min(1.0, vecs[i][0] * vecs[j][0] + vecs[i][1] * vecs[j][1]))
                angle = math.degrees(math.acos(dot))
                node = f"NODE:{net or 'UNASSIGNED'}@L{layer}({nx:.1f},{ny:.1f})"
                if angle < 85.0 and not (on_pad and len(vecs) >= 3):
                    findings.append(
                        Finding(
                            rule="ACUTE_BEND",
                            severity="ERROR",
                            item=node,
                            message=f"Acute acid-trap bend ({angle:.1f} deg < 85 deg)",
                        )
                    )
                elif 85.0 <= angle <= 95.0 and net and HIGHSPEED_NET_RE.search(net):
                    findings.append(
                        Finding(
                            rule="HIGHSPEED_90DEG",
                            severity="WARN",
                            item=node,
                            message=f"Sharp 90-deg bend ({angle:.1f} deg) on high-speed net '{net}'; prefer 45-deg miter",
                        )
                    )

    # 3. Differential pair length matching
    pos_nets: dict[str, tuple[str, float]] = {}
    neg_nets: dict[str, tuple[str, float]] = {}
    for net, length in net_lengths.items():
        mp = DIFF_POS_RE.match(net)
        mn = DIFF_NEG_RE.match(net)
        if mp:
            pos_nets[mp.group(1).upper()] = (net, length)
        elif mn:
            neg_nets[mn.group(1).upper()] = (net, length)

    diff_pairs_checked = 0
    for base, (pnet, plen) in pos_nets.items():
        if base in neg_nets:
            nnet, nlen = neg_nets[base]
            diff_pairs_checked += 1
            skew = abs(plen - nlen)
            if skew > max_diff_skew:
                findings.append(
                    Finding(
                        rule="DIFF_PAIR_SKEW",
                        severity="WARN",
                        item=f"{pnet}/{nnet}",
                        message=f"Length skew {skew:.1f} mil ({plen:.1f} vs {nlen:.1f} mil) > {max_diff_skew:g} mil budget",
                    )
                )

    # 4. Keepout check on vias and copper pours
    if keepouts:
        for ki, kbox in enumerate(keepouts):
            for v in vias_raw:
                r = float(v.get("d", 24.0)) / 2.0
                vx, vy = float(v["x"]), float(v["y"])
                vbox = BBox(vx - r, vx + r, vy - r, vy + r)
                if intersects(vbox, kbox, 0.0):
                    findings.append(
                        Finding(
                            rule="KEEPOUT_COPPER",
                            severity="ERROR",
                            item=f"VIA({vx:.1f},{vy:.1f})",
                            message=f"Via enters RF/antenna keepout zone #{ki + 1}",
                        )
                    )
            for pi, pour in enumerate(pours_raw):
                if all(k in pour for k in ("minX", "maxX", "minY", "maxY")):
                    pbox = BBox(float(pour["minX"]), float(pour["maxX"]), float(pour["minY"]), float(pour["maxY"]))
                    if intersects(pbox, kbox, 0.0):
                        findings.append(
                            Finding(
                                rule="KEEPOUT_COPPER",
                                severity="ERROR",
                                item=f"POUR[{pi}]:{pour.get('net', '?')}@L{pour.get('layer', '?')}",
                                message=f"Copper pour enters RF/antenna keepout zone #{ki + 1}",
                            )
                        )

    # 5. Decoupling capacitor proximity to nearest IC power pin (same non-GND rail)
    ic_rail_pins: dict[str, list[tuple[str, float, float]]] = {}
    cap_pads: dict[str, list[dict[str, Any]]] = {}
    for p in pads_raw:
        comp = str(p.get("comp") or "")
        net = str(p.get("net") or "")
        if not comp or not net:
            continue
        if re.match(r"^U\d+", comp, re.IGNORECASE) and POWER_NET_RE.match(net) and not GND_NET_RE.match(net):
            ic_rail_pins.setdefault(net.upper(), []).append((comp, float(p["x"]), float(p["y"])))
        elif re.match(r"^C\d+", comp, re.IGNORECASE):
            cap_pads.setdefault(comp, []).append(p)

    for cap, cpads in cap_pads.items():
        nets = {str(p.get("net") or "") for p in cpads}
        has_gnd = any(GND_NET_RE.match(n) for n in nets)
        pwr_nets = [n for n in nets if POWER_NET_RE.match(n) and not GND_NET_RE.match(n)]
        if not (has_gnd and pwr_nets):
            continue
        cx = sum(float(p["x"]) for p in cpads) / len(cpads)
        cy = sum(float(p["y"]) for p in cpads) / len(cpads)
        for rail in pwr_nets:
            pins = ic_rail_pins.get(rail.upper())
            if not pins:
                continue
            nearest = min(pins, key=lambda ip: math.hypot(ip[1] - cx, ip[2] - cy))
            dist = math.hypot(nearest[1] - cx, nearest[2] - cy)
            if dist > max_decouple_dist:
                findings.append(
                    Finding(
                        rule="DECOUPLING_DISTANCE",
                        severity="WARN",
                        item=f"{cap}({rail})",
                        message=(
                            f"Bypass cap is {dist:.0f} mil ({dist * 0.0254:.1f} mm) from nearest IC pin "
                            f"{nearest[0]} (recommended <= {max_decouple_dist:g} mil)"
                        ),
                    )
                )

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    return {
        "summary": {
            "layers": layers,
            "tracks_checked": len(tracks_raw),
            "vias_checked": len(vias_raw),
            "pours_checked": len(pours_raw),
            "diff_pairs_checked": diff_pairs_checked,
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "findings": [asdict(f) for f in findings],
    }


def _parse_keepout(spec: str) -> BBox:
    parts = [float(p.strip()) for p in spec.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("Keepout must be X1,Y1,X2,Y2 in mil")
    return BBox(min(parts[0], parts[2]), max(parts[0], parts[2]), min(parts[1], parts[3]), max(parts[1], parts[3]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Routing, Power & RF Keepout DFM Auditor")
    ap.add_argument("input", type=Path, help="Path to PCB JSON dump")
    ap.add_argument("--layers", type=int, default=2, choices=[2, 4, 6], help="PCB layer count (default 2)")
    ap.add_argument("--power-warn", type=float, default=12.0, help="Power trace warning width in mil")
    ap.add_argument("--power-err", type=float, default=8.0, help="Power trace error width in mil")
    ap.add_argument("--max-diff-skew", type=float, default=50.0, help="Max diff-pair length skew in mil")
    ap.add_argument("--max-decouple-dist", type=float, default=350.0, help="Max decoupling cap distance in mil")
    ap.add_argument("--keepout", action="append", type=_parse_keepout, default=[], help="RF keepout X1,Y1,X2,Y2 in mil")
    ap.add_argument("--json", action="store_true", help="Emit JSON report")
    args = ap.parse_args(argv)

    raw = load_pcb_data(args.input)
    result = audit_routing_dfm(
        raw,
        layers=args.layers,
        power_warn_width=args.power_warn,
        power_err_width=args.power_err,
        max_diff_skew=args.max_diff_skew,
        max_decouple_dist=args.max_decouple_dist,
        keepouts=args.keepout,
    )

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(
            f"[{s['verdict']}] Routing DFM ({s['layers']}L): {s['tracks_checked']} tracks, "
            f"{s['vias_checked']} vias, {s['pours_checked']} pours, {s['diff_pairs_checked']} diff pairs -> "
            f"ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for f in result["findings"]:
            print(f"  [{f['severity']}] {f['rule']} | {f['item']} | {f['message']}")

    return 0 if result["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
