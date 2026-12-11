[CmdletBinding()]
param(
    [switch]$CheckOnly,
    [ValidateRange(8,1200)][int]$RunSeconds = 1200,
    [string]$RunName,
    [string]$ListenAddress,
    [ValidateRange(1,65535)][int]$Port = 18886,
    [ValidateSet('practice','race')][string]$SessionMode
)
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
. (Join-Path $PSScriptRoot 'Common.ps1')
$exe = Resolve-KKGame
$kkCatalog = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'work\content_catalog.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($kkSettings.Track -notin @($kkCatalog.tracks.id)) { throw 'Select a track from the installed content catalog.' }
if (-not $kkSettings.VehicleClass) { $kkSettings | Add-Member NoteProperty VehicleClass 'KA100' -Force }
if ($null -eq $kkSettings.Collisions) { $kkSettings | Add-Member NoteProperty Collisions $true -Force }
if (-not $kkSettings.TickRate) { $kkSettings | Add-Member NoteProperty TickRate 30 -Force }
if ($kkSettings.VehicleClass -notin @($kkCatalog.vehicles.id) -or $kkSettings.Collisions -isnot [bool] -or [int]$kkSettings.TickRate -notin @(30,45,60)) { throw 'Invalid vehicle, collision or Tick setting.' }
if (-not $PSBoundParameters.ContainsKey('SessionMode')) {
    $SessionMode = if ($null -eq $kkSettings.SessionMode) { 'practice' } else { [string]$kkSettings.SessionMode }
}
$SessionMode = $SessionMode.ToLowerInvariant()
$sessionArgs = switch ($SessionMode) {
    'practice' {
        if ([int]$kkSettings.PracticeSeconds -notin (180..900)) { throw 'PracticeSeconds must be 180-900.' }
        '--practice-seconds', [int]$kkSettings.PracticeSeconds
    }
    'race' {
        $waitSeconds = 90
        $lapCount = 3
        $minimumDrivers = 0
        if ($null -ne $kkSettings.RaceWaitSeconds -and
            (-not [int]::TryParse([string]$kkSettings.RaceWaitSeconds, [ref]$waitSeconds) -or $waitSeconds -notin (30..300))) {
            throw 'RaceWaitSeconds must be 30-300.'
        }
        if ($null -ne $kkSettings.RaceLaps -and
            (-not [int]::TryParse([string]$kkSettings.RaceLaps, [ref]$lapCount) -or $lapCount -notin (1..99))) {
            throw 'RaceLaps must be 1-99.'
        }
        if ($null -ne $kkSettings.RaceMinDrivers -and
            (-not [int]::TryParse([string]$kkSettings.RaceMinDrivers, [ref]$minimumDrivers) -or $minimumDrivers -notin (0..24))) {
            throw 'RaceMinDrivers must be 0-24.'
        }
        '--session-mode', 'race', '--pre-race-seconds', $waitSeconds, '--race-laps', $lapCount, '--race-min-drivers', $minimumDrivers
    }
    default { throw 'SessionMode must be practice or race.' }
}
if (-not $PSBoundParameters.ContainsKey('ListenAddress')) {
    $ListenAddress = if ($null -eq $kkSettings.ListenAddress) { '0.0.0.0' } else { [string]$kkSettings.ListenAddress }
}
if (-not $PSBoundParameters.ContainsKey('Port') -and $null -ne $kkSettings.ListenPort) {
    $configuredPort = 0
    if (-not [int]::TryParse([string]$kkSettings.ListenPort, [ref]$configuredPort) -or
        $configuredPort -lt 1 -or $configuredPort -gt 65535) {
        throw 'ListenPort must be an integer from 1 to 65535.'
    }
    $Port = $configuredPort
}
$parsedAddress = $null
if ($listenAddress -notmatch '^\d{1,3}(\.\d{1,3}){3}$' -or
    -not [Net.IPAddress]::TryParse($listenAddress, [ref]$parsedAddress) -or
    $listenAddress -ne $parsedAddress.ToString() -or
    ($listenAddress -ne '0.0.0.0' -and $parsedAddress.GetAddressBytes()[0] -notin (1..223))) {
    throw 'ListenAddress must be the server computer IPv4 address or 0.0.0.0 for all IPv4 adapters.'
}
if ($CheckOnly) {
    & $kkPython (Join-Path $PSScriptRoot 'work\probe-kartkraft-dedicated.py') --name preflight --apply --listen-address $listenAddress --port $Port --check-bind
    if ($LASTEXITCODE -ne 0) { throw 'Server UDP bind check failed.' }
    Write-Host ('Preflight OK: ' + $exe)
    exit 0
}
if (Get-NetUDPEndpoint -LocalPort $Port -ErrorAction SilentlyContinue) { throw "UDP $Port is already in use. Stop the previous server first." }
$name = $RunName
if (-not $name) { $name = 'server-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,6) }
if ($name -notmatch '^server-[A-Za-z0-9-]{1,80}$') { throw 'Invalid server run name.' }
Write-Host ('Starting '+$kkSettings.Track+' dedicated server. Steam must already be logged in.')
Write-Host 'Wait for SERVER READY before starting the client or stopping this run with Stop-Server.cmd.'
$collisionMode = if ($kkSettings.Collisions) {'on'} else {'off'}
& $kkPython (Join-Path $PSScriptRoot 'work\probe-kartkraft-dedicated.py') --name $name --game-exe $exe --output-root (Join-Path $PSScriptRoot 'runs') --apply --publish-current-server --steam-app-id --warm-audio-cache --repair-register-task --trace-grid --repair-late-grid --enable-remote-prediction --track $kkSettings.Track --vehicle-class $kkSettings.VehicleClass --collisions $collisionMode --tick-rate $kkSettings.TickRate --listen-address $listenAddress --port $Port --seconds $RunSeconds @sessionArgs
if ($LASTEXITCODE -ne 0) { throw 'Server runner failed. Inspect its events.jsonl and server.log.' }
