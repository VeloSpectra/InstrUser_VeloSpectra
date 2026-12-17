# -*- mode: python ; coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
import os
import sys
from pathlib import Path, PureWindowsPath
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
name = "InstrUser_VeloSpectra"
sys.path.insert(0, str(root / "tools"))
from frontend_files import frontend_files

datas = [(str(f), str(f.parent.relative_to(root.parent))) for f in frontend_files(root.parent)]
binaries, hiddenimports = [], ["clr"]
for package in ("rapidocr", "webview"):
    files, libs, imports = collect_all(package)
    datas += files
    binaries += libs
    hiddenimports += imports

a = Analysis([str(root / "main.py")], pathex=[str(root)], binaries=binaries,
             datas=datas, hiddenimports=hiddenimports)

# cv2 hooks can register the OpenCV video plugin as either data or a binary.
# Filter only this optional DLL. Never change the wheel in the build environment.
def without_video_plugin(entries):
    for entry in entries:
        paths = (PureWindowsPath(str(s)).name.lower() for s in entry[:2])
        if any(p.startswith("opencv_videoio_ffmpeg") and p.endswith(".dll") for p in paths):
            print("Omitting OpenCV FFmpeg plugin:", entry[0])
            continue
        yield entry

a.binaries = list(without_video_plugin(a.binaries))
a.datas = list(without_video_plugin(a.datas))
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False,
          uac_admin=os.environ.get("INSTRUSER_ADMIN") == "1",
          version=str(root / "version_info.txt"), icon=[str(root / (name + ".ico"))])
coll = COLLECT(exe, a.binaries, a.datas, name=name)
