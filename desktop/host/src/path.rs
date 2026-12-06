pub fn wsl_path(direction: &str, path: &str) -> anyhow::Result<String> {
    use std::{
        os::windows::process::CommandExt,
        process::{Command, Stdio},
        time::{Duration, Instant},
    };
    let mut process = Command::new("wsl.exe")
        .creation_flags(0x08000000)
        .args(["--exec", "wslpath", direction, path])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    let deadline = Instant::now() + Duration::from_secs(4);
    loop {
        if process.try_wait()?.is_some() {
            let output = process.wait_with_output()?;
            anyhow::ensure!(output.status.success(), "当前环境无法解析 WSL 图片路径");
            return Ok(String::from_utf8(output.stdout)?
                .trim_end_matches(['\r', '\n'])
                .to_owned());
        }
        if Instant::now() >= deadline {
            process.kill()?;
            process.wait()?;
            anyhow::bail!("读取 WSL 路径超时");
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}
