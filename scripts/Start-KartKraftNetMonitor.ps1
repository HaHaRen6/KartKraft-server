[CmdletBinding()]
param([string] $ReplayFile, [string] $GameProfile)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$state = Join-Path $projectRoot 'runs\net-monitor'
New-Item -ItemType Directory -Path $state -Force | Out-Null
$python = Join-Path $projectRoot 'runtime\python.exe'
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (Test-Path -LiteralPath $pythonw) { $python = $pythonw }
$script = Join-Path $projectRoot 'work\kartkraft_net_monitor_ui.py'
$arguments = '"{0}"' -f $script
if ($GameProfile) {
    $resolvedProfile = (Resolve-Path -LiteralPath $GameProfile).Path
    if ($resolvedProfile.Contains('"')) { throw 'Invalid profile path.' }
    $arguments += ' --profile "{0}"' -f $resolvedProfile
}
if ($ReplayFile) {
    $resolved = (Resolve-Path -LiteralPath $ReplayFile).Path
    if ($resolved.Contains('"')) { throw 'Invalid replay path.' }
    $arguments += ' --replay "{0}"' -f $resolved
}
# Visible window explicitly requested by the user. Internal discovery is hidden.
$run = [guid]::NewGuid().ToString('N')
$process = Start-Process -FilePath $python -ArgumentList $arguments -WindowStyle Normal -PassThru `
    -RedirectStandardOutput (Join-Path $state ($run+'.stdout.txt')) `
    -RedirectStandardError (Join-Path $state ($run+'.stderr.txt'))
Write-Host ('Network monitor launch PID: '+$process.Id)
Write-Host ('Read-only telemetry: '+$state)
