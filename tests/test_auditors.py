"""Full unit test suite for easyeda-pro-gemini v2.0.0 original engineering engines."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load(name: str, rel_path: str):
    path = ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


silk_mod = _load("audit_silkscreen", "skills/easyeda-silkscreen-guard/scripts/audit_silkscreen.py")
route_mod = _load("audit_routing_dfm", "skills/easyeda-routing-dfm/scripts/audit_routing_dfm.py")
bom_mod = _load("audit_bom_jlcpcb", "skills/easyeda-jlcpcb-bom/scripts/audit_bom_jlcpcb.py")
circuit_mod = _load("audit_circuit_emc", "skills/easyeda-circuit-review/scripts/audit_circuit_emc.py")
thermal_mod = _load("audit_thermal_power", "skills/easyeda-thermal-power/scripts/audit_thermal_power.py")
gerber_mod = _load("audit_gerbers", "skills/easyeda-gerber-verify/scripts/audit_gerbers.py")
cross_mod = _load("audit_cross_diff", "skills/easyeda-cross-diff/scripts/audit_cross_diff.py")
spice_mod = _load("generate_spice", "skills/easyeda-spice-datasheets/scripts/generate_spice.py")
ds_mod = _load("datasheet_cache", "skills/easyeda-spice-datasheets/scripts/datasheet_cache.py")
whatif_mod = _load("what_if", "skills/easyeda-spice-datasheets/scripts/what_if.py")


class SilkscreenGuardTests(unittest.TestCase):
    def test_clean_silkscreen_passes(self) -> None:
        dump = {
            "pads": [
                {"comp": "R1", "num": "1", "layer": 1, "x": 200, "y": 200, "rot": 0, "pad": ["RECT", 32, 36, 0]},
                {"comp": "J1", "num": "1", "layer": 12, "x": 500, "y": 500, "rot": 0, "pad": ["ELLIPSE", 63, 63]},
            ],
            "viaData": [{"x": 800, "y": 800, "d": 24, "hd": 12}],
            "attrData": [
                {"id": "a1", "parentDes": "R1", "layer": 3, "x": 200, "y": 280, "val": "R1", "fontSize": 30, "lineWidth": 6, "align": 5, "rot": 0},
            ],
            "strData": [
                {"id": "s1", "layer": 3, "x": 500, "y": 600, "text": "UART0", "fontSize": 30, "lineWidth": 6, "align": 5, "rot": 0},
                {"id": "s2", "layer": 4, "x": 200, "y": 200, "text": "REV1", "fontSize": 30, "lineWidth": 6, "align": 5, "rot": 0},
            ],
        }
        res = silk_mod.audit_silkscreen(dump, board_w=1000, board_h=1000)
        self.assertEqual(res["summary"]["verdict"], "PASS")
        self.assertEqual(res["summary"]["errors"], 0)

    def test_detects_collisions_and_solves_clean_positions(self) -> None:
        dump = {
            "pads": [
                {"comp": "C1", "num": "1", "layer": 1, "x": 200, "y": 200, "rot": 0, "pad": ["RECT", 32, 36, 0]},
                {"comp": "U1", "num": "1", "layer": 1, "x": 800, "y": 500, "rot": 0, "pad": ["RECT", 60, 60, 0]},
            ],
            "viaData": [{"x": 200, "y": 265, "d": 24, "hd": 12}],
            "attrData": [
                {"id": "a_c1", "parentDes": "C1", "layer": 3, "x": 200, "y": 205, "val": "C1", "fontSize": 45, "lineWidth": 6, "align": 5, "rot": 0},
                {"id": "a_u1", "parentDes": "U1", "layer": 3, "x": 995, "y": 500, "val": "U1", "fontSize": 45, "lineWidth": 6, "align": 5, "rot": 0},
            ],
            "strData": [],
        }
        res = silk_mod.audit_silkscreen(dump, board_w=1000, board_h=1000, suggest_fix=True)
        self.assertEqual(res["summary"]["verdict"], "FAIL")
        for attr in dump["attrData"]:
            fix = res["suggested_fixes"][attr["parentDes"]]
            attr.update(
                x=fix["x"], y=fix["y"], rot=fix["rotation"],
                fontSize=fix["fontSize"], lineWidth=fix["lineWidth"], align=fix["alignMode"],
            )
        res_after = silk_mod.audit_silkscreen(dump, board_w=1000, board_h=1000)
        self.assertEqual(res_after["summary"]["verdict"], "PASS")


class RoutingDfmTests(unittest.TestCase):
    def test_catches_routing_and_keepout_violations(self) -> None:
        dump = {
            "tracks": [
                {"net": "VBUS", "layer": 1, "width": 6, "x1": 100, "y1": 100, "x2": 300, "y2": 100},
                {"net": "VBUS", "layer": 1, "width": 6, "x1": 300, "y1": 100, "x2": 200, "y2": 130},
                {"net": "USB_DP", "layer": 1, "width": 8, "x1": 100, "y1": 400, "x2": 300, "y2": 400},
                {"net": "USB_DP", "layer": 1, "width": 8, "x1": 300, "y1": 400, "x2": 300, "y2": 500},
                {"net": "USB_DN", "layer": 1, "width": 8, "x1": 100, "y1": 420, "x2": 200, "y2": 420},
            ],
            "viaData": [{"x": 950, "y": 500, "d": 24}],
            "pours": [{"net": "GND", "layer": 2, "minX": 10, "maxX": 960, "minY": 10, "maxY": 990}],
            "pads": [
                {"comp": "U1", "num": "1", "layer": 1, "x": 100, "y": 100, "net": "3V3"},
                {"comp": "C9", "num": "1", "layer": 1, "x": 700, "y": 700, "net": "3V3"},
                {"comp": "C9", "num": "2", "layer": 1, "x": 700, "y": 750, "net": "GND"},
            ],
        }
        res = route_mod.audit_routing_dfm(dump, layers=2, keepouts=[route_mod.BBox(900, 1000, 0, 1000)])
        rules = {f["rule"] for f in res["findings"]}
        self.assertEqual(res["summary"]["verdict"], "FAIL")
        for expected in ("POWER_TRACE_WIDTH", "ACUTE_BEND", "HIGHSPEED_90DEG", "DIFF_PAIR_SKEW", "KEEPOUT_COPPER", "DECOUPLING_DISTANCE"):
            self.assertIn(expected, rules)


class BomAuditTests(unittest.TestCase):
    def test_basic_vs_extended_cost_and_errors(self) -> None:
        dump = {
            "components": [
                {"des": "C1", "layer": 1, "supplierId": "C14663", "jlcpcbClass": "Basic Part", "addIntoBom": True},
                {"des": "U1", "layer": 1, "supplierId": "C2913206", "jlcpcbClass": "Extended Part", "addIntoBom": True},
            ]
        }
        res = bom_mod.audit_bom(dump)
        self.assertEqual(res["summary"]["verdict"], "PASS")
        self.assertEqual(res["summary"]["basic_parts"], 1)
        self.assertEqual(res["summary"]["extended_parts"], 1)
        self.assertEqual(res["summary"]["est_extended_fee_usd"], 3)


class CircuitEmcFormulaTests(unittest.TestCase):
    def test_rc_divider_derating_and_xtal_formulas(self) -> None:
        dump = {
            "board": {"outline": [(0, 0), (1000, 0), (1000, 1000), (0, 1000)]},
            "components": [
                {"des": "R1", "tags": ["Resistors"], "value": "10kΩ", "x": 200, "y": 200},
                {"des": "R2", "tags": ["Resistors"], "value": "10kΩ", "x": 250, "y": 200},
                {"des": "C1", "tags": ["Capacitors"], "value": "1uF", "description": "Voltage Rating:50V", "x": 220, "y": 220},
                {"des": "C_BAD", "tags": ["Capacitors"], "value": "10uF", "description": "Voltage Rating:6.3V", "x": 300, "y": 300},
                {"des": "D1", "title": "Green LED", "tags": ["LEDs"], "x": 400, "y": 400},
                {"des": "Y1", "title": "16MHz Crystal", "tags": ["Crystals"], "x": 500, "y": 500},
                {"des": "C2", "tags": ["Capacitors"], "value": "18pF", "x": 520, "y": 500},
                {"des": "C3", "tags": ["Capacitors"], "value": "18pF", "x": 540, "y": 500},
            ],
            "pads": [
                # Divider + RC on MID_NODE (10k + 10k, 1uF -> ratio 0.5, tau 10ms)
                {"comp": "R1", "num": "1", "x": 200, "y": 200, "net": "3V3"},
                {"comp": "R1", "num": "2", "x": 210, "y": 200, "net": "MID_NODE"},
                {"comp": "R2", "num": "1", "x": 250, "y": 200, "net": "MID_NODE"},
                {"comp": "R2", "num": "2", "x": 260, "y": 200, "net": "GND"},
                {"comp": "C1", "num": "1", "x": 220, "y": 220, "net": "MID_NODE"},
                {"comp": "C1", "num": "2", "x": 230, "y": 220, "net": "GND"},
                # Under-rated cap on 12V rail (6.3V < 12V -> ERROR)
                {"comp": "C_BAD", "num": "1", "x": 300, "y": 300, "net": "12V"},
                {"comp": "C_BAD", "num": "2", "x": 310, "y": 300, "net": "GND"},
                # Bare LED across 5V and GND without resistor -> ERROR
                {"comp": "D1", "num": "1", "x": 400, "y": 400, "net": "5V"},
                {"comp": "D1", "num": "2", "x": 410, "y": 400, "net": "GND"},
                # Crystal with 2x 18pF load caps -> CL_eff = 12.0 pF
                {"comp": "Y1", "num": "1", "x": 500, "y": 500, "net": "XTAL_P"},
                {"comp": "Y1", "num": "2", "x": 510, "y": 500, "net": "XTAL_N"},
                {"comp": "C2", "num": "1", "x": 520, "y": 500, "net": "XTAL_P"},
                {"comp": "C2", "num": "2", "x": 520, "y": 520, "net": "GND"},
                {"comp": "C3", "num": "1", "x": 540, "y": 500, "net": "XTAL_N"},
                {"comp": "C3", "num": "2", "x": 540, "y": 520, "net": "GND"},
            ],
        }
        res = circuit_mod.audit_circuit_emc(dump)
        rules = {f["rule"] for f in res["findings"]}
        self.assertIn("CAP_VOLTAGE_DERATING", rules)
        self.assertIn("LED_NO_RESISTOR", rules)
        self.assertEqual(len(res["subcircuits"]["rc_filters"]), 1)
        self.assertAlmostEqual(res["subcircuits"]["rc_filters"][0]["tau_ms"], 10.0, places=1)
        self.assertEqual(len(res["subcircuits"]["voltage_dividers"]), 1)
        self.assertAlmostEqual(res["subcircuits"]["voltage_dividers"][0]["ratio"], 0.5, places=3)
        self.assertEqual(len(res["subcircuits"]["crystals"]), 1)
        self.assertAlmostEqual(res["subcircuits"]["crystals"][0]["cl_eff_pf"], 12.0, places=1)


class ThermalPowerTests(unittest.TestCase):
    def test_ipc2221_and_ldo_thermal_limit(self) -> None:
        dump = {
            "components": [
                {"des": "U3", "title": "RT9013-33GB", "tags": ["LDO Regulators"], "description": "SOT-23-5"},
            ],
            "pads": [
                {"comp": "U3", "num": "1", "x": 100, "y": 100, "net": "VBUS_5V"},
                {"comp": "U3", "num": "5", "x": 120, "y": 100, "net": "3V3"},
            ],
            "tracks": [
                {"net": "3V3", "layer": 1, "width": 15, "x1": 0, "y1": 0, "x2": 100, "y2": 0},
                {"net": "VBUS_5V", "layer": 1, "width": 4, "x1": 0, "y1": 20, "x2": 100, "y2": 20},
            ],
            "viaData": [],
        }
        res = thermal_mod.audit_thermal_power(dump, copper_oz=1.0, load_ma=400.0, ambient_c=25.0)
        rules = {f["rule"] for f in res["findings"]}
        # 400mA * 1.7V = 0.68W * 200 C/W + 25C = 161C -> LDO_THERMAL_OVERLOAD!
        self.assertIn("LDO_THERMAL_OVERLOAD", rules)
        self.assertEqual(res["ldos"][0]["tj_est_c"], 161.0)


class GerberVerifyTests(unittest.TestCase):
    def test_valid_gerber_zip_passes(self) -> None:
        gbr = "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.2000*%\nD10*\nX0Y0D02*\nX50000000Y25000000D01*\nM02*\n"
        drl = "M48\nMETRIC\nT01C0.300\n%\nT01\nX10.0Y10.0\nM30\n"
        with tempfile.TemporaryDirectory() as td:
            zp = Path(td) / "gerbers.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                for fn in ("board.GTL", "board.GBL", "board.GTS", "board.GBS", "board.GTO", "board.GKO"):
                    zf.writestr(fn, gbr)
                zf.writestr("board.DRL", drl)
            res = gerber_mod.audit_gerbers(zp, layers=2)
            self.assertEqual(res["summary"]["verdict"], "PASS")
            self.assertEqual(res["summary"]["errors"], 0)
            self.assertEqual(res["summary"]["outline_mm"], "50.0 x 25.0 mm")


class AdvancedDetectorsAndWhatIfTests(unittest.TestCase):
    def test_buck_fb_mosfet_relay_can_charger_and_split_plane(self) -> None:
        dump = {
            "board": {"width": 2000.0, "height": 1000.0, "outline": [(0, 0), (2000, 0), (2000, 1000), (0, 1000)]},
            "components": [
                # SY8089 (Vref=0.6V) with 10k/10k -> Vout=1.2V vs 3V3 rail -> REG_FB_VOUT_MISMATCH!
                {"des": "U_BUCK", "title": "SY8089AAC", "tags": ["DC-DC"], "x": 200, "y": 200},
                {"des": "R_TOP", "tags": ["Resistors"], "value": "10kΩ", "x": 220, "y": 200},
                {"des": "R_BOT", "tags": ["Resistors"], "value": "10kΩ", "x": 240, "y": 200},
                # MOSFET with floating gate -> MOSFET_FLOATING_GATE!
                {"des": "Q1", "title": "AO3400A N-Channel MOSFET", "tags": ["MOSFET"], "x": 400, "y": 200},
                # Relay with no flyback diode -> FLYBACK_DIODE_MISSING!
                {"des": "K1", "title": "5V Relay", "tags": ["Relay"], "x": 600, "y": 200},
                # CAN bus without 120R termination -> BUS_TERMINATION_MISSING!
                {"des": "U_CAN", "title": "TJA1050", "tags": ["CAN"], "x": 800, "y": 200},
                # TP4056 with 1k PROG -> 1200mA -> CHARGER_OVERCURRENT!
                {"des": "U_CHG", "title": "TP4056", "tags": ["Battery Charger"], "x": 1000, "y": 200},
                {"des": "R_PROG", "tags": ["Resistors"], "value": "1kΩ", "x": 1020, "y": 200},
            ],
            "pads": [
                {"comp": "U_BUCK", "num": "1", "x": 200, "y": 200, "net": "BUCK_FB"},
                {"comp": "R_TOP", "num": "1", "x": 220, "y": 200, "net": "3V3"},
                {"comp": "R_TOP", "num": "2", "x": 220, "y": 220, "net": "BUCK_FB"},
                {"comp": "R_BOT", "num": "1", "x": 240, "y": 200, "net": "BUCK_FB"},
                {"comp": "R_BOT", "num": "2", "x": 240, "y": 220, "net": "GND"},
                {"comp": "Q1", "num": "1", "x": 400, "y": 200, "net": "RELAY_GATE"},
                {"comp": "Q1", "num": "2", "x": 410, "y": 200, "net": "GND"},
                {"comp": "Q1", "num": "3", "x": 420, "y": 200, "net": "RELAY_COIL"},
                {"comp": "K1", "num": "1", "x": 600, "y": 200, "net": "5V"},
                {"comp": "K1", "num": "2", "x": 620, "y": 200, "net": "RELAY_COIL"},
                {"comp": "U_CAN", "num": "1", "x": 800, "y": 200, "net": "CAN_H"},
                {"comp": "U_CAN", "num": "2", "x": 820, "y": 200, "net": "CAN_L"},
                {"comp": "U_CHG", "num": "1", "x": 1000, "y": 200, "net": "CHG_PROG"},
                {"comp": "R_PROG", "num": "1", "x": 1020, "y": 200, "net": "CHG_PROG"},
                {"comp": "R_PROG", "num": "2", "x": 1020, "y": 220, "net": "GND"},
            ],
            "tracks": [
                # High-speed USB trace outside GND pour [0..500] -> EMC_SPLIT_PLANE_CROSSING!
                {"net": "USB_DP", "layer": 1, "width": 8, "x1": 600, "y1": 500, "x2": 900, "y2": 500},
            ],
            "viaData": [],
            "pours": [{"net": "GND", "layer": 2, "minX": 20, "maxX": 500, "minY": 20, "maxY": 980}],
        }
        res = circuit_mod.audit_circuit_emc(dump)
        rules = {f["rule"] for f in res["findings"]}
        for expected in (
            "REG_FB_VOUT_MISMATCH",
            "MOSFET_FLOATING_GATE",
            "FLYBACK_DIODE_MISSING",
            "BUS_TERMINATION_MISSING",
            "CHARGER_OVERCURRENT",
            "EMC_SPLIT_PLANE_CROSSING",
            "EMC_GND_STITCH_DENSITY",
        ):
            self.assertIn(expected, rules)


if __name__ == "__main__":
    unittest.main()
