param(
    [string]$PythonPath = '.venv-win\Scripts\python.exe',
    [switch]$SelfTest
)

$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    foreach ($required in @($PythonPath, 'models\pose.pt', 'models\ball.pt')) {
        if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
            throw "Missing $required. See docs/windows-app.md."
        }
    }
    & $PythonPath -B -X utf8 server/scripts/export_desktop_models.py
    if ($LASTEXITCODE -ne 0) { throw 'OpenVINO model export failed.' }
    & $PythonPath -B -X utf8 -m PyInstaller --noconfirm --distpath outputs\windows --workpath outputs\build scripts\desktop.spec
    if ($LASTEXITCODE -ne 0) { throw 'Windows build failed.' }
    $exe = (Resolve-Path -LiteralPath 'outputs\windows\StrikeZone.exe').Path
    if ($SelfTest) {
        $report = "outputs\desktop-check-$([guid]::NewGuid().ToString('N')).json"
        $process = Start-Process -FilePath $exe -ArgumentList @('--self-test', $report) -Wait -PassThru -WindowStyle Hidden
        if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $report)) {
            throw "Desktop check failed. See $report and %LOCALAPPDATA%\StrikeZoneABS\check.log."
        }
        $result = Get-Content -LiteralPath $report -Encoding UTF8 -Raw | ConvertFrom-Json
        if (-not $result.ok) { throw "Desktop check failed. See $report." }
        Write-Output $result
    }
    Write-Output $exe
} finally {
    Pop-Location
}
