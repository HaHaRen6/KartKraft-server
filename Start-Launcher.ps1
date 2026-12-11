$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'runtime\pythonw.exe'
$script = Join-Path $PSScriptRoot 'work\server_launcher.py'
Start-Process -FilePath $python -ArgumentList ('"{0}"' -f $script) -WorkingDirectory $PSScriptRoot -WindowStyle Hidden | Out-Null
