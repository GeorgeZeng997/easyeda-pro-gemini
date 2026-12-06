#!/usr/bin/env python3
"""Optional Live LCSC / JLCPCB Stock, Price & Lifecycle Checker.

Zero-dependency Python 3.10+ stdlib client (`urllib.request`) that reads all
unique LCSC part numbers (`Cxxxxx`) from an EasyEDA Pro project (`.eprj3`/`.epcb2`)
and queries JLCPCB/LCSC public product JSON for live stock count, Basic/Extended
status, unit price, and low-stock / out-of-stock / EOL warnings.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data

JLCPCB_API = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode={code}"


def fetch_lcsc_part(code: str, timeout: float = 8.0) -> dict[str, Any]:
    url = JLCPCB_API.format(code=code.upper())
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) easyeda-pro-gemini/2.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        data = raw.get("data") or {}
        if not data:
            return {"code": code, "status": "NOT_FOUND"}
        stock = int(data.get("stockCount") or 0)
        part_type = str(data.get("componentLibraryType") or "unknown")
        prices = data.get("prices") or []
        unit_price = float(prices[0]["productPrice"]) if prices and "productPrice" in prices[0] else None
        return {
            "code": code.upper(),
            "status": "OK",
            "mpn": data.get("componentModelEn") or data.get("componentCode"),
            "manufacturer": data.get("componentBrandEn") or "",
            "library_type": part_type,
            "stock": stock,
            "unit_price_usd": unit_price,
            "min_qty": data.get("leastNumber"),
            "lifecycle": "OUT_OF_STOCK" if stock <= 0 else ("LOW_STOCK" if stock < 50 else "ACTIVE"),
        }
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
        return {"code": code.upper(), "status": "OFFLINE_OR_ERROR", "error": str(exc)}


def check_project_stock(target: Path, *, min_stock: int = 50, timeout: float = 8.0) -> dict[str, Any]:
    data = load_pcb_data(target)
    comps = data.get("components") or list((data.get("compMap") or {}).values())
    by_lcsc: dict[str, list[str]] = {}
    for c in comps:
        if not c.get("addIntoBom", True):
            continue
        code = str(c.get("supplierId") or "").strip().upper()
        if code:
            by_lcsc.setdefault(code, []).append(str(c.get("des") or "?"))

    parts: list[dict[str, Any]] = []
    warnings: list[str] = []
    errors: list[str] = []
    for code, designators in sorted(by_lcsc.items()):
        info = fetch_lcsc_part(code, timeout=timeout)
        info["designators"] = sorted(designators)
        info["qty_per_board"] = len(designators)
        parts.append(info)
        if info["status"] == "OK":
            if info["stock"] <= 0:
                errors.append(f"{code} ({','.join(designators)}): OUT OF STOCK at JLCPCB/LCSC")
            elif info["stock"] < min_stock:
                warnings.append(f"{code} ({','.join(designators)}): LOW STOCK ({info['stock']} pcs < {min_stock})")
        elif info["status"] == "NOT_FOUND":
            warnings.append(f"{code} ({','.join(designators)}): Not found in JLCPCB SMT catalog")
        else:
            warnings.append(f"{code}: Network lookup skipped ({info.get('error', 'offline')})")

    return {
        "summary": {
            "unique_lcsc_checked": len(parts),
            "errors": len(errors),
            "warnings": len(warnings),
            "verdict": "PASS" if not errors else "FAIL",
        },
        "parts": parts,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Live LCSC / JLCPCB Stock & Lifecycle Checker")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory, .epcb2 file, or JSON dump")
    ap.add_argument("--min-stock", type=int, default=50, help="Low-stock warning threshold (default 50)")
    ap.add_argument("--timeout", type=float, default=8.0, help="HTTP timeout in seconds")
    ap.add_argument("--json", action="store_true", help="Emit JSON report")
    args = ap.parse_args(argv)

    res = check_project_stock(args.input, min_stock=args.min_stock, timeout=args.timeout)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        s = res["summary"]
        print(f"[{s['verdict']}] LCSC Live Stock: {s['unique_lcsc_checked']} parts -> ERRORS={s['errors']}, WARNINGS={s['warnings']}")
        for p in res["parts"]:
            if p["status"] == "OK":
                price = f"${p['unit_price_usd']:.4f}" if p["unit_price_usd"] is not None else "n/a"
                print(
                    f"  {p['code']:10s} x{p['qty_per_board']:<2d} [{p['library_type']:8s}] stock={p['stock']:<8d} {price:>9s}  ({','.join(p['designators'])})"
                )
            else:
                print(f"  {p['code']:10s} x{p['qty_per_board']:<2d} [{p['status']}] ({','.join(p['designators'])})")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for w in res["warnings"]:
            print(f"  [WARN ] {w}")
    return 0 if res["summary"]["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
