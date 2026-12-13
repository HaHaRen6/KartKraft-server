[CmdletBinding()]
param(
    [string] $Address = '127.0.0.1',
    [ValidateRange(1, 65535)] [int] $Port = 18886,
    [string] $LogDirectory = (Join-Path $env:LOCALAPPDATA 'project_k\Saved\Logs'),
    [string] $OutputRoot = (Join-Path (Split-Path -Parent $PSScriptRoot) 'runs')
)

$ErrorActionPreference = 'Stop'
$parsedAddress = $null
if ($Address -notmatch '^\d{1,3}(\.\d{1,3}){3}$' -or
    -not [Net.IPAddress]::TryParse($Address, [ref] $parsedAddress) -or
    $Address -ne $parsedAddress.ToString() -or
    $parsedAddress.GetAddressBytes()[0] -notin (1..223)) {
    throw 'Supply a valid IPv4 host address.'
}

# Only normal local-play logs, never another guest's copied profile or join URL.
# Play once normally with the intended Steam account before using old backups.
$files = @(Get-ChildItem -LiteralPath $LogDirectory -Filter 'project_k*.log' -File -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending)
$travel = $null
$source = $null
foreach ($file in $files) {
    $record = Select-String -LiteralPath $file.FullName -Encoding UTF8 -Pattern 'LogNet: Browse: /Game/.*\?PlayerID=' |
        Select-Object -Last 1
    if ($record) {
        $travel = $record.Line
        $source = $file.FullName
        break
    }
}
if (-not $travel) {
    throw 'No solo identity found. Clear Steam launch options, drive the selected class in solo practice with your account, exit, then retry.'
}
$keys = 'PlayerID|PlayerDisplayName|VehicleEntityID|AvatarEntityID|TeamEntityID|DroneEntityID|SelectedVehicleConfiguration|SelectedAvatarConfiguration|SelectedTeamHQConfiguration|SelectedDroneConfiguration|PreferredRaceNumber|BackendSourceHash'
$options = [ordered]@{}
foreach ($m in [regex]::Matches($travel, '\?(' + $keys + ')=([^?\r\n]*)')) {
    $options[$m.Groups[1].Value] = $m.Groups[2].Value
}
$playerGuid = [guid]::Empty
if (-not [guid]::TryParse($options['PlayerID'], [ref] $playerGuid) -or $playerGuid -eq [guid]::Empty) {
    throw 'Latest solo identity is invalid; no profile created. Drive solo again with your account.'
}
$identity = ($options.GetEnumerator() | ForEach-Object { '?{0}={1}' -f $_.Key, $_.Value }) -join ''
$profile = [IO.Path]::GetFullPath((Join-Path $OutputRoot ('Guest-' + [guid]::NewGuid().ToString('N'))))
$config = Join-Path $profile 'Saved\Config\WindowsNoEditor'
New-Item -ItemType Directory -Path $config | Out-Null
$ini = @('[/Script/project_k.BDGameInstance]', ('MainMenuLevelName={0}:{1}{2}' -f $Address, $Port, $identity))
$utf8 = New-Object Text.UTF8Encoding($false)
[IO.File]::WriteAllLines((Join-Path $config 'Game.ini'), $ini, $utf8)
$launch = '-UserDir="{0}" -EnableGRPC=false' -f $profile
[IO.File]::WriteAllText((Join-Path $profile 'launch-options.txt'), $launch, $utf8)
Write-Host ('Identity source: ' + $source)
Write-Host 'Copy the following line into Steam launch options:'
$launch
