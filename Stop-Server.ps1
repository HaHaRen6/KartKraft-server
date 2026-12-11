. (Join-Path $PSScriptRoot 'Common.ps1')
$profile = Get-KKCurrent 'server'
Write-KKText (Join-Path $profile 'STOP.request') 'Requested by Stop-Server.ps1'
Write-Host 'Stop requested for this package server only.'
