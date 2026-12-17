# 在 backend 目录运行。前端测试使用 Node.js 和 jsdom 26（仅开发依赖）。
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = "1"
$py = ".\.venv\Scripts\python.exe"
foreach ($test in @("test_flow_p0.cjs", "test_editor_phase1.cjs")) {
    node "tests/$test"
    if ($LASTEXITCODE -ne 0) {throw "$test failed"}
}
foreach ($test in @("test_phase1", "run_latch", "run_errmon", "run_recv")) {
    $lines = & $py -B "tests/$test.py" 2>&1
    $code = $LASTEXITCODE
    $lines | Select-Object -Last 6
    if ($code -ne 0 -or ($test -ne "test_phase1" -and !($lines -match "全部：\s*通过"))) {
        $lines | Write-Output
        throw "$test failed"
    }
}
Write-Output "PASS phase 1"

