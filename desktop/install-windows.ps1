# Install a verified Focus Time release for the current Windows user.
[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$Sha256
)

$ErrorActionPreference = 'Stop'
$setup = Get-Item -LiteralPath $Installer
if ($setup.Name -notlike '*_x64-setup.exe' -or (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash -ne $Sha256) {
    throw 'Expected the published Windows installer and its SHA-256.'
}
$version = $setup.VersionInfo.ProductVersion
if ($setup.VersionInfo.ProductName -ne 'Focus Time' -or !$version) {
    throw 'Expected a versioned Focus Time installer.'
}

$target = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Focus Time'
$exe = Join-Path $target 'focus-time.exe'
$uninstall = Join-Path $target 'uninstall.exe'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Focus Time'
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
function Get-FocusLogin {
    if (Test-Path -LiteralPath $run) { (Get-Item -LiteralPath $run).GetValue('Focus Time') }
}
function Test-FocusRegistration {
    $app = Get-ItemProperty -LiteralPath $key
    return $app.InstallLocation -eq ('"' + $target + '"') -and $app.UninstallString -eq ('"' + $uninstall + '"')
}

if ((Test-Path -LiteralPath $target) -and ((Get-Item -LiteralPath $target -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw 'The install directory must not be a link or junction.'
}
if (Test-Path -LiteralPath $key) {
    if (!(Test-FocusRegistration)) {
        throw 'Existing installation is elsewhere. Back up, uninstall keeping data, then reinstall. See docs/OPERATIONS.md.'
    }
} elseif (Test-Path -LiteralPath $target) {
    if (Get-ChildItem -LiteralPath $target -Force) { throw 'Unexpected files in an unregistered install directory.' }
}
$login = Get-FocusLogin
if ($null -ne $login -and $login -ne ('"' + $exe + '" --background')) {
    throw 'Check the existing Focus Time login command before installation.'
}
if (Get-Process -Name focus-time,focus-time-capture -ErrorAction SilentlyContinue) {
    throw 'Exit Focus Time and its previews before installation.'
}

if (!$PSCmdlet.ShouldProcess($target, "Install Focus Time $version")) { return }
# NSIS requires /D last and unquoted, including paths with spaces.
$process = Start-Process -FilePath $setup.FullName -ArgumentList ('/S /D=' + $target) -Wait -PassThru
if ($process.ExitCode -ne 0) { throw "Focus Time installer exited $($process.ExitCode)." }
if (!(Test-FocusRegistration) -or (Get-ItemPropertyValue -LiteralPath $key -Name DisplayVersion) -ne $version -or
    (Get-Item -LiteralPath $exe).VersionInfo.ProductVersion -ne $version -or
    !(Test-Path -LiteralPath $uninstall -PathType Leaf) -or
    !(Test-Path -LiteralPath (Join-Path $target 'focus-time-capture.exe') -PathType Leaf) -or
    (Get-Item -LiteralPath 'HKCU:\Software\mingll\Focus Time').GetValue('') -ne $target -or
    (Get-FocusLogin) -ne $login) {
    throw 'Verify installation, update path and login settings before starting Focus Time.'
}
"Installed Focus Time $version in $target"
