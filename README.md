# InstrUser_VeloSpectra 1.4.2

**English** · [简体中文](README.zh-CN.md)

[Download 1.4.2](https://github.com/VeloSpectra/InstrUser_VeloSpectra/releases/tag/v1.4.2) · [Watch the three-instrument demo (Chinese)](https://www.bilibili.com/video/BV1eNUbzGEFf/)

**Version 1.4.2** supports English and Simplified Chinese in the same executable. Use the top bar to switch instantly or select System default in Settings. The display language is independent of saved projects. Recheck calibration if the target instrument window changes language. To update translations, edit both JSON catalogs in frontend/locales and run `python backend/tools/languages.py`.

Control Windows instrument software through screenshots, local OCR, image matching and visual workflows. For example, move a stage to several positions, verify each position and collect spectra and beam peaks. Define objects and wire blocks manually, or give screenshots and requirements to an assistant using the [project generation guide](create-instruser-velospectra-project/SKILL.md). Inspect the generated JSON in the desktop application before running it.

**Start with a simulator.** Confirm window identity, readings, actions and the emergency shortcut. New projects use **Ctrl+Q**.

- [User guide](InstrUser_VeloSpectra%20User%20Guide.md) and [importable examples](examples/InstrUser_VeloSpectra-1.4.2-Examples-en-US.json)
- [Five simulators](virtual%20instruments/README.md), [backend and API](backend/README.md) and [release notes](docs/InstrUser_VeloSpectra-1.4.2.md)

## Windows packages

Extract the entire Windows ZIP and keep `_internal` beside `InstrUser_VeloSpectra.exe`. Double-click the executable or run the installer instead. Both packages include the manual, examples, license files and corresponding source. Both languages use a single installation directory. Run only one edition at a time.

This edition retains the project format and recognition keys used by 1.4.0. Names, typed text, reference images and OCR targets in existing projects remain user data. Recapture any window whose language, layout or scaling has changed. Review the logic of every imported project before execution.

## Run from source

Use Windows x64, CPython 3.12, PowerShell 7 and the WebView2 Runtime. Run the following commands from the repository root.

```powershell
py -3.12 -m venv backend/.venv
$python = ".\backend\.venv\Scripts\python.exe"
& $python -m pip install -r backend/requirements-build.txt
& $python backend/main.py
```

Open the target simulators first. Check the window, labels and actions after opening a project. Avoid running untrusted files.

## Offline tests

Close the application before running the backend tests and three screenshot replays. Fixtures in `backend/tests/fixtures` preserve the original test images, including Chinese instrument labels. These tests need neither an earlier installation nor a connected instrument.

```powershell
$python = (Resolve-Path .\backend\.venv\Scripts\python.exe).Path
Push-Location backend
try {
    & $python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
    & $python -B -X utf8 tests/check_fivelab_perf.py
    & $python -B -X utf8 tests/check_1221_frames.py
    & $python -B -X utf8 tests/check_text_frames.py
} finally {
    Pop-Location
}
```

Front-end tests require Node.js 24 and jsdom in the development environment only.

```powershell
npm ci --ignore-scripts
npm test
```

Other desktop integration scripts may move the pointer or close simulator windows. Use an isolated test environment for those scripts.

## Build

```powershell
# Create a portable build, source, examples and SHA-256 checksums.
.\backend\build_objects.ps1
# Install Inno Setup 6 first to also build the installer.
.\backend\build_objects.ps1 -Setup
```

Build from a clean working directory. Outputs go to `backend/dist`. Packaging excludes the OpenCV FFmpeg video plugin and checks for leftover video DLLs. For source alone run `& $python -B backend/tools/release.py source`. To update the Word manual run `& $python backend/tools/md2docx.py "InstrUser_VeloSpectra User Guide.md"`.

Review `git status` and `git diff --cached` before committing. Exclude local logs, browser caches, credentials, real instrument screenshots and private projects. Keep installers and recordings separate from Git source.

## License

Copyright (C) 2026 InstrUser_VeloSpectra contributors

Original software, build scripts, examples and documentation that contributors have the right to license are distributed under GNU General Public License version 3 only (SPDX-License-Identifier: GPL-3.0-only). The terms permit use, copying, study, modification and redistribution, including commercial use. Mark modifications and dates, retain notices and provide recipients with GPLv3 rights and complete corresponding source. The [license text](LICENSE) governs.

The program is provided as is, without warranty to the extent permitted by law, including implied warranties of merchantability or fitness for a particular purpose. Check actions against the manufacturer's requirements. Software emergency stop cannot replace the equipment's hardware safeguards.

Third-party dependencies, images, trademarks and models retain their respective rights. See [third-party notices](THIRD_PARTY_NOTICES.md). Creating a project does not automatically change rights in user JSON, screenshots or acquired data. Check ownership, permissions and source delivery obligations before distribution. The project adds no GPL exception for proprietary dependencies.
