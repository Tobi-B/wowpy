# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`wowpy` is a Python package for simple robot control, with the WowWee MiP as its first robot. `wowpy/robot.py` defines what a robot *is* (capabilities); `wowpy/mip.py` holds the `MiP` driver (discovery, connection, commands, status query) and `wowpy/protocol.py` the full MiP opcode table; `wowpy/dashboard/` is a browser dashboard (command panels at `/`, Blockly editor at `/blocks`); `main.py` is a small usage example.

## Commands

Always work inside the project virtual environment (`.venv`); never install into the global Python.

```bash
# One-time setup
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[test]"   # bleak, fastapi, uvicorn + pytest, httpx

# Run the BLE prototype (scans for the MiP, connects, sets the chest LED)
.venv\Scripts\python.exe main.py

# Run tests (hardware-free; they use the mock robot / a fake BLE client)
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m pytest wowpy/test/test_mip.py::test_command_encoding   # single test

# Run the dashboard (http://127.0.0.1:8000; pick "Mock MiP" to try it without hardware)
.venv\Scripts\python.exe -m wowpy.dashboard

# Run a saved block program without the browser
.venv\Scripts\python.exe -m wowpy.run programs/<name>.py --mock
```

The server does not hot-reload; restart it after editing `wowpy/dashboard/server.py`. `.claude/launch.json` has a `dashboard` entry for the in-app browser preview.

Running `main.py` requires a real MiP robot powered on and in range, plus a working BLE adapter. It is hardcoded to a specific device name (`Mip-52059`).

## Architecture notes

