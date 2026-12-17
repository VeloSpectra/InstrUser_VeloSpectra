# SPDX-License-Identifier: GPL-3.0-only
param([switch]$NoAdmin, [switch]$Setup)
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "build_objects.ps1") -Admin:(!$NoAdmin) -Setup:$Setup
