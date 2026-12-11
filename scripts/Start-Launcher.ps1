$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot 'runtime\pythonw.exe'
$script = Join-Path $projectRoot 'work\server_launcher.py'
Start-Process -FilePath $python -ArgumentList ('"{0}"' -f $script) -WorkingDirectory $projectRoot -WindowStyle Hidden | Out-Null
