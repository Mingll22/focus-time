$ErrorActionPreference = 'Stop'
$focusUrl = 'http://127.0.0.1:8765'
$focusStatus = Invoke-RestMethod "$focusUrl/api/status" -TimeoutSec 3
if ($focusStatus.app -ne 'focus-time') { throw 'This is not a Focus Time service.' }
Invoke-RestMethod "$focusUrl/api/stop" -Method Post -ContentType 'application/json' -Body '{}' | Out-Null
Write-Host 'Focus Time is stopping; event logs are preserved.'
