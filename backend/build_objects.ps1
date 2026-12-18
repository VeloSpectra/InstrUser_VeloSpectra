# SPDX-License-Identifier: GPL-3.0-only
param(
    [switch]$Setup,
    [switch]$Admin,
    [string]$Python = (Join-Path $PSScriptRoot ".venv\Scripts\python.exe")
)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
$oldSettings = $env:PYINSTALLER_CONFIG_DIR
$oldAdmin = $env:INSTRUSER_ADMIN
try {
    $app = "InstrUser_VeloSpectra"
    $py = $Python
    $version = & $py -B -c "from velo.product import VERSION; print(VERSION)"
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw "Invalid app version" }
    $stage = Join-Path $PSScriptRoot "build\$app-$version"
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $env:PYINSTALLER_CONFIG_DIR = $stage
    $env:INSTRUSER_ADMIN = [int]$Admin.IsPresent
    Copy-Item -LiteralPath "..\LICENSE" -Destination "..\frontend\legal\LICENSE.txt"
    Copy-Item -LiteralPath "..\THIRD_PARTY_NOTICES.md" -Destination "..\frontend\legal\THIRD_PARTY_NOTICES.txt"
    Copy-Item -LiteralPath "..\THIRD_PARTY_NOTICES.zh-CN.md" -Destination "..\frontend\legal\THIRD_PARTY_NOTICES.zh-CN.txt"
    & $py -B -X utf8 tools/languages.py
    if ($LASTEXITCODE -ne 0) { throw "Translation catalog validation failed" }
    & $py -B -X utf8 -m PyInstaller --noconfirm --workpath "$stage\work" --distpath "$stage\payload" "$app.spec" *> "$stage\pack.log"
    $rc = $LASTEXITCODE
    Get-Content "$stage\pack.log" -Tail 12
    if ($rc -ne 0) { throw "PyInstaller exited with $rc" }
    & $py -B -X utf8 tools/release.py prepare
    if ($LASTEXITCODE -ne 0) { throw "Failed to prepare release" }
    $options = @()
    if ($Setup) {
        $iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source
        if (!$iscc) { $iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe" }
        if (!(Test-Path -LiteralPath $iscc)) { $iscc = Join-Path ([Environment]::GetFolderPath("ProgramFilesX86")) "Inno Setup 6\ISCC.exe" }
        if (!(Test-Path -LiteralPath $iscc)) { throw "Inno Setup 6 not found" }
        & $iscc /Q "/DPayload=$stage\payload\$app" installer.iss
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
        $options += "--setup"
    }
    & $py -B -X utf8 tools/release.py checksums @options
    if ($LASTEXITCODE -ne 0) { throw "Checksum generation failed" }
} finally {
    $env:PYINSTALLER_CONFIG_DIR = $oldSettings
    $env:INSTRUSER_ADMIN = $oldAdmin
    Pop-Location
}
