[CmdletBinding()]
param([switch]$CheckOnly)
. (Join-Path $PSScriptRoot 'Common.ps1')
$exe = Resolve-KKGame
if ($CheckOnly) { Write-Host ('Preflight OK: ' + $exe); exit 0 }
$server = Get-KKCurrent 'server'
$readyFile = Join-Path $server 'ready.json'
if (-not (Test-Path -LiteralPath $readyFile)) { throw 'Server is not ready. Start-Server.cmd must display SERVER READY first.' }
$ready = Get-Content $readyFile -Raw -Encoding UTF8 | ConvertFrom-Json
$listenAddress = if ($ready.listen_address) { [string]$ready.listen_address } else { '127.0.0.1' }
$port = 18886
if ($null -ne $ready.port -and
    (-not [int]::TryParse([string]$ready.port, [ref]$port) -or $port -lt 1 -or $port -gt 65535)) {
    throw 'The ready server reports an invalid UDP port.'
}
$process = Get-CimInstance Win32_Process -Filter ("ProcessId=" + [int]$ready.pid) -ErrorAction SilentlyContinue
if (-not $process -or -not $process.CommandLine -or $process.CommandLine.IndexOf($server, [StringComparison]::OrdinalIgnoreCase) -lt 0) { throw 'The ready server has exited. Start a new server first.' }
if (-not (Get-NetUDPEndpoint -LocalPort $port -ErrorAction SilentlyContinue | Where-Object {$_.OwningProcess -eq $ready.pid -and $_.LocalAddress -eq $listenAddress})) { throw 'Server endpoint is not ready.' }
$guestPrefix = Join-Path $kkPackage 'runs\Guest-'
$existing = @(Get-CimInstance Win32_Process -Filter "Name='project_k-Win64-Shipping.exe'" | Where-Object {$_.CommandLine -and $_.CommandLine.IndexOf($guestPrefix, [StringComparison]::OrdinalIgnoreCase) -ge 0})
if ($existing.Count) { throw 'A client from this package is already running. Close it before starting another.' }
$address = if ($listenAddress -eq '0.0.0.0') { '127.0.0.1' } else { $listenAddress }
$profile = New-KKGuest $address $port
Save-KKCurrent 'client' $profile
Start-KKGame $exe $profile '-EnableGRPC=false'