- **Robot interface (`wowpy/robot.py`, US-008):** a driver declares *capabilities* (`drive`, `chest_led`, `sound`, `distance`, …) from one fixed table, never invented names; `Robot.require()` raises `MissingCapability`. Programs, blocks and the editor ask for capabilities, never for a device name — which is what lets another robot take the MiP's place. The capability set is the **portable** layer and sits *next to* the device's own command table, it does not replace it: the MiP's ~60 opcodes and all 106 sounds stay reachable through `execute()` and the command dashboard. Generated programs carry a `CAPABILITIES = (...)` line; `Hub.run_program` reads it with `codegen.declared_capabilities()` and refuses with 422 **before** a single command is sent. Saved blocks record their capabilities in `blocks/*.json` (derived on every save, so they cannot drift), and the editor greys out blocks the connected robot cannot do.
- **The `mip` → `robot` alias:** generated code takes `async def main(robot)`, but the runtime injects `mip` as a second name for the same object. Hand-written block bodies (US-005) were written against `mip` and are only checked for *compiling*, so a clean rename would break them at run time, not at save time. Saving a body that uses `mip` succeeds with a warning (`blockcode.warnings()`); the alias goes once no stored block mentions it. `blocks/blinkfolge.json` is the block that keeps it honest.
- **BLE layer:** all robot communication goes through `bleak` (`BleakScanner` to discover, `BleakClient` to connect/write). Everything is `asyncio`-based, so package code should expose `async` APIs and let callers drive the event loop.
- **MiP protocol (`wowpy/protocol.py`):** the single source of truth for opcodes. `COMMANDS` is a declarative table (name, opcode, family, `Param`s with min/max/choices, optional custom encoder); `Command.build(**params)` validates and returns the bytes. `REPLIES`/`decode_reply()` turn a notification into `(name, fields)` with a human-readable `text`. Add a new opcode there, not in `mip.py` or the dashboard — both render/encode from the table.
- **BLE transport (`wowpy/mip.py`):** commands are written (write-without-response) to `0000ffe9-...`; replies come back on `0000ffe4-...` as an ASCII hex string that `MiP._on_notify` decodes. `MiP.send()` is fire-and-forget; `MiP.request()` waits for the reply whose first byte echoes the opcode; `MiP.execute(name, **params)` runs a table command. `on_notification`/`on_disconnect` hooks feed the dashboard.
- **Mock robot (`wowpy/mock.py`):** `MockClient` implements the `BleakClient` subset `MiP` uses and answers every query with canned/stateful replies; `emit()`, `set_position()`, `overrides`, `silent` let tests inject events and failures.
- **Dashboard (`wowpy/dashboard/`):** FastAPI `server.py` owns one connection in `Hub` (REST for scan/connect/commands, WebSocket pushing `log`/`status`/`connection` messages and receiving the hold-to-drive stream; polls status every 5 s, paused while driving). `static/index.html` is one vanilla-JS page that builds the panels from `/api/commands`. `/api/mock/*` endpoints exist only to drive acceptance scenarios against the mock.
- **Block programming (`wowpy/blocks.py`, `codegen.py`, `program.py`, `storage.py`):** `blocks.py` describes every editor block once — its Blockly definition, the Python it generates (`{FIELD}`, `{FIELD!r}`, `{FIELD!rgb}`, `{$input}`, `{^body}`, `{id}`, `{id!name}`), and, in `CAPABILITY_BY_TYPE`, the capability it needs; a block absent from that table needs nothing from the robot. `codegen.py` turns a saved workspace into a module with `async def main(robot)`, event handlers, custom-block functions and Blockly `procedures_*` functions (all sharing one collision-free name space; variable references are resolved through the workspace's `variables` table, since Blockly saves only the id); `program.py` executes it (event hats, `sensors`, block highlighting via `_step`, stop/cancel that always halts the robot); `storage.py` reads and writes `programs/*.json` + `.py` and `blocks/*.json`. Add a block in `blocks.py`, not in the page.
- **Python blocks (`wowpy/blockcode.py`, US-005):** a custom block may carry `"mode": "python"` and a hand-written `code` body instead of a workspace; a converted block keeps its `workspace` as provenance so it can be regenerated. `blockcode.validate()` runs before anything is written and rejects two things: code that will not compile as the body of `async def <block>(robot, mip, ...)` — both robot names are in scope, see the alias above — and **any loop without an `await`** - generated loops always yield, and a hand-written `while True: pass` would freeze the server's event loop, taking Stop and every open page with it. Because a hand-written body can call another block's function by name, `codegen` emits **every** defined custom block, used or not. `Store.save_block()` keeps fields it does not manage (e.g. `shipped`), so a round trip does not drop them.
- **Sensor chart (`CHART_SENSORS` in `protocol.py`, US-007):** the dashboard charts one lane per sensor, each with its own scale on a shared time axis. The table says how to draw each lane (`line`, `band`, `marker`, `colour`, `leds`), which status field feeds it, and which opcode samples it (`None` for event-only sensors). The page sends its ticked sensors over the WebSocket (`{"type": "chart", "sensors": [...]}`); `Hub._chart_loop` then polls **only those** once a second, and the 5 s loop skips whatever the fast one already covers. Both wait out `DRIVE_HOLDOFF` so sampling never competes with the 40 ms hold-to-drive stream. `Get weight` (0x81) is polled only when charted - it is the one sensor fast enough to show a balance attempt, and the cost of every extra sampled sensor is one more request per second over a link that is marginal at -80 dBm.
- **Blockly notes:** Blockly 11 removed the colour field from core (loaded as a plugin, registered via `registerFieldColour()`, with a dropdown fallback) and removed `setHighlighted` (the editor applies its own `.mip-running` class). `block.select()` does nothing when called programmatically — selection needs a real click.
- **User stories:** `user_stories/US-NNN-*/` holds one story per folder (`story.md` + Gherkin `*.feature`). Read the relevant story before implementing a feature; scenarios tagged `@hardware` need the real robot, everything else should run against the mock.
- **Testing:** `MiP(device, client=...)` accepts any object with the `BleakClient` write/notify interface, so tests use a fake client and assert on the encoded bytes — no robot needed.
- **Gotchas learned on hardware:** do *not* call `client.pair()` — the MiP needs no pairing and pairing drops the connection. The default 5 s scan often misses the robot; use `find_device_by_name(..., timeout=15)` or similar.
- **Package layout:** `setup.py` declares `wowpy`, `wowpy.dashboard` and `wowpy.test`; `static/*` ships via `package_data`. Put robot drivers and Blockly bindings under `wowpy/`, tests under `wowpy/test/`.
