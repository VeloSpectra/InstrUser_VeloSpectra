# InstrUser_VeloSpectra 1.4.0 backend

**English** · [简体中文](README.zh-CN.md)

GET /api/language returns choice and effective language. POST /api/language takes `{"choice":"auto"}`, `{"choice":"zh-CN"}` or `{"choice":"en-US"}`. Both routes require the session token. The preference belongs to the Windows user.

Open `backend/dist/1.4.0/InstrUser_VeloSpectra/InstrUser_VeloSpectra.exe` and keep the whole folder together, including `_internal`. New projects use Ctrl+Q for emergency stop. Existing projects retain the saved shortcut under Settings.

The portable package and installer use the same application files. See the [release notes](../docs/InstrUser_VeloSpectra-1.4.0.md), [development and offline tests](../README.md#offline-tests) and [user guide](../InstrUser_VeloSpectra%20User%20Guide.md).

## Changes inherited from 1.3.0

When normal matching fails, the program compares the original button area pixel by pixel. A thin keyboard-focus outline may appear or disappear, but all other pixels must match. This covers input confirmation buttons without lowering thresholds. Object tests use /api/test/diagnose and /api/test/once. The project format and flow semantics remain compatible.

## Source layout

| File | Responsibility |
|---|---|
| main.py | Options, logging, local service and desktop window |
| velo/server.py | Token-checked loopback API |
| velo/engine.py | Block execution, monitor handlers and email commands |
| velo/validation.py | Preflight without instrument actions |
| velo/objects.py | Page recognition, navigation, command location and graph readings |
| velo/controls.py | Reading, writing and verifying controls |
| velo/menus.py | Menu and drop-down expansion, verification and closure |
| velo/vision.py | Template matching, value fields, OCR, axes and curve reconstruction |
| velo/capture.py, window.py, dpi.py | Screenshots, window enumeration and binding, DPI settings |
| velo/inputq.py, input_language.py | Central keyboard and mouse dispatch, emergency stop and English input |
| velo/monitoring.py, errwatch.py, error_ack.py | Background sampling, detection and dismissal |
| velo/registers.py, data_ops.py, conditions.py, graph_samples.py, probes.py | Registers, processing, comparison, sampling and probes |
| velo/diagnostics.py | Object preview and one-shot actions |
| velo/mailer.py | Sending and receiving messages and local password storage |
| velo/product.py, i18n.py | Identity, version, user data and localized messages |
| tools/release.py, md2docx.py | Release packaging and manual conversion |

## Running and testing

From the backend folder use the following commands. The desktop window uses WebView2 with a browser fallback. The second invocation is for a developer-controlled local session.

```powershell
.\.venv\Scripts\python main.py
.\.venv\Scripts\python main.py --token dev --no-browser
```

For the second command use http://127.0.0.1:8765/?token=dev if that port is available. Use the token-bearing address supplied by the service. Opening `frontend/index.html` directly uses example data.

1. Select the instrument process, capture Home and identify distinctive labels.
2. Capture subpages, assign commands or parameters and select their buttons, labels and fields.
3. Use Test to verify location and readings. Writes and command execution require separate confirmation.

## Local API

The server listens on 127.0.0.1. Supply the X-Token header or token parameter.

| Endpoint | Purpose |
|---|---|
| GET /api/windows | Taskbar windows and optional thumbnails without foreground activation |
| POST /api/windows/process | Current windows by PID and creation time, with thumbnails for multiple candidates |
| POST /api/snapshot | Send `{window}` and receive a PNG data URL |
| POST /api/test/once | Test an object. Use /api/test/diagnose for a preview with marked screenshots before a confirmed action. |
| GET /api/selfcheck | Verify offline model loading by reading a synthetic image |
| POST /api/register/current | Look up the stored value by project, register ID and definition without initializing |
| GET /api/health | Application version and connected displays |

The configuration window includes pid and created. Include the selected hwnd for a capture. When a flow starts it independently identifies Home or a subpage and binds the process.

## Packaging and integration tests

Read the root README, LICENSE and THIRD_PARTY_NOTICES.md. Use `backend/build_objects.ps1 -Setup` to produce source, portable and installer files in `backend/dist`. Packaging excludes the OpenCV FFmpeg DLL without modifying the virtual environment. Keep earlier installations and projects. In the backend directory the wrapper `.\build.ps1 -NoAdmin` builds without an elevation request and `.\build.ps1 -Setup` builds the installer with the wrapper's normal options.

- Install the test dependencies in the root README before running `test_phase1.ps1` for local editor, flow and simulated mail tests.
- Desktop checks such as `tests/test_errwatch.py` and `tests/test_dropdown_windows.py` need a Windows desktop. The former can open and close test windows.
- Integration drivers such as `tests/run_demo.py` may change focus or move the pointer. Verify their targets and environment first.
- Versioned test names preserve regression coverage. Original Chinese fixtures and serialized field values are intentional.
