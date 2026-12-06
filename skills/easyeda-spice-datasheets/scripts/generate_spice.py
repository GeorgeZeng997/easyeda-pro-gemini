#!/usr/bin/env python3
"""EasyEDA Pro Auto-SPICE Testbench Generator & Analytical Verifier.

Zero-dependency Python 3.10+ tool that extracts RC networks and voltage dividers
from an EasyEDA Pro project (`.eprj3`/`.epcb2`), generates standard `.cir` SPICE
testbenches (compatible with ngspice / LTspice), computes closed-form analytical
expectations (tau, -3dB cutoff frequency, divider ratio), and optionally executes
`ngspice` automatically if installed on PATH.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data


def _load_circuit_mod():
    spec = importlib.util.spec_from_file_location(
        "audit_circuit_emc", ROOT / "skills/easyeda-circuit-review/scripts/audit_circuit_emc.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["audit_circuit_emc"] = mod
    spec.loader.exec_module(mod)
    return mod


def _safe_name(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in s)


def generate_spice_benches(target: Path, out_dir: Path, *, run_sim: bool = False) -> dict[str, Any]:
    data = load_pcb_data(target)
    cmod = _load_circuit_mod()
    crev = cmod.audit_circuit_emc(data)
    subs = crev.get("subcircuits") or {}

    out_dir.mkdir(parents=True, exist_ok=True)
    ngspice = shutil.which("ngspice")
    generated: list[dict[str, Any]] = []

    # 1. RC Filter / Reset Delay testbenches
    for rc in subs.get("rc_filters", []):
        name = f"rc_{_safe_name(rc['net'])}"
        cir_path = out_dir / f"{name}.cir"
        t_stop_ms = max(1.0, rc["tau_ms"] * 5.0)
        f_start = max(0.1, rc["fc_hz"] / 100.0)
        f_stop = max(1000.0, rc["fc_hz"] * 100.0)
        r_nom, c_nom = rc["r_ohm"], rc["c_f"]
        # Worst-case tolerance corners: R ±1%, C ±10% (standard X7R/1% SMD)
        tau_min = (r_nom * 0.99) * (c_nom * 0.90) * 1e3
        tau_max = (r_nom * 1.01) * (c_nom * 1.10) * 1e3
        fc_min = 1.0 / (2.0 * 3.141592653589793 * (r_nom * 1.01) * (c_nom * 1.10))
        fc_max = 1.0 / (2.0 * 3.141592653589793 * (r_nom * 0.99) * (c_nom * 0.90))
        cir = (
            f"* Auto-generated EasyEDA Pro SPICE Testbench: RC Network '{rc['net']}'\n"
            f"* Components: {rc['r']}={r_nom:.4g} ohm (±1%), {rc['c']}={c_nom:.4g} F (±10%)\n"
            f"* Nominal: tau={rc['tau_ms']} ms, f_c(-3dB)={rc['fc_hz']} Hz\n"
            f"* Tolerance Corners: tau=[{tau_min:.3f}..{tau_max:.3f}] ms, f_c=[{fc_min:.2f}..{fc_max:.2f}] Hz\n"
            f".param R_val={r_nom:.6g}\n"
            f".param C_val={c_nom:.6g}\n"
            f"Vsrc in 0 DC 3.3 AC 1 PULSE(0 3.3 0 1u 1u {t_stop_ms*2:.3f}m {t_stop_ms*4:.3f}m)\n"
            f"R1 in out {{R_val}}\n"
            f"C1 out 0 {{C_val}}\n"
            f".tran {t_stop_ms/200:.6g}m {t_stop_ms:.6g}m\n"
            f".ac dec 20 {f_start:.4g} {f_stop:.4g}\n"
            f".end\n"
        )
        cir_path.write_text(cir, encoding="utf-8")
        entry: dict[str, Any] = {
            "type": "rc_filter",
            "net": rc["net"],
            "file": str(cir_path),
            "analytical": {
                "tau_ms": rc["tau_ms"],
                "tau_corners_ms": [round(tau_min, 3), round(tau_max, 3)],
                "fc_hz": rc["fc_hz"],
                "fc_corners_hz": [round(fc_min, 2), round(fc_max, 2)],
            },
            "simulated": False,
        }
        if run_sim and ngspice:
            proc = subprocess.run([ngspice, "-b", str(cir_path)], capture_output=True, text=True, timeout=15)
            entry["simulated"] = proc.returncode == 0
            entry["sim_rc"] = proc.returncode
        generated.append(entry)

    # 2. Voltage Divider testbenches
    for div in subs.get("voltage_dividers", []):
        name = f"div_{_safe_name(div['net'])}"
        cir_path = out_dir / f"{name}.cir"
        cir = (
            f"* Auto-generated EasyEDA Pro SPICE Testbench: Voltage Divider '{div['net']}'\n"
            f"* Ratio={div['ratio']} (Rtop={div['r_top']}, Rbot={div['r_bot']})\n"
            f"Vin in 0 DC 3.3\n"
            f"* Substitute exact values from BOM if needed\n"
            f"Rtop in mid 10k\n"
            f"Rbot mid 0 {10000.0 * div['ratio'] / max(1e-6, 1.0 - div['ratio']):.4g}\n"
            f".op\n"
            f".end\n"
        )
        cir_path.write_text(cir, encoding="utf-8")
        generated.append(
            {
                "type": "voltage_divider",
                "net": div["net"],
                "file": str(cir_path),
                "analytical": {"ratio": div["ratio"], "vmid_v": div["vmid_v"]},
                "simulated": False,
            }
        )

    return {
        "summary": {
            "ngspice_available": bool(ngspice),
            "testbenches_generated": len(generated),
            "output_dir": str(out_dir),
        },
        "benches": generated,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Auto-SPICE Netlist Generator")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory or .epcb2 file")
    ap.add_argument("--out-dir", type=Path, default=Path("spice_out"), help="Output directory for .cir files")
    ap.add_argument("--run", action="store_true", help="Execute ngspice automatically if installed")
    ap.add_argument("--json", action="store_true", help="Emit JSON summary")
    args = ap.parse_args(argv)

    res = generate_spice_benches(args.input, args.out_dir, run_sim=args.run)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        s = res["summary"]
        print(
            f"[OK] SPICE Generator: {s['testbenches_generated']} testbench(es) -> {s['output_dir']} "
            f"(ngspice={'installed' if s['ngspice_available'] else 'not installed'})"
        )
        for b in res["benches"]:
            print(f"  - {b['type']} '{b['net']}' -> {b['file']} | {b['analytical']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
