$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
& (Join-Path $projectRoot 'runtime\python.exe') (Join-Path $projectRoot 'dev\run_tests.py')
if ($LASTEXITCODE -ne 0) { throw 'Launcher regression tests failed.' }
