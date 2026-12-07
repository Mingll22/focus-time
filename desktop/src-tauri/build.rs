fn main() {
    #[cfg(windows)]
    {
        build_native_capture();
        tauri_build::build();
    }
}

#[cfg(windows)]
fn build_native_capture() {
    use std::{env, fs, path::PathBuf, process::Command};

    let sdk = PathBuf::from(env::var_os("SystemRoot").expect("Windows SDK root missing"))
        .join(r"Microsoft.NET\Framework64\v4.0.30319");
    let target = env::var("TARGET").expect("Cargo target missing");
    assert_eq!(
        target, "x86_64-pc-windows-msvc",
        "Focus Time targets Windows x64"
    );
    let output = PathBuf::from("binaries").join(format!("focus-time-capture-{target}.exe"));
    fs::create_dir_all(output.parent().unwrap()).expect("Cannot create capture binary directory");

    let mut compiler = Command::new(sdk.join("csc.exe"));
    compiler.args([
        "/nologo",
        "/utf8output",
        "/target:winexe",
        "/platform:x64",
        "/codepage:65001",
        "/optimize+",
        "/reference:System.Drawing.dll",
        "/reference:System.Windows.Forms.dll",
        "/reference:System.Web.Extensions.dll",
    ]);
    compiler.arg(format!("/out:{}", output.display()));
    for source in [
        r"..\native-capture\Main.cs",
        r"..\..\focus\windows_draft.cs",
        r"..\..\focus\windows_selection.cs",
        r"..\..\focus\windows_capture_toolbar.cs",
        r"..\..\focus\windows_clipboard_confirmation.cs",
        r"..\..\focus\windows_key_indicator.cs",
    ] {
        println!("cargo:rerun-if-changed={source}");
        compiler.arg(source);
    }

    let result = compiler.output().expect("The Windows .NET Framework C# compiler is required");
    assert!(
        result.status.success(),
        "Could not compile the native screenshot interface: {}{}",
        String::from_utf8_lossy(&result.stdout),
        String::from_utf8_lossy(&result.stderr),
    );
}
