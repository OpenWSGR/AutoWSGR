---
name: emulator-debug
description: 'Troubleshoot AutoWSGR emulator detection, ADB and scrcpy connections, serial mismatches, missing dependencies, screenshot timeouts, and macOS AVD display, storage or startup issues.'
argument-hint: 'Describe the error message or connection symptom'
---

# Emulator Connection Debugging

Diagnose and fix emulator connection problems in AutoWSGR's scrcpy-based device control pipeline.

For Android Emulator on Apple silicon, start with the [AVD checklist](../autowsgr-setup/references/platforms.md#mac-上的-android-emulator).
Compare the selected instance with the checklist before changing settings. Skip the Windows process
and TCP checks for an `emulator-*` serial. Use `type: 其他` and the verified serial.

## Connection Pipeline Overview

```
usersettings.yaml (emulator.type / serial)
  -> resolve_serial()          # autowsgr/emulator/detector.py
  -> adb connect <serial>      # TCP devices only (port in serial)
  -> adbutils.adb.device()     # autowsgr/emulator/controller/scrcpy.py
  -> window_size()             # adbutils shell
  -> deploy scrcpy-server.jar  # push to /data/local/tmp/
  -> start scrcpy server       # app_process on device
  -> connect video socket      # LOCAL_ABSTRACT 'scrcpy'
  -> wait first frame (10s)    # PyAV decodes length-prefixed H.264 packets
```

## Diagnostic Procedure

### Step 1: Confirm Emulator is Running

```powershell
Get-Process | Where-Object {
  $_.ProcessName -match 'ld|dnplayer|bluestacks|mumu|nox|memu'
} | Select-Object ProcessName, Id
```

Map process names to emulator types:

| ProcessName pattern | Emulator type |
|---|---|
| `LdVBoxHeadless`, `dnplayer` | 雷电 |
| `MuMuVMMHeadless`, `MuMuNx*` | MuMu |
| `HD-Player`, `Bluestacks` | 蓝叠 |

### Step 2: Verify ADB Connectivity

Locate the ADB binary used by the project:

```python
uv run python -c "from adbutils._utils import adb_path; print(adb_path())"
```

Then check devices:

```powershell
& "<adb_path>" devices -l
```

If the device list is empty, find the listening port and connect manually:

```powershell
netstat -ano | Select-String "LISTENING" | Select-String "16384|16416|7555|5555|5554"
& "<adb_path>" connect 127.0.0.1:<port>
```

### Step 3: Validate usersettings.yaml

Key fields in `usersettings.yaml`:

```yaml
emulator:
  type: MuMu        # Must match the actual running emulator
  serial: null       # null = auto-detect; or explicit like 127.0.0.1:16384
  path: null         # null = auto-detect from registry
  process_name: null # null = auto-infer
```

**Supported `type` values**: 雷电, 蓝叠, MuMu, 云手机, 其他 (see `autowsgr/types.py`)

## Common Errors and Fixes

| Error | Cause | Fix |
|---|---|---|
| `device 'emulator-5554' not found` | Instance offline or serial changed | Check `adb devices -l` and verify the intended instance before updating `emulator.serial` |
| `device '127.0.0.1:16384' not found` | ADB server not connected to TCP device | Code auto-connects now; if still failing, manually `adb connect 127.0.0.1:16384` |
| `ModuleNotFoundError: cv2` | Removing opencv-python can delete files shared with opencv-python-headless | In the updated project's dedicated environment, run `uv sync --locked --reinstall-package opencv-python-headless` (add `--extra dev` for development). For inexact sync, follow [the installation steps](../autowsgr-setup/SKILL.md#1-安装并验证环境). |
| `ModuleNotFoundError: retry` | Missing files in `retry2`, which provides `adbutils` with the `retry` module | `uv sync --locked --inexact --reinstall-package retry2` |
| No first frame or invalid video packet length | Missing JAR, protocol mismatch, slow device, or port conflict | Verify the [server version and framing options](../../../docs/architecture/emulator.md#视频与控制协议) before increasing `screenshot_timeout` |
| `未发现已连接的 ADB 设备` | No emulator process running or ADB server down | Start emulator; run `adb start-server` |
| `EmulatorConnectionError` after 3 retries | Persistent ADB issue | Kill all adb processes, restart emulator, then retry |

## Serial Auto-Detection Logic

`resolve_serial()` in `autowsgr/emulator/detector.py` follows this priority:

1. `config.serial` explicitly set -> use directly
2. Only 1 ADB device online -> auto-select
3. Multiple devices, but `config.type` matches exactly 1 -> auto-select
4. Multiple ambiguous devices -> interactive prompt (TTY only)
5. No devices -> raise `EmulatorConnectionError`

Serial-to-type matching patterns:

| Pattern | Type |
|---|---|
| `emulator-\d+` | Inferred as 雷电, also used by Google AVDs. Set the serial explicitly. |
| `127.0.0.1:1638x-16xxx` | MuMu 12 |
| `127.0.0.1:620xx` | MuMu (old) |
| `127.0.0.1:555x-59xx` | 蓝叠 |

## Key Source Files

| File | Role |
|---|---|
| `autowsgr/emulator/controller/scrcpy.py` | ScrcpyController: connect, screenshot, deploy |
| `autowsgr/emulator/detector.py` | detect_emulators, resolve_serial, identify_emulator_type |
| `autowsgr/infra/config.py` | EmulatorConfig model, YAML loading |
| `autowsgr/types.py` | EmulatorType enum |
| `autowsgr/scheduler/launcher.py` | Launcher.connect() entry point |
| `autowsgr/data/bin/scrcpy-server.jar` | Bundled server matching `_SCRCPY_SERVER_VERSION` in `scrcpy.py` |
