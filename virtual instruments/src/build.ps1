# Build the five standalone simulators with Python, Tk, Pillow and PyInstaller.
param([string]$Python = (Join-Path $PSScriptRoot "..\..\backend\.venv\Scripts\python.exe"))
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    # PyInstaller can exit successfully even when its tkinter hook excludes the GUI.
    & $Python -c "import tkinter as tk; print('Tcl', tk.Tcl().eval('info patchlevel'))"
    if ($LASTEXITCODE -ne 0) { throw "Check Python, TCL_LIBRARY and TK_LIBRARY. Tcl initialization failed." }
    & $Python make_icons.py
    if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }
    $checkRuntime = @"
import sys
from pathlib import PureWindowsPath
from PyInstaller.archive.readers import CArchiveReader

archive = CArchiveReader(sys.argv[1])
files = {PureWindowsPath(n).name.lower() for n in archive.toc}
missing = {'_tkinter.pyd', 'init.tcl', 'tk.tcl'} - files
if missing:
    sys.exit('Missing runtime files: ' + ', '.join(sorted(missing)))
"@
    $apps = [ordered]@{
      "spectrometer"  = "Spectrometer";
      "beam_profiler" = "Beam Profiler";
      "motion_stage"  = "Motion Stage";
      "cryo_stage"    = "Cryo Stage";
      "magnet"        = "Magnet Controller"
    }
    $out = Split-Path $PSScriptRoot -Parent
    foreach ($k in $apps.Keys) {
      $name = $apps[$k]
      & $Python -m PyInstaller "$k.py" --name $name --onefile --windowed --noconfirm --clean `
          --icon "$PSScriptRoot\icons\$k.ico" --distpath $out --workpath "build" --specpath "build" `
          --exclude-module numpy --exclude-module PIL --exclude-module matplotlib
      if ($LASTEXITCODE -ne 0) { throw "Failed to build $name" }
      & $Python -c $checkRuntime (Join-Path $out "$name.exe")
      if ($LASTEXITCODE -ne 0) { throw "$name.exe is missing Tcl/Tk. Do not distribute it." }
      "{0}.exe  {1:N1} MB" -f $name, ((Get-Item (Join-Path $out "$name.exe")).Length / 1MB)
    }
} finally {
    Pop-Location
}
