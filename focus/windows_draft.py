"""Windows desktop screenshot and clipboard bridge, owned by the HTTP service."""

import base64
import concurrent.futures
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


HOTKEY_TEXT = "Ctrl+Alt+Shift+S"

_DESKTOP_COMMAND = """
$ErrorActionPreference = 'Stop'
try {
    Add-Type -LiteralPath $env:FOCUS_TIME_DRAFT_SOURCE -ReferencedAssemblies @(
        'System.dll', 'System.Core.dll', 'System.Drawing.dll',
        'System.Windows.Forms.dll', 'System.Web.Extensions.dll'
    )
    [FocusTimeDraft.DesktopHost]::Run($env:FOCUS_TIME_DRAFT_HOTKEY -eq '1')
} catch {
    [Console]::Error.WriteLine($_.Exception.ToString())
    exit 1
}
"""


class WindowsDrafts:
    def __init__(self, add_screenshot, *, register_hotkey=True):
        self.add_screenshot = add_screenshot
        self.register_hotkey = register_hotkey
        self._state_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._ready = threading.Event()
        self._process = None
        self._reader = None
        self._closing = False
        self._available = False
        self._hotkey_registered = False
        self._error = "Windows 截图组件尚未启动"
        self._next_request = 0
        self._copy_request = None

    def start(self):
        with self._state_lock:
            if self._process or self._closing:
                return
            if sys.platform != "win32":
                self._error = "系统截图与剪贴板桥接需要 Windows 登录会话"
                return
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            try:
                self._process = subprocess.Popen(
                    [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-STA",
                     "-Command", _DESKTOP_COMMAND],
                    env={**os.environ,
                         "FOCUS_TIME_DRAFT_SOURCE": str(Path(__file__).with_suffix(".cs").resolve()),
                         "FOCUS_TIME_DRAFT_HOTKEY": "1" if self.register_hotkey else "0"},
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except OSError:
                logging.exception("Windows 截图组件无法启动")
                self._error = "Windows 截图组件无法启动，请查看本机服务日志"
                return
            self._error = None
            self._reader = threading.Thread(target=self._receive, name="windows-drafts", daemon=True)
            self._reader.start()
        self._ready.wait(timeout=2)

    def status(self):
        with self._state_lock:
            return {
                "available": self._available,
                "hotkey": HOTKEY_TEXT,
                "hotkey_registered": self._hotkey_registered,
                "error": self._error,
            }

    def close(self):
        with self._state_lock:
            self._closing = True
            self._available = self._hotkey_registered = False
            self._error = "Windows 截图组件已停止"
            process = self._process
        if process is None:
            return
        with self._write_lock:
            process.stdin.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait()
        self._reader.join()

    @staticmethod
    def _native_image(image):
        if not image.get("windows_path"):
            raise RuntimeError("受管图片在 Windows 中没有可用的本机路径")
        return {"WindowsPath": image["windows_path"], "Path": image["path"]}

    def copy(self, blocks):
        payload = [
            {"Text": block["text"]} if "text" in block else {"Image": self._native_image(block["image"])}
            for block in blocks
        ]
        with self._state_lock:
            if not self._available:
                raise RuntimeError(self._error or "Windows 剪贴板组件正在启动")
            if self._copy_request is not None:
                raise RuntimeError("Windows 剪贴板正在处理上一项复制，请稍后重试")
            self._next_request += 1
            request = self._next_request
            result = concurrent.futures.Future()
            pending = self._copy_request = (request, result)
        try:
            self._send({"Kind": "copy", "RequestId": request, "Blocks": payload,
                        "DeadlineMs": int((time.time() + 6.5) * 1000)})
        except RuntimeError:
            with self._state_lock:
                if self._copy_request is pending:
                    self._copy_request = None
            raise
        try:
            result.result(timeout=7)
        except concurrent.futures.TimeoutError as exc:
            raise RuntimeError("Windows 剪贴板操作超时，请稍后重试或分段复制") from exc

    def _send(self, command):
        with self._write_lock:
            if self._closing:
                raise RuntimeError("Windows 截图组件已停止")
            try:
                self._process.stdin.write(json.dumps(command) + "\n")
                self._process.stdin.flush()
            except (OSError, ValueError) as exc:
                raise RuntimeError("Windows 截图组件连接已中断") from exc

    def _finish_screenshot(self, event):
        try:
            image = self.add_screenshot(base64.b64decode(event["png"], validate=True))
        except Exception as exc:
            logging.exception("截图保存失败")
            reason = str(exc) if isinstance(exc, ValueError) else "请查看本机服务日志"
            self._send({"Kind": "finish_capture", "Error": f"截图保存失败。{reason}"})
            return
        try:
            image = self._native_image(image)
        except RuntimeError as exc:
            self._send({"Kind": "finish_capture", "Error": f"截图已保存，复制失败。{exc}"})
            return
        self._send({"Kind": "finish_capture", "Image": image})

    def _receive(self):
        process = self._process
        try:
            for line in process.stdout:
                event = json.loads(line)
                kind = event["type"]
                if kind == "ready":
                    with self._state_lock:
                        if not self._closing:
                            self._available = True
                            self._hotkey_registered = event["hotkey_registered"]
                            self._error = event.get("error")
                            if self._error:
                                logging.warning("%s", self._error)
                    self._ready.set()
                elif kind == "screenshot" and not self._closing:
                    self._finish_screenshot(event)
                elif kind == "capture_result" and event.get("error"):
                    logging.warning("%s", event["error"])
                elif kind == "copy_result":
                    with self._state_lock:
                        pending = self._copy_request
                        if pending and pending[0] == event["request_id"]:
                            self._copy_request = None
                            if event.get("error"):
                                pending[1].set_exception(RuntimeError(event["error"]))
                            else:
                                pending[1].set_result(None)
        except Exception:
            if not self._closing:
                logging.exception("Windows 截图组件通信失败")
                process.terminate()
        finally:
            with self._state_lock:
                self._available = self._hotkey_registered = False
                self._error = ("Windows 截图组件已停止" if self._closing else
                               "Windows 截图组件异常退出，请查看本机服务日志")
                pending = self._copy_request
                self._copy_request = None
                if pending and not pending[1].done():
                    pending[1].set_exception(RuntimeError(self._error))
            self._ready.set()
            with process.stdout, process.stderr:
                diagnostics = process.stderr.read().strip()
            if diagnostics:
                logging.error("Windows 截图组件：%s", diagnostics)
