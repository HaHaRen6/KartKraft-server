. (Join-Path $PSScriptRoot 'Common.ps1')
& $kkPython (Join-Path $PSScriptRoot 'work\check-package.py')
if ($LASTEXITCODE -ne 0) { throw 'Bundled runtime verification failed.' }
$exe = Resolve-KKGame
Write-Host ('Supported game found: ' + $exe)
Write-Host 'Check passed. No game was started.'
