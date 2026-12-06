---
name: easyeda-silkscreen-guard
description: >-
  Deterministic silkscreen-off-pad guard and collision-free auto-placement solver
  for EasyEDA Pro. Catches every component Designator and
  standalone PCB_PrimitiveString that overlaps SMD/TH pads, vias, board edges
  (including corner bevels), or adjacent text, checks JLCPCB 6 mil / 28 mil
  legibility floors, verifies header pinout text against live nets, and
  computes clean replacement coordinates with --suggest-fix. Use whenever
  editing, cleaning up, or auditing PCB silkscreen before fabrication.
---

# EasyEDA Pro Silkscreen Guard

Default EasyEDA Pro DRC checks copper spacing and connectivity, **not** silkscreen-to-pad overlap. Always run this workflow after placing or rotating components and before exporting Gerbers.

## Step 1 — Export Live Silkscreen & Pad Geometry from EasyEDA Pro

Run this snippet through `easyeda_pro_call` (`path: "invoke"`) on the active PCB session and save the JSON response to `pcb_dump.json`:

```javascript
const comps = await eda.pcb_PrimitiveComponent.getAll();
const compMap = {};
const pads = [];
for (const c of comps) {
  const cid = c.getState_PrimitiveId();
  const des = c.getState_Designator();
  compMap[cid] = {
    des, x: c.getState_X(), y: c.getState_Y(), rot: c.getState_Rotation(),
    layer: c.getState_Layer(), supplierId: c.getState_SupplierId?.() ?? '',
    addIntoBom: c.getState_AddIntoBom?.() ?? true,
  };
  for (const p of await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(cid)) {
    pads.push({
      comp: des, num: p.getState_PadNumber(), layer: p.getState_Layer(),
      x: p.getState_X(), y: p.getState_Y(), rot: p.getState_Rotation(),
      pad: p.getState_Pad(), hole: p.getState_Hole(), net: p.getState_Net?.() ?? '',
    });
  }
}
const strData = (await eda.pcb_PrimitiveString.getAll()).map(s => ({
  id: s.getState_PrimitiveId(), layer: s.getState_Layer(),
  x: s.getState_X(), y: s.getState_Y(), text: s.getState_Text(),
  fontSize: s.getState_FontSize(), lineWidth: s.getState_LineWidth(),
  align: s.getState_AlignMode(), rot: s.getState_Rotation(), mirror: s.getState_Mirror(),
}));
const attrData = (await eda.pcb_PrimitiveAttribute.getAll())
  .filter(a => a.getState_KeyVisible() || a.getState_ValueVisible())
  .map(a => ({
    id: a.getState_PrimitiveId(), parentId: a.getState_ParentPrimitiveId(),
    parentDes: compMap[a.getState_ParentPrimitiveId()]?.des || '?',
    layer: a.getState_Layer(), x: a.getState_X(), y: a.getState_Y(),
    key: a.getState_Key(), val: a.getState_Value(),
    fontSize: a.getState_FontSize(), lineWidth: a.getState_LineWidth(),
    align: a.getState_AlignMode(), rot: a.getState_Rotation(), mirror: a.getState_Mirror(),
  }));
const viaData = (await eda.pcb_PrimitiveVia.getAll()).map(v => ({
  x: v.getState_X(), y: v.getState_Y(), d: v.getState_Diameter(), hd: v.getState_HoleDiameter(),
}));
return { compMap, pads, strData, attrData, viaData };
```

## Step 2 — Run the Auditor (+ Auto-Fix Solver)

```powershell
# Windows (Python 3.10+)
py -3.10 <skill-path>/scripts/audit_silkscreen.py pcb_dump.json --board <W>x<H> --bevel-right <B> --suggest-fix

# Linux / macOS
python3 <skill-path>/scripts/audit_silkscreen.py pcb_dump.json --board <W>x<H> --suggest-fix --json
```

- Exit code `0` → `[PASS]` (0 hard errors).
- Exit code `1` → `[FAIL]`: inspect `suggested_fixes` for collision-free `{x, y, rotation, fontSize, lineWidth, alignMode}` patches.

## Step 3 — Apply Clean Positions & Re-Verify

1. Update component designators with `eda.pcb_PrimitiveAttribute.modify(id, { layer, x, y, rotation, fontSize: 30, lineWidth: 6, alignMode: 5, mirror })`.
2. Update standalone labels with `eda.pcb_PrimitiveString.modify(...)` or recreate with `alignMode = 5`, `lineWidth = 6`, `fontSize >= 28`.
3. For bottom silkscreen (Layer 4), always set `mirror: true`.
4. Before printing header pinout text (`GND TX RX`, `1:GND..8:K1`), inspect `pads` from Step 1 to verify exact pin coordinates and net order.
5. Save (`eda.pcb_Document.save()`), re-export, and re-run `audit_silkscreen.py` until **`ERRORS=0`**.
