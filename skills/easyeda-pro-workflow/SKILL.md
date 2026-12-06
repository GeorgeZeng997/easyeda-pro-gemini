---
name: easyeda-pro-workflow
description: >-
  Battle-tested EasyEDA Pro v4.x MCP automation workflow and
  pitfall reference for Gemini and Google Antigravity. Covers HALF_OFFLINE LCSC
  system library lookup, zero-warning schematic wiring, PCB unit/coordinate
  conventions (mil, +Y up, CCW rotation), safe autoroute/pour sequencing, and
  non-blocking export practices.
---

# EasyEDA Pro v4.x MCP Automation Workflow

## 1. Progressive MCP Discovery

Always inspect live EasyEDA Pro APIs rather than guessing signatures:

1. `session.list` — locate the active editor `sessionId` (never close a user-owned GUI session).
2. `doc.api` with `className` (and optional `methodName`) — verify exact `eda.*` method signatures before calling `invoke`.
3. `invoke` — pass `{ session: "<sessionId>", code: "..." }` with top-level `await` and an explicit `return { ... }` payload.

## 2. Verified Coordinate & Layer Conventions

- **PCB units**: **`mil`** (`1 mm = 39.37007874 mil`).
- **Axes & rotation**: `+X` right, `+Y` up; rotation is counter-clockwise (CCW) in degrees.
- **Common PCB Layer IDs**:
  - `1` = Top Copper, `2` = Bottom Copper
  - `3` = Top Silkscreen, `4` = Bottom Silkscreen
  - `11` = Board Outline, `12` = Multi-Layer (Through-Hole)

## 3. Battle-Tested Gotchas

- **LCSC System Library Access**: Switch to `HALF_OFFLINE` mode (`mode.switch`) to search LCSC parts while storing `.eprj3` projects locally. Use `eda.lib_Device.getByLcscIds(id, sysLib)` or `eda.lib_Device.search(...)` (avoid `batchSearchDevices` in local/half-offline mode).
- **Zero-Warning Schematics**: Pass `undefined` as the net argument to `eda.sch_PrimitiveWire.create`, place one NetLabel/NetFlag per net, preserve LCSC `Name` attributes, and keep pin stubs cleanly separated.
- **Autoroute & Copper Pours**: Always delete pours before autorouting, use `existingPrimitiveMode: 'REMOVE'`, poll `getAutoJobStatus` until `completed`, then recreate pours and call `rebuildAllCopperRegions()`.
- **Avoid Blocking GUI Dialogs**: Do not invoke interactive export calls (such as `getPdfFile` dialogs) inside headless/automated MCP turns.
- **Always Read Back & Save**: Call `eda.pcb_Document.save()` and read back live state after mutations, then run `easyeda-silkscreen-guard`, `easyeda-routing-dfm`, and `easyeda-jlcpcb-bom`.
