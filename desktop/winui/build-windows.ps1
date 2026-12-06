[CmdletBinding()]
param(
    [string]$DotNet = 'dotnet.exe',
    [string]$MakeNsis,
    [string]$Output,
    [switch]$PublishOnly
)

[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
$desktop = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$root = Split-Path $desktop -Parent
if (!$Output) { $Output = Join-Path $root '.runtime\winui-package' }
$Output = [IO.Path]::GetFullPath($Output)
if (!$MakeNsis -and !$PublishOnly) { $MakeNsis = (Get-Command makensis.exe).Source }
$flagsBefore = $env:CARGO_ENCODED_RUSTFLAGS
$certificateBefore = $env:DOTNET_GENERATE_ASPNET_CERTIFICATE
$staging = Join-Path $Output ('stage-' + [guid]::NewGuid().ToString('N'))
$payload = Join-Path $staging 'app'
New-Item -ItemType Directory -Path $payload -Force | Out-Null
try {
    $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
    $cargoRoot = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE '.cargo' }
    $sysroot = & rustc --print sysroot
    if ($LASTEXITCODE -ne 0) { throw 'Rust MSVC x64 is required' }
    $env:CARGO_ENCODED_RUSTFLAGS = @(
        "--remap-path-prefix=$root=/src/focus-time",
        "--remap-path-prefix=$cargoRoot=/cargo",
        "--remap-path-prefix=$sysroot=/rust",
        "-Ctarget-feature=+crt-static"
    ) -join [char]31
    & cargo build --locked --release --target x86_64-pc-windows-msvc --manifest-path (Join-Path $desktop 'Cargo.toml') -p focus-time-winui
    if ($LASTEXITCODE -ne 0) { throw "Rust build exited $LASTEXITCODE" }
    $target = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $desktop 'target' }
    $rust = Join-Path $target 'x86_64-pc-windows-msvc\release\focus_time_winui.dll'
    $project = Join-Path $PSScriptRoot 'App\FocusTime.WinUI.csproj'
    $buildArgs = @($project, '-c', 'Release', '-r', 'win-x64', '-p:RestoreLockedMode=true',
        "-p:FocusRustDll=$rust", "-p:PathMap=$root=/_/focus-time")
    & $DotNet build @buildArgs
    if ($LASTEXITCODE -ne 0) { throw "WinUI build exited $LASTEXITCODE" }
    & $DotNet publish @buildArgs --no-build --self-contained true -o $payload
    if ($LASTEXITCODE -ne 0) { throw "WinUI publish exited $LASTEXITCODE" }

    # The WinUI PRI produced by Build is needed for XBF resource lookup in an
    # unpackaged app. Publish can omit it when the target directory differs.
    $projectPri = Join-Path $PSScriptRoot 'App\bin\Release\net10.0-windows10.0.19041.0\win-x64\FocusTime.WinUI.pri'
    Copy-Item -LiteralPath $projectPri -Destination $payload
    foreach ($file in @('FocusTime.WinUI.exe', 'focus_time_winui.dll', 'Microsoft.UI.Xaml.dll', 'FocusTime.WinUI.pri', 'coreclr.dll', 'Assets\FocusTime.ico')) {
        if (!(Test-Path (Join-Path $payload $file) -PathType Leaf)) { throw "Missing runtime output: $file" }
    }

    $packageRoot = if ($env:NUGET_PACKAGES) { $env:NUGET_PACKAGES } else { Join-Path $env:USERPROFILE '.nuget\packages' }
    $notices = Join-Path $payload 'Licenses'
    New-Item -ItemType Directory -Path $notices | Out-Null
    $assetGraph = Get-Content (Join-Path $PSScriptRoot 'App\obj\project.assets.json') -Raw | ConvertFrom-Json
    foreach ($entry in $assetGraph.libraries.PSObject.Properties) {
        if ($entry.Value.type -ne 'package') { continue }
        $package = Join-Path $packageRoot $entry.Value.path
        Get-ChildItem $package -File -ErrorAction Stop | Where-Object {
            $_.Name -match '^(license|notice|thirdpartynotices)(\.|$)'
        } | ForEach-Object {
            $prefix = $entry.Name.Replace('/', '-')
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $notices "$prefix-$($_.Name)")
        }
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'installer\LICENSE-Markdig.txt') -Destination $notices

    if ($PublishOnly) {
        Write-Output $payload
        return
    }

    $include = Join-Path $staging 'files.nsh'
    $remove = Join-Path $staging 'remove.nsh'
    $files = Get-ChildItem $payload -File -Recurse | Where-Object Extension -ne '.pdb'
    $copyLines = foreach ($group in $files | Group-Object DirectoryName) {
        $subdir = $group.Name.Substring($payload.Length)
        'SetOutPath "$INSTDIR' + $subdir + '"'
        foreach ($file in $group.Group) { 'File "' + $file.FullName + '"' }
    }
    $removeLines = foreach ($file in $files) {
        'Delete "$INSTDIR' + $file.FullName.Substring($payload.Length) + '"'
    }
    $removeLines += Get-ChildItem $payload -Directory -Recurse |
        Sort-Object { $_.FullName.Length } -Descending |
        ForEach-Object { 'RMDir "$INSTDIR' + $_.FullName.Substring($payload.Length) + '"' }
    [IO.File]::WriteAllLines($include, $copyLines, [Text.UTF8Encoding]::new($true))
    [IO.File]::WriteAllLines($remove, $removeLines, [Text.UTF8Encoding]::new($true))

    [xml]$configuration = Get-Content $project
    $version = $configuration.Project.PropertyGroup.Version
    $installer = Join-Path $staging "Focus.Time.WinUI3_${version}_x64-setup.exe"
    $icon = Join-Path $desktop 'src-tauri\icons\icon.ico'
    $license = Join-Path $root 'LICENSE'
    $setupArgs = @('/V2', "/DSETUP_EXE=$installer", "/DBRAND_ICON=$icon", "/DPRODUCT_LICENSE=$license",
        "/DCOPY_MANIFEST=$include", "/DDELETE_MANIFEST=$remove", "/DPRODUCT_VERSION=$version",
        (Join-Path $PSScriptRoot 'installer\setup.nsi'))
    & $MakeNsis @setupArgs
    if ($LASTEXITCODE -ne 0) { throw "NSIS exited $LASTEXITCODE" }
    $final = Join-Path $Output (Split-Path $installer -Leaf)
    Move-Item -LiteralPath $installer -Destination $final -Force
    Write-Output $final
} finally {
    $env:CARGO_ENCODED_RUSTFLAGS = $flagsBefore
    $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = $certificateBefore
    if (!$PublishOnly -and (Test-Path -LiteralPath $staging)) {
        Remove-Item -LiteralPath $staging -Recurse -Force
    }
}
