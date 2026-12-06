#!/usr/bin/env python3
"""EasyEDA Pro Structured Datasheet Manifest & Coverage Auditor.

Zero-dependency Python 3.10+ manager for per-project `datasheets/` spec caches:
  - Extracts every active component's MPN, LCSC ID, and embedded LCSC Datasheet URL
    directly from `.epcb2` / `.eprj3`.
  - Checks whether verified structured JSON specs exist in `<cache-dir>/<LCSC>.json`.
  - Reports DS-001 (0% datasheet cache coverage) or DS-002 (partial coverage) so
    Gemini never claims "datasheet-verified" without pinned evidence.
  - Supports `--init-manifest` to scaffold `<cache-dir>/manifest.json` for Gemini
    multimodal PDF extraction via `read_file` / `invoke_subagent`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib.easyeda_parser import load_pcb_data


def audit_datasheet_coverage(target: Path, cache_dir: Path, *, init_manifest: bool = False) -> dict[str, Any]:
    data = load_pcb_data(target)
    comps = data.get("components") or list((data.get("compMap") or {}).values())

    unique_parts: dict[str, dict[str, Any]] = {}
    for c in comps:
        if not c.get("addIntoBom", True):
            continue
        code = str(c.get("supplierId") or c.get("mpn") or c.get("des") or "UNKNOWN").strip().upper()
        if code not in unique_parts:
            unique_parts[code] = {
                "lcsc": str(c.get("supplierId") or ""),
                "mpn": str(c.get("mpn") or c.get("title") or ""),
                "manufacturer": str(c.get("manufacturer") or ""),
                "datasheet_url": str(c.get("datasheet") or ""),
                "designators": [],
            }
        unique_parts[code]["designators"].append(str(c.get("des") or "?"))

    cached = 0
    with_url = 0
    entries: list[dict[str, Any]] = []
    for key, info in sorted(unique_parts.items()):
        info["designators"] = sorted(info["designators"])
        spec_file = cache_dir / f"{key}.json"
        has_cache = spec_file.is_file()
        if has_cache:
            cached += 1
        if info["datasheet_url"]:
            with_url += 1
        entries.append({**info, "cache_file": str(spec_file), "cached": has_cache})

    if init_manifest:
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "manifest.json").write_text(
            json.dumps({"parts": entries}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    total = len(entries)
    findings: list[dict[str, str]] = []
    if total > 0 and cached == 0:
        findings.append(
            {
                "rule": "DS-001",
                "severity": "WARN",
                "item": str(cache_dir),
                "message": f"0/{total} unique parts have extracted datasheet specs cached (pin-level claims are consistency-only until PDFs are extracted)",
            }
        )
    elif cached < total:
        findings.append(
            {
                "rule": "DS-002",
                "severity": "WARN",
                "item": str(cache_dir),
                "message": f"Partial datasheet cache coverage: {cached}/{total} unique parts cached ({with_url}/{total} have LCSC datasheet URLs)",
            }
        )

    return {
        "summary": {
            "unique_parts": total,
            "with_datasheet_url": with_url,
            "cached_specs": cached,
            "coverage_pct": round((cached / total * 100.0) if total else 100.0, 1),
            "cache_dir": str(cache_dir),
        },
        "findings": findings,
        "parts": entries,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EasyEDA Pro Datasheet Coverage & Cache Manager")
    ap.add_argument("input", type=Path, help="EasyEDA Pro .eprj3 directory or .epcb2 file")
    ap.add_argument("--cache-dir", type=Path, default=Path("datasheets"), help="Datasheet cache directory")
    ap.add_argument("--init-manifest", action="store_true", help="Write datasheets/manifest.json with all LCSC URLs")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    res = audit_datasheet_coverage(args.input, args.cache_dir, init_manifest=args.init_manifest)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        s = res["summary"]
        print(
            f"[INFO] Datasheet Coverage: {s['cached_specs']}/{s['unique_parts']} cached ({s['coverage_pct']}%), "
            f"{s['with_datasheet_url']}/{s['unique_parts']} have LCSC URLs"
        )
        for f in res["findings"]:
            print(f"  [{f['severity']:5s}] {f['rule']} | {f['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
