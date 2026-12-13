[CmdletBinding()]
param()
. (Join-Path $PSScriptRoot 'Common.ps1')
$profile = Get-KKCurrent 'server'
& (Join-Path $PSScriptRoot 'Start-KartKraftNetMonitor.ps1') -GameProfile $profile
