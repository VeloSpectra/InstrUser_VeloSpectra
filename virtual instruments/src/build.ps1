# 把 5 个模拟仪器分别打包成单文件 EXE，输出到上一级目录（virtual instruments\）。
# 用法：powershell -ExecutionPolicy Bypass -File build.ps1
# 需要装有 PyInstaller 和 Pillow 的 Python；默认借用 backend 的虚拟环境。
param([string]$Python = (Join-Path $PSScriptRoot "..\..\backend\.venv\Scripts\python.exe"))
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    # PyInstaller can exit successfully even when its tkinter hook excludes the GUI.
    & $Python -c "import tkinter as tk; print('Tcl', tk.Tcl().eval('info patchlevel'))"
    if ($LASTEXITCODE -ne 0) { throw "无法初始化 Tcl/Tk，请检查 Python 安装和 TCL_LIBRARY、TK_LIBRARY 路径。" }
    & $Python make_icons.py
    if ($LASTEXITCODE -ne 0) { throw "生成图标失败" }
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
      "spectrometer"  = "光谱仪";
      "beam_profiler" = "光斑分析仪";
      "motion_stage"  = "运动台";
      "cryo_stage"    = "冷台";
      "magnet"        = "磁场控制器"
    }
    $out = Split-Path $PSScriptRoot -Parent
    foreach ($k in $apps.Keys) {
      $name = $apps[$k]
      & $Python -m PyInstaller "$k.py" --name $name --onefile --windowed --noconfirm --clean `
          --icon "$PSScriptRoot\icons\$k.ico" --distpath $out --workpath "build" --specpath "build" `
          --exclude-module numpy --exclude-module PIL --exclude-module matplotlib
      if ($LASTEXITCODE -ne 0) { throw "打包 $name 失败" }
      & $Python -c $checkRuntime (Join-Path $out "$name.exe")
      if ($LASTEXITCODE -ne 0) { throw "$name.exe 缺少 Tcl/Tk 运行文件，请勿分发。" }
      "{0}.exe  {1:N1} MB" -f $name, ((Get-Item (Join-Path $out "$name.exe")).Length / 1MB)
    }
} finally {
    Pop-Location
}
