$ErrorActionPreference = 'Stop'
$focusUrl = 'http://127.0.0.1:8765'
try {
    $focusExisting = Invoke-RestMethod "$focusUrl/api/status" -TimeoutSec 2
} catch {
    $focusExisting = $null
}
if ($focusExisting) {
    if ($focusExisting.app -ne 'focus-time') { throw 'Port 8765 is occupied by another application.' }
    Write-Host "Focus Time is already running: $focusUrl"
    exit 0
}
$focusPython = (Get-Command python -ErrorAction Stop).Source
$focusPythonW = Join-Path (Split-Path $focusPython) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $focusPythonW)) { throw 'pythonw.exe was not found. Install Python 3.10+.' }
$focusProcess = Start-Process -FilePath $focusPythonW -ArgumentList @('-m', 'focus.server') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
for ($focusAttempt = 0; $focusAttempt -lt 20; $focusAttempt++) {
    Start-Sleep -Milliseconds 250
    if ($focusProcess.HasExited) { throw 'Startup failed. See data/service.log.' }
    try {
        $focusStatus = Invoke-RestMethod "$focusUrl/api/status" -TimeoutSec 1
        if ($focusStatus.app -eq 'focus-time') {
            Write-Host "Focus Time is running: $focusUrl"
            exit 0
        }
    } catch { }
}
throw 'Startup timed out. See data/service.log.'
