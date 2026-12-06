#!/usr/bin/env python3
"""EasyEDA Pro What-If Component & Load Sensitivity Simulator.

Zero-dependency Python 3.10+ sandbox that applies virtual component value
overrides (e.g. `--set R4=4.7k --set C8=100nF --load-ma 500`) to an EasyEDA Pro
project in memory — WITHOUT modifying `.epcb2` — and prints a crisp Before vs
After engineering delta (RC delay/cutoff, divider Vout, LDO Tj, circuit findings).
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


circuit_mod = _load("audit_circuit_emc", "skills/easyeda-circuit-review/scripts/audit_circuit_emc.py")
thermal_mod = _load("audit_thermal_power", "skills/easyeda-thermal-power/scripts/audit_thermal_power.py")


def run_what_if(
    target: Path,
    overrides: dict[str, str],
    *,
    base_load_ma: float = 200.0,
    new_load_ma: float | None = None,
    copper_oz: float = 1.0,
) -> dict[str, Any]:
    base_data = load_pcb_data(target)
    mod_data = copy.deepcopy(base_data)

    applied: list[dict[str, str]] = []
    comps = mod_data.get("components") or list((mod_data.get("compMap") or {}).values())
    for c in comps:
        des = str(c.get("des") or "")
        if des in overrides:
            old_val = str(c.get("value") or "")
            new_val = overrides[des]
            c["value"] = new_val
            c["description"] = f"Override:{new_val}"
            applied.append({"des": des, "from": old_val, "to": new_val})

    eff_load = new_load_ma if new_load_ma is not None else base_load_ma
    c_before = circuit_mod.audit_circuit_emc(base_data)
    c_after = circuit_mod.audit_circuit_emc(mod_data)
    t_before = thermal_mod.audit_thermal_power(base_data, copper_oz=copper_oz, load_ma=base_load_ma)
    t_after = thermal_mod.audit_thermal_power(mod_data, copper_oz=copper_oz, load_ma=eff_load)

    before_rules = {(f["rule"], f["item"], f["severity"]) for f in c_before["findings"] + t_before["findings"]}
    after_rules = {(f["rule"], f["item"], f["severity"]) for f in c_after["findings"] + t_after["findings"]}

    return {
        "overrides_applied": applied,
        "load_ma": {"before": base_load_ma, "after": eff_load},
        "subcircuits": {"before": c_before.get("subcircuits"), "after": c_after.get("subcircuits")},
        "ldo_thermal": {"before": t_before.get("ldos"), "after": t_after.get("ldos")},
        "new_issues": [list(x) for x in sorted(after_rules - before_rules)],
        "resolved_issues": [list(x) for x in sorted(before_rules - after_rules)],
    }


def _parse_kv(spec: str) -> tuple[str, str]:
    if "=" not in spec:
        raise argparse.ArgumentTypeError("Override must be DES=VALUE, e.g. R4=4.7k")
    k, v = spec.split("=", 1)
    return k.strip(), v.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro What-If Sensitivity Simulator")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory or .epcb2 file")
    ap.add_argument("--set", dest="sets", action="append", type=_parse_kv, default=[], help="Override component value DES=VAL")
    ap.add_argument("--base-load-ma", type=float, default=200.0, help="Baseline load current mA (default 200)")
    ap.add_argument("--load-ma", type=float, default=None, help="Simulated new load current mA")
    ap.add_argument("--oz", type=float, default=1.0, help="Copper oz (default 1.0)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    res = run_what_if(
        args.input,
        dict(args.sets),
        base_load_ma=args.base_load_ma,
        new_load_ma=args.load_ma,
        copper_oz=args.oz,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print("=== EASYEDA PRO WHAT-IF DELTA ===")
        for ov in res["overrides_applied"]:
            print(f"  [OVERRIDE] {ov['des']}: {ov['from']} -> {ov['to']}")
        if res["load_ma"]["before"] != res["load_ma"]["after"]:
            print(f"  [LOAD]     {res['load_ma']['before']} mA -> {res['load_ma']['after']} mA")
        b_rc = {x["net"]: x for x in (res["subcircuits"]["before"] or {}).get("rc_filters", [])}
        a_rc = {x["net"]: x for x in (res["subcircuits"]["after"] or {}).get("rc_filters", [])}
        for net, after in a_rc.items():
            before = b_rc.get(net)
            if before and (before["tau_ms"] != after["tau_ms"] or before["fc_hz"] != after["fc_hz"]):
                print(
                    f"  [RC:{net}] tau: {before['tau_ms']} ms -> {after['tau_ms']} ms | "
                    f"fc: {before['fc_hz']} Hz -> {after['fc_hz']} Hz"
                )
        for lb, la in zip(res["ldo_thermal"]["before"] or [], res["ldo_thermal"]["after"] or []):
            if lb["tj_est_c"] != la["tj_est_c"]:
                print(f"  [LDO:{la['des']}] P_diss: {lb['p_diss_w']}W -> {la['p_diss_w']}W | Tj: {lb['tj_est_c']}°C -> {la['tj_est_c']}°C")
        for ni in res["new_issues"]:
            print(f"  [+NEW ISSUE] {ni}")
        for ri in res["resolved_issues"]:
            print(f"  [-RESOLVED ] {ri}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
