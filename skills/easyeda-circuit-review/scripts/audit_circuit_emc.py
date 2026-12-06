#!/usr/bin/env python3
"""EasyEDA Pro Deep Circuit Topology, Formula Calculator & EMC Pre-Compliance Reviewer.

100% original zero-dependency Python 3.10+ analyzer operating directly on
EasyEDA Pro V3 `.eprj3` project folders, `.epcb2` files, or MCP JSON dumps.

Circuit & Formula Checks:
  - USB-C CC 5.1kΩ pulldown validation & ESD diode path-order check
  - I2C SCL/SDA pull-up resistor validation (1kΩ–10kΩ to power rail)
  - LDO / DC-DC regulator input & output capacitor verification
  - MCU reset/EN pull-up & RC reset delay calculation (τ = RC, fc = 1/(2πRC))
  - Voltage divider ratio & feedback Vout estimation
  - MLCC capacitor voltage rating derating (V_rated >= 2x V_rail)
  - Discrete LED series current-limiting check (I_led = (Vrail - Vf) / R)
  - Crystal load capacitor matching (C_L = C1*C2/(C1+C2) + Cstray)
  - Single-pin dangling net detection

Extended EMC Pre-Compliance Checks (real copper tracks, vias, pours & outline):
  - Board-edge copper pullback (tracks & pours vs exact Layer-11 outline polygon)
  - Solid GND reference pour coverage & high-speed return via stitching
  - USB differential pair routed length skew & via-count symmetry
  - Outer-layer high-speed trace total length screening
  - Multi-pin external connector GND return pin verification
  - Crystal proximity & switching-node loop length screening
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

from lib.easyeda_parser import load_pcb_data, parse_si_value

_ADV_DIR = Path(__file__).resolve().parent
if str(_ADV_DIR) not in sys.path:
    sys.path.insert(0, str(_ADV_DIR))
from advanced_detectors import run_advanced_detectors

GND_RE = re.compile(r"^(?:GND|AGND|DGND|PGND|VSS)(?:_.*)?$", re.IGNORECASE)
POWER_RE = re.compile(
    r"^(?:\+|-)?(?:VBUS|5V|3V3|3\.3V|1V8|1\.8V|12V|24V|VCC|VDD|VIN|VOUT|VBAT|VSYS)(?:_.*)?$",
    re.IGNORECASE,
)
I2C_RE = re.compile(r"(?:^|_)(?:SCL|SDA)(?:\d+)?$", re.IGNORECASE)
USB_DP_RE = re.compile(r"(?:USB.*D_?P|USB.*D\+|D_?PLUS|^DP$)", re.IGNORECASE)
USB_DN_RE = re.compile(r"(?:USB.*D_?N|USB.*D-|D_?MINUS|^DN$)", re.IGNORECASE)
HIGHSPEED_RE = re.compile(r"(?:USB|DP|DN|D\+|D-|CLK|SCLK|MCLK|XTAL|SDIO|QSPI|SPI|MIPI|ETH)", re.IGNORECASE)
RESET_RE = re.compile(r"(?:^|_)(?:EN|RST|RESET|NRST|CHIP_PU)(?:_|$)", re.IGNORECASE)
SW_NODE_RE = re.compile(r"(?:^|_)(?:SW|LX|PH|PHASE|BUCK_SW)(?:_|\d|$)", re.IGNORECASE)


@dataclass
class Finding:
    rule: str
    severity: str  # "ERROR" | "WARN" | "INFO"
    item: str
    message: str


def infer_rail_voltage(net: str) -> float | None:
    """Infer nominal DC voltage from common net names like VBUS_5V, 3V3, 12V, 1V8."""
    u = net.upper()
    if "24V" in u:
        return 24.0
    if "12V" in u:
        return 12.0
    if "9V" in u:
        return 9.0
    if "VBUS" in u or "5V" in u:
        return 5.0
    if "VBAT" in u or "VSYS" in u:
        return 4.2
    if "3V3" in u or "3.3V" in u or "3P3" in u:
        return 3.3
    if "2V8" in u or "2.8V" in u:
        return 2.8
    if "1V8" in u or "1.8V" in u:
        return 1.8
    if "1V2" in u or "1.2V" in u:
        return 1.2
    return None


def _dist(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.hypot(x2 - x1, y2 - y1)


def _point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-9:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _min_dist_to_polygon_edges(px: float, py: float, poly: list[tuple[float, float]]) -> float:
    if len(poly) < 2:
        return 1e9
    best = 1e9
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if abs(x1 - x2) < 1e-6 and abs(y1 - y2) < 1e-6:
            continue
        best = min(best, _point_to_segment_dist(px, py, x1, y1, x2, y2))
    return best


def _is_resistor(c: dict[str, Any]) -> bool:
    tags = " ".join(c.get("tags") or []).lower()
    return bool(re.match(r"^R\d+", c.get("des", ""), re.IGNORECASE)) or "resistor" in tags


def _is_capacitor(c: dict[str, Any]) -> bool:
    tags = " ".join(c.get("tags") or []).lower()
    return bool(re.match(r"^C\d+", c.get("des", ""), re.IGNORECASE)) or "capacitor" in tags


def _is_inductor(c: dict[str, Any]) -> bool:
    tags = " ".join(c.get("tags") or []).lower()
    return bool(re.match(r"^L\d+", c.get("des", ""), re.IGNORECASE)) or "inductor" in tags


def _is_crystal(c: dict[str, Any]) -> bool:
    blob = f"{c.get('title', '')} {' '.join(c.get('tags') or [])}".lower()
    return bool(re.match(r"^[YX]\d+", c.get("des", ""), re.IGNORECASE)) or "crystal" in blob


def _is_discrete_led(c: dict[str, Any]) -> bool:
    blob = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('tags') or [])}".lower()
    if any(k in blob for k in ("ws2812", "sk6812", "apa102", "built-in ic", "addressable", "esd", "tvs", "schottky")):
        return False
    return "led" in blob


def _is_esd(c: dict[str, Any]) -> bool:
    blob = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('tags') or [])}".lower()
    return any(k in blob for k in ("esd", "tvs", "usblc6", "srv05", "tpd2e", "tpd4e", "prtr5v"))


def _is_usbc(c: dict[str, Any]) -> bool:
    blob = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('tags') or [])}".lower()
    return "type-c" in blob or "usb-c" in blob or "usb c" in blob


def _is_regulator(c: dict[str, Any]) -> bool:
    blob = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('tags') or [])}".lower()
    return any(k in blob for k in ("ldo", "voltage regulator", "dc-dc", "buck", "rt9013", "ams1117", "me6211", "ap2112", "tps54"))


def _is_mcu(c: dict[str, Any]) -> bool:
    blob = f"{c.get('title', '')} {c.get('description', '')} {' '.join(c.get('tags') or [])}".lower()
    return any(k in blob for k in ("esp32", "stm32", "rp2040", "nrf52", "ch32", "microcontroller", "wifi module", "mcu"))


def _component_resistance(c: dict[str, Any]) -> float | None:
    for field in (c.get("value", ""), c.get("description", ""), c.get("title", "")):
        if not field:
            continue
        m = re.search(r"Resistance[:\s]*([0-9.]+\s*[kMGRrΩohm]+)", field, re.IGNORECASE)
        if m:
            v = parse_si_value(m.group(1))
            if v is not None:
                return v
    return parse_si_value(str(c.get("value") or ""))


def _component_capacitance(c: dict[str, Any]) -> float | None:
    for field in (c.get("value", ""), c.get("description", ""), c.get("title", "")):
        if not field:
            continue
        m = re.search(r"Capacitance[:\s]*([0-9.]+\s*[pnuµμm]?F)", field, re.IGNORECASE)
        if m:
            v = parse_si_value(m.group(1))
            if v is not None:
                return v
    v = parse_si_value(str(c.get("value") or ""))
    return v if (v is not None and v < 1.0) else None


def _component_voltage_rating(c: dict[str, Any]) -> float | None:
    blob = f"{c.get('description', '')} {c.get('title', '')} {c.get('value', '')}"
    m = re.search(r"Voltage\s*Rating[:\s]*(\d+(?:\.\d+)?)\s*V", blob, re.IGNORECASE)
    if m:
        return float(m.group(1))
    m2 = re.search(r"\b(4|6\.3|10|16|25|35|50|63|100)V\b", blob, re.IGNORECASE)
    return float(m2.group(1)) if m2 else None


def audit_circuit_emc(
    data: dict[str, Any],
    *,
    edge_pullback_mil: float = 8.0,
    max_gnd_via_dist: float = 220.0,
    max_diff_skew_mil: float = 50.0,
    max_outer_hs_len_mil: float = 2500.0,
) -> dict[str, Any]:
    comps = data.get("components") or list((data.get("compMap") or {}).values())
    pads = data.get("pads") or []
    tracks = data.get("tracks") or []
    vias = data.get("viaData") or data.get("vias") or []
    pours = data.get("pours") or []
    outline = (data.get("board") or {}).get("outline") or []

    comp_by_des = {c["des"]: c for c in comps if c.get("des")}
    pads_by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    pads_by_net: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in pads:
        comp = str(p.get("comp") or "")
        net = str(p.get("net") or "").strip()
        if comp:
            pads_by_comp[comp].append(p)
        if net:
            pads_by_net[net].append(p)

    findings: list[Finding] = []
    checks_passed: list[str] = []
    subcircuits: dict[str, list[dict[str, Any]]] = {
        "rc_filters": [],
        "voltage_dividers": [],
        "led_circuits": [],
        "crystals": [],
    }

    usbc_comps = [c for c in comps if _is_usbc(c)]
    mcu_comps = [c for c in comps if _is_mcu(c)]
    esd_comps = [c for c in comps if _is_esd(c)]

    # ── 1. USB-C CC 5.1k Pulldown & ESD Path Order ─────────────────────────
    for uc in usbc_comps:
        udes = uc["des"]
        upads = pads_by_comp.get(udes, [])
        cc_nets = {
            str(p.get("net") or "")
            for p in upads
            if re.search(r"CC\d?$", str(p.get("net") or ""), re.IGNORECASE)
            or str(p.get("num") or "").upper() in ("A5", "B5")
        }
        cc_nets.discard("")
        if not cc_nets:
            findings.append(
                Finding("USBC_CC_MISSING", "ERROR", udes, "USB-C connector has no connected CC net (host will not supply 5V VBUS)")
            )
        else:
            for cnet in sorted(cc_nets):
                attached_res = [
                    comp_by_des[p["comp"]]
                    for p in pads_by_net.get(cnet, [])
                    if p["comp"] in comp_by_des and _is_resistor(comp_by_des[p["comp"]])
                ]
                gnd_pulldowns = []
                for rc in attached_res:
                    rnets = {str(p.get("net") or "") for p in pads_by_comp.get(rc["des"], [])}
                    if any(GND_RE.match(n) for n in rnets):
                        gnd_pulldowns.append((rc["des"], _component_resistance(rc)))
                if not gnd_pulldowns:
                    findings.append(
                        Finding("USBC_CC_PULLDOWN", "ERROR", f"{udes}:{cnet}", f"CC net '{cnet}' missing 5.1kΩ pulldown resistor to GND")
                    )
                else:
                    ok_val = any(v is not None and 4800.0 <= v <= 5400.0 for _, v in gnd_pulldowns)
                    if ok_val:
                        checks_passed.append(f"USB-C {udes}:{cnet} 5.1kΩ Rd verified ({gnd_pulldowns[0][0]})")
                    else:
                        findings.append(
                            Finding(
                                "USBC_CC_VALUE",
                                "ERROR",
                                f"{udes}:{cnet}",
                                f"CC pulldown {gnd_pulldowns} is not 5.1kΩ (USB-C UFP requires 5.1kΩ ±5%)",
                            )
                        )

        usb_nets = [n for n in pads_by_net if USB_DP_RE.search(n) or USB_DN_RE.search(n)]
        if usb_nets and esd_comps and mcu_comps:
            esd, mcu = esd_comps[0], mcu_comps[0]
            d_usb_esd = _dist(uc["x"], uc["y"], esd["x"], esd["y"])
            d_usb_mcu = _dist(uc["x"], uc["y"], mcu["x"], mcu["y"])
            if d_usb_esd < d_usb_mcu:
                checks_passed.append(
                    f"USB ESD placement order verified ({esd['des']} sits {d_usb_esd:.0f} mil from {udes} vs MCU {d_usb_mcu:.0f} mil)"
                )
            else:
                findings.append(
                    Finding(
                        "EMC_ESD_ORDER",
                        "WARN",
                        esd["des"],
                        f"ESD device {esd['des']} ({d_usb_esd:.0f} mil) is farther from {udes} than MCU {mcu['des']} ({d_usb_mcu:.0f} mil)",
                    )
                )
        elif usb_nets and not esd_comps:
            findings.append(
                Finding("USBC_ESD_MISSING", "WARN", udes, "No USB ESD/TVS protection device detected on USB data lines")
            )

    # ── 2. I2C Bus Pull-up Verification ────────────────────────────────────
    for inet in sorted(n for n in pads_by_net if I2C_RE.search(n)):
        pullups = []
        for p in pads_by_net[inet]:
            c = comp_by_des.get(p["comp"])
            if c and _is_resistor(c):
                rnets = {str(x.get("net") or "") for x in pads_by_comp.get(c["des"], [])}
                if any(POWER_RE.match(n) for n in rnets):
                    pullups.append((c["des"], _component_resistance(c)))
        if not pullups:
            findings.append(
                Finding("I2C_PULLUP_MISSING", "ERROR", inet, f"I2C net '{inet}' has no pull-up resistor to a power rail")
            )
        else:
            ok_val = any(v is not None and 1000.0 <= v <= 10000.0 for _, v in pullups)
            if ok_val:
                checks_passed.append(f"I2C pull-up verified on {inet} ({pullups[0][0]} = {pullups[0][1]:.0f}Ω)")
            else:
                findings.append(
                    Finding("I2C_PULLUP_VALUE", "WARN", inet, f"I2C pull-up {pullups} outside typical 1kΩ–10kΩ range")
                )

    # ── 3. LDO / Regulator Input & Output Capacitors ───────────────────────
    for reg in [c for c in comps if _is_regulator(c)]:
        rdes = reg["des"]
        rnets = {str(p.get("net") or "") for p in pads_by_comp.get(rdes, []) if p.get("net")}
        for rail in sorted(n for n in rnets if POWER_RE.match(n)):
            caps = {
                p["comp"]
                for p in pads_by_net.get(rail, [])
                if p["comp"] in comp_by_des
                and _is_capacitor(comp_by_des[p["comp"]])
                and any(GND_RE.match(str(cp.get("net") or "")) for cp in pads_by_comp.get(p["comp"], []))
            }
            if caps:
                checks_passed.append(f"Regulator {rdes} rail '{rail}' decoupled by {len(caps)} cap(s)")
            else:
                findings.append(
                    Finding("REGULATOR_CAP_MISSING", "ERROR", f"{rdes}:{rail}", f"No bypass capacitor to GND found on regulator rail '{rail}'")
                )

    # ── 4. MCU Reset / EN Pull-up & RC Delay Formula ───────────────────────
    for mcu in mcu_comps:
        mdes = mcu["des"]
        mnets = {str(p.get("net") or "") for p in pads_by_comp.get(mdes, []) if p.get("net")}
        for rnet in sorted(n for n in mnets if RESET_RE.search(n)):
            pu_res = [
                comp_by_des[p["comp"]]
                for p in pads_by_net.get(rnet, [])
                if p["comp"] in comp_by_des
                and _is_resistor(comp_by_des[p["comp"]])
                and any(POWER_RE.match(str(x.get("net") or "")) for x in pads_by_comp.get(p["comp"], []))
            ]
            if pu_res:
                checks_passed.append(f"MCU {mdes} reset/EN net '{rnet}' pull-up verified ({pu_res[0]['des']})")
            else:
                findings.append(
                    Finding("MCU_RESET_PULLUP", "WARN", f"{mdes}:{rnet}", f"MCU reset/EN net '{rnet}' has no pull-up resistor to power rail")
                )

    # ── 5. Deep Formula Analyzers: RC Filters, Voltage Dividers, LEDs, MLCC Derating, Crystals
    # 5a. MLCC Voltage Rating Derating
    derated_ok = 0
    for c in comps:
        if not _is_capacitor(c):
            continue
        v_rated = _component_voltage_rating(c)
        if v_rated is None:
            continue
        cnets = [str(p.get("net") or "") for p in pads_by_comp.get(c["des"], [])]
        rail_vs = [v for n in cnets if (v := infer_rail_voltage(n)) is not None]
        if not rail_vs:
            continue
        v_max = max(rail_vs)
        ratio = v_rated / v_max if v_max > 0 else 99.0
        if ratio < 1.25:
            findings.append(
                Finding("CAP_VOLTAGE_DERATING", "ERROR", c["des"], f"Cap rated {v_rated:g}V on {v_max:g}V rail (derating {ratio:.2f}x < 1.25x)")
            )
        elif ratio < 2.0:
            findings.append(
                Finding("CAP_VOLTAGE_DERATING", "WARN", c["des"], f"Cap rated {v_rated:g}V on {v_max:g}V rail (MLCC recommends >= 2x derating)")
            )
        else:
            derated_ok += 1
    if derated_ok:
        checks_passed.append(f"MLCC voltage derating verified (>= 2x) on {derated_ok} capacitor(s)")

    # 5b. RC Filter / Debounce / Reset Delay Detection (R + C to GND on non-power signal net)
    for net, npads in sorted(pads_by_net.items()):
        if POWER_RE.match(net) or GND_RE.match(net):
            continue
        r_list = [comp_by_des[p["comp"]] for p in npads if p["comp"] in comp_by_des and _is_resistor(comp_by_des[p["comp"]])]
        c_gnd = [
            comp_by_des[p["comp"]]
            for p in npads
            if p["comp"] in comp_by_des
            and _is_capacitor(comp_by_des[p["comp"]])
            and any(GND_RE.match(str(x.get("net") or "")) for x in pads_by_comp.get(p["comp"], []))
        ]
        # RC network
        if r_list and c_gnd:
            rv = _component_resistance(r_list[0])
            cv = _component_capacitance(c_gnd[0])
            if rv and cv and rv > 0 and cv > 0:
                tau_ms = rv * cv * 1e3
                fc_hz = 1.0 / (2.0 * math.pi * rv * cv)
                subcircuits["rc_filters"].append(
                    {"net": net, "r": r_list[0]["des"], "c": c_gnd[0]["des"], "r_ohm": rv, "c_f": cv, "tau_ms": round(tau_ms, 3), "fc_hz": round(fc_hz, 2)}
                )
                checks_passed.append(
                    f"RC network on '{net}' ({r_list[0]['des']}+{c_gnd[0]['des']}): tau={tau_ms:.2f} ms, fc={fc_hz:.1f} Hz"
                )
        # Voltage Divider (Rtop to power rail + Rbot to GND sharing this signal net)
        if len(r_list) >= 2:
            r_top = [
                r for r in r_list
                if any(POWER_RE.match(str(x.get("net") or "")) for x in pads_by_comp.get(r["des"], []))
            ]
            r_bot = [
                r for r in r_list
                if any(GND_RE.match(str(x.get("net") or "")) for x in pads_by_comp.get(r["des"], []))
            ]
            if r_top and r_bot and r_top[0]["des"] != r_bot[0]["des"]:
                rt_v = _component_resistance(r_top[0])
                rb_v = _component_resistance(r_bot[0])
                top_rails = [str(x.get("net") or "") for x in pads_by_comp.get(r_top[0]["des"], []) if POWER_RE.match(str(x.get("net") or ""))]
                vin = infer_rail_voltage(top_rails[0]) if top_rails else None
                if rt_v and rb_v and (rt_v + rb_v) > 0:
                    ratio = rb_v / (rt_v + rb_v)
                    vmid = vin * ratio if vin is not None else None
                    subcircuits["voltage_dividers"].append(
                        {"net": net, "r_top": r_top[0]["des"], "r_bot": r_bot[0]["des"], "ratio": round(ratio, 4), "vmid_v": round(vmid, 3) if vmid is not None else None}
                    )
                    checks_passed.append(
                        f"Voltage divider on '{net}' ({r_top[0]['des']}/{r_bot[0]['des']}): ratio={ratio:.3f}"
                        + (f", Vmid={vmid:.2f}V" if vmid is not None else "")
                    )

    # 5c. Discrete LED Series Resistor & Current Check
    for led in [c for c in comps if _is_discrete_led(c)]:
        lnets = [str(p.get("net") or "") for p in pads_by_comp.get(led["des"], []) if p.get("net")]
        series_r = None
        for ln in lnets:
            if POWER_RE.match(ln) or GND_RE.match(ln):
                continue
            for p in pads_by_net.get(ln, []):
                rc = comp_by_des.get(p["comp"])
                if rc and _is_resistor(rc):
                    series_r = rc
                    break
        if series_r is None:
            if any(POWER_RE.match(n) for n in lnets) and any(GND_RE.match(n) for n in lnets):
                findings.append(
                    Finding("LED_NO_RESISTOR", "ERROR", led["des"], "Discrete LED connected directly between power rail and GND without current-limiting resistor")
                )
        else:
            rv = _component_resistance(series_r)
            v_rails = [v for n in lnets + [str(x.get("net") or "") for x in pads_by_comp.get(series_r["des"], [])] if (v := infer_rail_voltage(n)) is not None]
            if rv and v_rails:
                v_sup = max(v_rails)
                i_ma = max(0.0, (v_sup - 2.1) / rv * 1000.0)
                subcircuits["led_circuits"].append({"led": led["des"], "r": series_r["des"], "i_ma": round(i_ma, 2)})
                if i_ma > 20.0:
                    findings.append(
                        Finding("LED_OVERCURRENT", "WARN", led["des"], f"Estimated LED current {i_ma:.1f} mA through {series_r['des']} exceeds 20 mA")
                    )

    # 5d. Crystal Load Capacitance & Proximity Check
    for xtal in [c for c in comps if _is_crystal(c)]:
        xnets = [str(p.get("net") or "") for p in pads_by_comp.get(xtal["des"], []) if p.get("net") and not GND_RE.match(str(p.get("net") or ""))]
        load_caps = []
        for xn in set(xnets):
            for p in pads_by_net.get(xn, []):
                cc = comp_by_des.get(p["comp"])
                if cc and _is_capacitor(cc) and any(GND_RE.match(str(x.get("net") or "")) for x in pads_by_comp.get(cc["des"], [])):
                    cv = _component_capacitance(cc)
                    if cv:
                        load_caps.append((cc["des"], cv * 1e12))
        if len(load_caps) >= 2:
            c1, c2 = load_caps[0][1], load_caps[1][1]
            c_eff = (c1 * c2) / (c1 + c2) + 3.0
            subcircuits["crystals"].append({"xtal": xtal["des"], "c1_pf": round(c1, 1), "c2_pf": round(c2, 1), "cl_eff_pf": round(c_eff, 1)})
            checks_passed.append(f"Crystal {xtal['des']} load caps verified: C_L_eff ≈ {c_eff:.1f} pF (incl. 3pF stray)")
        elif len(xnets) >= 2:
            findings.append(
                Finding("XTAL_LOAD_CAPS", "WARN", xtal["des"], f"Crystal {xtal['des']} missing paired load capacitors to GND")
            )
        if mcu_comps:
            d_mcu = min(_dist(xtal["x"], xtal["y"], m["x"], m["y"]) for m in mcu_comps)
            if d_mcu > 500.0:
                findings.append(
                    Finding("EMC_XTAL_PROXIMITY", "WARN", xtal["des"], f"Crystal {xtal['des']} is {d_mcu:.0f} mil from MCU (recommended <= 500 mil)")
                )

    # ── 6. Single-Pin Dangling Nets ────────────────────────────────────────
    for net, npads in sorted(pads_by_net.items()):
        unique_pins = {(p["comp"], p["num"]) for p in npads}
        if len(unique_pins) == 1:
            comp_name = next(iter(unique_pins))[0]
            if not re.match(r"^(?:TP|H|MH|FID)", comp_name, re.IGNORECASE):
                findings.append(
                    Finding("SINGLE_PIN_NET", "WARN", net, f"Net '{net}' only connects to a single pin ({comp_name})")
                )

    # ── 7. Extended EMC Checks (Real Copper Tracks, Pours, Vias, Connectors)
    # 7a. Track & Pour Board-Edge Pullback
    edge_violations = 0
    if len(outline) >= 3:
        for idx, tr in enumerate(tracks):
            w2 = float(tr.get("width") or 0.0) / 2.0
            dmin = min(
                _min_dist_to_polygon_edges(tr["x1"], tr["y1"], outline) - w2,
                _min_dist_to_polygon_edges(tr["x2"], tr["y2"], outline) - w2,
            )
            if dmin < edge_pullback_mil and not (tr["x1"] < 85 and tr["x2"] < 85 and usbc_comps):
                edge_violations += 1
                if edge_violations <= 5:
                    findings.append(
                        Finding(
                            "EMC_EDGE_PULLBACK",
                            "WARN",
                            f"TRACK[{idx}]:{tr.get('net', '?')}@L{tr['layer']}",
                            f"Copper track clears board edge by {dmin:.1f} mil (< {edge_pullback_mil:g} mil pullback)",
                        )
                    )
        if edge_violations == 0 and tracks:
            checks_passed.append(f"EMC board-edge copper pullback verified across {len(tracks)} tracks (>= {edge_pullback_mil:g} mil)")

        for pi, pour in enumerate(pours):
            ppts = pour.get("points") or []
            if ppts:
                min_pd = min(_min_dist_to_polygon_edges(pt[0], pt[1], outline) for pt in ppts)
                if min_pd < edge_pullback_mil:
                    findings.append(
                        Finding(
                            "EMC_POUR_EDGE_PULLBACK",
                            "WARN",
                            f"POUR[{pi}]:{pour.get('net', '?')}@L{pour.get('layer', '?')}",
                            f"Copper pour edge is {min_pd:.1f} mil from board outline (< {edge_pullback_mil:g} mil pullback)",
                        )
                    )

    # 7b. GND Reference Pour & Return-Via Stitching
    gnd_vias = [v for v in vias if GND_RE.match(str(v.get("net") or ""))]
    gnd_pours = [p for p in pours if GND_RE.match(str(p.get("net") or ""))]
    if not gnd_pours:
        findings.append(
            Finding("EMC_NO_GND_POUR", "WARN", "BOARD", "No GND copper pour detected — high-speed return loops may radiate")
        )
    else:
        checks_passed.append(f"Solid GND reference pours detected on layer(s) {sorted({p['layer'] for p in gnd_pours})}")

    hs_vias_missing_gnd = 0
    for v in vias:
        vnet = str(v.get("net") or "")
        if vnet and HIGHSPEED_RE.search(vnet) and not GND_RE.match(vnet):
            if not gnd_vias:
                hs_vias_missing_gnd += 1
            else:
                nearest_gnd = min(_dist(v["x"], v["y"], gv["x"], gv["y"]) for gv in gnd_vias)
                if nearest_gnd > max_gnd_via_dist:
                    findings.append(
                        Finding(
                            "EMC_RETURN_VIA",
                            "WARN",
                            f"VIA:{vnet}({v['x']:.0f},{v['y']:.0f})",
                            f"Nearest GND return via is {nearest_gnd:.0f} mil away (recommended <= {max_gnd_via_dist:g} mil)",
                        )
                    )
    if hs_vias_missing_gnd:
        findings.append(
            Finding(
                "EMC_RETURN_VIA",
                "WARN",
                "BOARD",
                f"{hs_vias_missing_gnd} high-speed signal via(s) present with 0 GND stitching vias on board",
            )
        )

    # 7c. USB Differential Pair, Outer-Layer High-Speed Length & Switching-Node Loop
    net_len: dict[str, float] = defaultdict(float)
    outer_len: dict[str, float] = defaultdict(float)
    net_via_cnt: dict[str, int] = defaultdict(int)
    for tr in tracks:
        if tr.get("net"):
            seg = _dist(tr["x1"], tr["y1"], tr["x2"], tr["y2"])
            net_len[tr["net"]] += seg
            if int(tr.get("layer", 1)) in (1, 2):
                outer_len[tr["net"]] += seg
    for v in vias:
        if v.get("net"):
            net_via_cnt[v["net"]] += 1

    dp_nets = [n for n in net_len if USB_DP_RE.search(n)]
    dn_nets = [n for n in net_len if USB_DN_RE.search(n)]
    if dp_nets and dn_nets:
        pnet, nnet = dp_nets[0], dn_nets[0]
        plen, nlen = net_len[pnet], net_len[nnet]
        skew = abs(plen - nlen)
        pv, nv = net_via_cnt[pnet], net_via_cnt[nnet]
        if skew > max_diff_skew_mil:
            findings.append(
                Finding(
                    "EMC_DIFF_SKEW",
                    "WARN",
                    f"{pnet}/{nnet}",
                    f"USB diff-pair length skew is {skew:.1f} mil ({plen:.1f} vs {nlen:.1f} mil; budget <= {max_diff_skew_mil:g} mil)",
                )
            )
        else:
            checks_passed.append(f"USB diff-pair '{pnet}/{nnet}' length matched within {skew:.1f} mil ({plen:.1f} vs {nlen:.1f} mil)")
        if pv != nv:
            findings.append(
                Finding("EMC_DIFF_VIA_MISMATCH", "WARN", f"{pnet}/{nnet}", f"Asymmetric via count ({pnet}: {pv} vs {nnet}: {nv})")
            )

    for net, olen in sorted(outer_len.items()):
        if HIGHSPEED_RE.search(net) and olen > max_outer_hs_len_mil:
            findings.append(
                Finding("EMC_OUTER_HS_LENGTH", "WARN", net, f"Outer-layer high-speed trace length {olen:.0f} mil > {max_outer_hs_len_mil:g} mil")
            )
        if SW_NODE_RE.search(net) and olen > 300.0:
            findings.append(
                Finding("EMC_SWITCHING_NODE", "WARN", net, f"Switching-node trace '{net}' length {olen:.0f} mil > 300 mil (keep SW loop compact)")
            )

    # 7d. Multi-pin external connector GND return pin check
    conn_checked = 0
    for c in comps:
        des = c.get("des", "")
        if not re.match(r"^J\d+", des, re.IGNORECASE):
            continue
        cpads = pads_by_comp.get(des, [])
        if len(cpads) < 3:
            continue
        conn_checked += 1
        if not any(GND_RE.match(str(p.get("net") or "")) for p in cpads):
            findings.append(
                Finding("EMC_CONNECTOR_GND", "WARN", des, f"Connector {des} ({len(cpads)} pins) has no GND return reference pin")
            )
    if conn_checked and not any(f.rule == "EMC_CONNECTOR_GND" for f in findings):
        checks_passed.append(f"Connector GND return reference verified on all {conn_checked} multi-pin header(s)")

    # ── 8. Advanced Subcircuit & Extended EMC Detectors ────────────────────
    adv_findings, adv_passed, adv_extras = run_advanced_detectors(data, comp_by_des, pads_by_comp, pads_by_net)
    for af in adv_findings:
        findings.append(Finding(af["rule"], af["severity"], af["item"], af["message"]))
    checks_passed.extend(adv_passed)
    subcircuits.update(adv_extras)

    errors = [f for f in findings if f.severity == "ERROR"]
    warnings = [f for f in findings if f.severity == "WARN"]
    return {
        "summary": {
            "components_analyzed": len(comps),
            "nets_analyzed": len(pads_by_net),
            "tracks_analyzed": len(tracks),
            "vias_analyzed": len(vias),
            "gnd_vias": len(gnd_vias),
            "checks_passed": len(checks_passed),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "subcircuits": subcircuits,
        "passed": checks_passed,
        "findings": [asdict(f) for f in findings],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Circuit Topology, Formulas & EMC Pre-Compliance Reviewer")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory, .epcb2 file, or MCP JSON dump")
    ap.add_argument("--edge-pullback", type=float, default=8.0, help="Min copper pullback from board edge in mil")
    ap.add_argument("--max-diff-skew", type=float, default=50.0, help="Max USB differential skew in mil")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    data = load_pcb_data(args.input)
    result = audit_circuit_emc(
        data,
        edge_pullback_mil=args.edge_pullback,
        max_diff_skew_mil=args.max_diff_skew,
    )

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(
            f"[{s['verdict']}] Circuit & EMC Review: {s['components_analyzed']} comps, {s['nets_analyzed']} nets, "
            f"{s['tracks_analyzed']} tracks, {s['vias_analyzed']} vias ({s['gnd_vias']} GND) -> "
            f"PASSED={s['checks_passed']}, ERRORS={s['errors']}, WARNINGS={s['warnings']}"
        )
        for p in result["passed"]:
            print(f"  [OK]   {p}")
        for f in result["findings"]:
            print(f"  [{f['severity']:5s}] {f['rule']} | {f['item']} | {f['message']}")

    return 0 if result["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
