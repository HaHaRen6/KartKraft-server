$ErrorActionPreference = 'Stop'
$kkPackage = Split-Path -Parent $PSScriptRoot
$kkPython = Join-Path $kkPackage 'runtime\python.exe'
$kkSettingsPath = Join-Path $kkPackage 'settings.json'
if (-not (Test-Path -LiteralPath $kkSettingsPath -PathType Leaf)) {
    $kkSettingsPath = Join-Path $kkPackage 'settings.example.json'
}
$kkSettings = Get-Content -LiteralPath $kkSettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json

function Write-KKText([string]$Path, [string]$Text) {
    [IO.Directory]::CreateDirectory((Split-Path -Parent $Path)) | Out-Null
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding($false)))
}
function Resolve-KKGame {
    $candidates = New-Object 'System.Collections.Generic.List[string]'
    if ($kkSettings.GameExe) { $candidates.Add([string]$kkSettings.GameExe) }
    $steamRoots = @()
    foreach ($key in @('HKCU:\Software\Valve\Steam', 'HKLM:\SOFTWARE\WOW6432Node\Valve\Steam')) {
        $v = Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue
        if ($v.SteamPath) { $steamRoots += $v.SteamPath }
        if ($v.InstallPath) { $steamRoots += $v.InstallPath }
    }
    foreach ($steam in @($steamRoots | Select-Object -Unique)) {
        $libraries = @($steam)
        $vdf = Join-Path $steam 'steamapps\libraryfolders.vdf'
        if (Test-Path -LiteralPath $vdf) {
            $raw = Get-Content -LiteralPath $vdf -Raw
            foreach ($m in [regex]::Matches($raw, '"path"\s+"([^"]+)"')) {
                $libraries += $m.Groups[1].Value.Replace('\\','\')
            }
        }
        foreach ($lib in $libraries) {
            $candidates.Add((Join-Path $lib 'steamapps\common\KartKraft\project_k\Binaries\Win64\project_k-Win64-Shipping.exe'))
        }
    }
    foreach ($drive in Get-PSDrive -PSProvider FileSystem) {
        $candidates.Add((Join-Path $drive.Root 'SteamLibrary\steamapps\common\KartKraft\project_k\Binaries\Win64\project_k-Win64-Shipping.exe'))
    }
    $exe = $candidates | Where-Object {Test-Path -LiteralPath $_ -PathType Leaf} | Select-Object -First 1
    if (-not $exe) { throw 'KartKraft not found. Set GameExe in settings.json to the Shipping executable.' }
    $sha256 = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($exe)
        try {
            $hash = [BitConverter]::ToString($sha256.ComputeHash($stream)).Replace('-','').ToLowerInvariant()
        } finally {
            $stream.Dispose()
        }
    } finally {
        $sha256.Dispose()
    }
    if ($hash -ne 'd31b63c429d5e9d879e552860a601dfab953a2ce6fb941effd6562ac2b618839') {
        throw 'Unsupported game build. This package supports Steam build 10203351 only.'
    }
    return [IO.Path]::GetFullPath($exe)
}
function New-KKProfile([string]$Role) {
    $path = Join-Path $kkPackage ('runs\' + $Role + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,6))
    [IO.Directory]::CreateDirectory((Join-Path $path 'Saved\Config\WindowsNoEditor')) | Out-Null
    return $path
}
function Copy-KKLocalPreferences([string]$Profile) {
    $source = Join-Path $env:LOCALAPPDATA 'project_k\Saved\Config\WindowsNoEditor'
    $dest = Join-Path $Profile 'Saved\Config\WindowsNoEditor'
    foreach ($name in @('Input.ini','GameUserSettings.ini','Preferences.ini')) {
        $file = Join-Path $source $name
        if (Test-Path -LiteralPath $file) { Copy-Item -LiteralPath $file -Destination (Join-Path $dest $name) }
    }
}
function Save-KKCurrent([string]$Role, [string]$Profile) {
    Write-KKText (Join-Path $kkPackage ('runs\current-' + $Role + '.json')) (@{profile=$Profile} | ConvertTo-Json)
}
function Get-KKCurrent([string]$Role) {
    $file = Join-Path $kkPackage ('runs\current-' + $Role + '.json')
    if (-not (Test-Path -LiteralPath $file)) { throw ('No ' + $Role + ' has been started from this package.') }
    $path = [IO.Path]::GetFullPath((Get-Content $file -Raw -Encoding UTF8 | ConvertFrom-Json).profile)
    $root = [IO.Path]::GetFullPath((Join-Path $kkPackage 'runs')) + '\'
    if (-not $path.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) { throw 'Profile is outside this package.' }
    return $path
}
function Start-KKGame([string]$Exe, [string]$Profile, [string]$Extra = '') {
    if ($Profile.Contains('"')) { throw 'Invalid profile path.' }
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $Exe
    $info.WorkingDirectory = Split-Path -Parent $Exe
    $info.UseShellExecute = $false
    $info.Arguments = 'project_k -UserDir="' + $Profile + '" ' + $Extra
    $info.EnvironmentVariables['SteamAppId'] = '406350'
    $info.EnvironmentVariables['SteamGameId'] = '406350'
    $p = [Diagnostics.Process]::Start($info)
    Write-Host ('Game started, PID=' + $p.Id)
    Write-Host ('Profile: ' + $Profile)
}
function New-KKGuest([string]$Address, [int]$Port) {
    $launch = & (Join-Path $kkPackage 'scripts\New-KartKraftGuestAuto.ps1') -Address $Address -Port $Port -OutputRoot (Join-Path $kkPackage 'runs')
    if ($launch -notmatch '^-UserDir="([^"]+)"$') { throw 'Identity generator did not return one valid profile.' }
    $profile = $Matches[1]
    Copy-KKLocalPreferences $profile
    Write-KKText (Join-Path $profile 'Saved\Config\WindowsNoEditor\Engine.ini') "[Core.Log]`nLogTaskSystem=Verbose`nLogNet=Verbose`n"
    return $profile
}
function Start-KKWatch {
    $state = Join-Path $kkPackage 'runs\host-watch'
    [IO.Directory]::CreateDirectory($state) | Out-Null
    $stop = Join-Path $state 'stop.request'
    if (Test-Path -LiteralPath $stop) { Remove-Item -LiteralPath $stop }
    $script = Join-Path $kkPackage 'work\watch-kartkraft-host.py'
    $args = '"{0}" --state-root "{1}" --profile-root "{2}"' -f $script,$state,(Join-Path $kkPackage 'runs')
    $tag = [guid]::NewGuid().ToString('N')
    Start-Process -FilePath $kkPython -ArgumentList $args -WindowStyle Hidden -RedirectStandardOutput (Join-Path $state ($tag+'.out.txt')) -RedirectStandardError (Join-Path $state ($tag+'.err.txt')) | Out-Null
}
