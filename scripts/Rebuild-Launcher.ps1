$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) {
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
}
if (-not (Test-Path -LiteralPath $compiler)) { throw 'Install the .NET Framework C# compiler before rebuilding the launcher.' }
$buildRoot = Join-Path $projectRoot 'dev\local-evidence\build'
[IO.Directory]::CreateDirectory($buildRoot) | Out-Null
$builtExe = Join-Path $buildRoot 'KartKraftServer.exe'
& $compiler /nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001 /reference:System.Windows.Forms.dll ("/out:" + $builtExe) (Join-Path $projectRoot 'work\KartKraftServer.cs')
if ($LASTEXITCODE -ne 0) { throw 'C# launcher compilation failed.' }
Copy-Item -LiteralPath $builtExe -Destination (Join-Path $projectRoot 'KartKraftServer.exe') -Force
Write-Host 'Launcher rebuilt. Refresh SHA256SUMS.txt with runtime\python.exe dev\manifest.py.'
