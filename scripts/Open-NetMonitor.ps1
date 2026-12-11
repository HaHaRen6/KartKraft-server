[CmdletBinding()]
param([switch]$Client)
. (Join-Path $PSScriptRoot 'Common.ps1')
$role = if ($Client) {'client'} elseif ($kkSettings.Mode -eq 'Dedicated') {'server'} else {'host'}
$profile = Get-KKCurrent $role
& (Join-Path $PSScriptRoot 'Start-KartKraftNetMonitor.ps1') -GameProfile $profile
