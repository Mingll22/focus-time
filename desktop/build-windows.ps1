[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
$previousFlags = $env:CARGO_ENCODED_RUSTFLAGS
try {
    $root = (Resolve-Path '..').Path
    $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE '.cargo' }
    $rustRoot = (rustc --print sysroot)
    if ($LASTEXITCODE -ne 0) { throw 'Rust MSVC toolchain is required' }
    $flags = @(
        "--remap-path-prefix=$root=/src/focus-time"
        "--remap-path-prefix=$cargoHome=/cargo"
        "--remap-path-prefix=$rustRoot=/rust"
    )
    $env:CARGO_ENCODED_RUSTFLAGS = $flags -join [char]31
    $npx = (Get-Command npx.cmd).Source
    & $npx --yes @tauri-apps/cli@2.13.0 build --target x86_64-pc-windows-msvc --bundles nsis -- --locked
    if ($LASTEXITCODE -ne 0) { throw "Windows packaging exited $LASTEXITCODE" }
} finally {
    $env:CARGO_ENCODED_RUSTFLAGS = $previousFlags
    Pop-Location
}
