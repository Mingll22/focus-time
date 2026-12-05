"""Windows desktop screenshot and clipboard bridge, owned by the HTTP service."""

import base64
import concurrent.futures
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time


HOTKEY_TEXT = "Ctrl+Alt+Shift+S"
_HOTKEY_MODIFIERS = {"Ctrl": 0x02, "Alt": 0x01, "Shift": 0x04}


KEY_INDICATOR_DEFAULTS = {"enabled": False, "style": "dark", "position": "top-left", "size": "medium"}
_KEY_INDICATOR_OPTIONS = {
    "style": ("dark", "light", "green"),
    "position": ("top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"),
    "size": ("small", "medium", "large"),
}


def validate_key_indicator(settings):
    if (not isinstance(settings, dict) or settings.keys() != KEY_INDICATOR_DEFAULTS.keys()
            or type(settings["enabled"]) is not bool
            or any(settings[key] not in values for key, values in _KEY_INDICATOR_OPTIONS.items())):
        raise ValueError("锁定键提示设置无效")
    return settings


def parse_hotkey(value):
    if not isinstance(value, str) or len(value) > 48:
        raise ValueError("请输入截图快捷键，例如 Ctrl+Alt+S")
    *modifiers, key = [part.strip().title() for part in value.split("+")]
    if (not {"Ctrl", "Alt"}.intersection(modifiers) or len(set(modifiers)) != len(modifiers)
            or any(part not in _HOTKEY_MODIFIERS for part in modifiers)):
        raise ValueError("请使用 Ctrl 或 Alt，可搭配 Shift，每个修饰键只写一次")
    if not re.fullmatch(r"[A-Z0-9]|F(?:[1-9]|1[0-9]|2[0-4])", key) or key == "F12":
        raise ValueError("主键须为 A–Z、0–9 或 F1–F24（F12 为系统保留键）")
    ordered = [part for part in _HOTKEY_MODIFIERS if part in modifiers]
    vk = ord(key) if len(key) == 1 else 0x6F + int(key[1:])
    return "+".join([*ordered, key]), sum(_HOTKEY_MODIFIERS[part] for part in ordered), vk


_DESKTOP_COMMAND = """
$ErrorActionPreference = 'Stop'
try {
    $sourceDirectory = Split-Path -Parent $env:FOCUS_TIME_DRAFT_SOURCE
    $sources = @(
        $env:FOCUS_TIME_DRAFT_SOURCE
        (Join-Path $sourceDirectory 'windows_selection.cs')
        (Join-Path $sourceDirectory 'windows_capture_toolbar.cs')
        (Join-Path $sourceDirectory 'windows_clipboard_confirmation.cs')
        (Join-Path $sourceDirectory 'windows_key_indicator.cs')
    )
    Add-Type -LiteralPath $sources -ReferencedAssemblies @(
        'System.dll', 'System.Core.dll', 'System.Drawing.dll',
        'System.Windows.Forms.dll', 'System.Web.Extensions.dll'
    )
    [FocusTimeDraft.DesktopHost]::Run(
        $env:FOCUS_TIME_DRAFT_HOTKEY -eq '1', $env:FOCUS_TIME_HOTKEY_TEXT,
        [uint32]$env:FOCUS_TIME_HOTKEY_MODIFIERS, [uint32]$env:FOCUS_TIME_HOTKEY_KEY,
        $env:FOCUS_TIME_HOTKEY_PATH, $env:FOCUS_TIME_KEY_INDICATOR_PATH, $env:FOCUS_TIME_KEY_INDICATOR
    )
} catch {
    [Console]::Error.WriteLine($_.Exception.ToString())
    exit 1
}
"""


class WindowsDrafts:
    def __init__(self, add_screenshot, *, hotkey_path=None, register_hotkey=True, list_tags=None, create_tag=None):
        self.add_screenshot = add_screenshot
        self.list_tags = list_tags
        self.create_tag = create_tag
        self.register_hotkey = register_hotkey
        self.hotkey_path = hotkey_path
        self.key_indicator_path = hotkey_path.with_name("key-indicator.json") if hotkey_path else None
        self._hotkey = HOTKEY_TEXT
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
        self._pending_request = None

    def start(self):
        with self._state_lock:
            if self._process or self._closing:
                return
            if sys.platform != "win32":
                self._error = "系统截图与剪贴板桥接需要 Windows 登录会话"
                return
            if self.hotkey_path is not None:
                try:
                    self._hotkey = parse_hotkey(self.hotkey_path.read_text(encoding="utf-8").strip())[0]
                except FileNotFoundError:
                    pass
                except (ValueError, OSError):
                    logging.exception("读取截图快捷键失败，使用默认组合键")
            hotkey, modifiers, key = parse_hotkey(self._hotkey)
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            try:
                indicator = self._read_key_indicator()
            except (ValueError, OSError):
                logging.exception("读取锁定键提示设置失败，使用默认设置")
                indicator = KEY_INDICATOR_DEFAULTS
            try:
                self._process = subprocess.Popen(
                    [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-STA",
                     "-Command", _DESKTOP_COMMAND],
                    env={**os.environ,
                         "FOCUS_TIME_DRAFT_SOURCE": str(Path(__file__).with_suffix(".cs").resolve()),
                         "FOCUS_TIME_DRAFT_HOTKEY": "1" if self.register_hotkey else "0",
                         "FOCUS_TIME_HOTKEY_TEXT": hotkey,
                         "FOCUS_TIME_HOTKEY_MODIFIERS": str(modifiers),
                         "FOCUS_TIME_HOTKEY_KEY": str(key),
                         "FOCUS_TIME_HOTKEY_PATH": str(self.hotkey_path or ""),
                         "FOCUS_TIME_KEY_INDICATOR_PATH": str(self.key_indicator_path or ""),
                         "FOCUS_TIME_KEY_INDICATOR": json.dumps(indicator)},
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
                "hotkey": self._hotkey,
                "hotkey_configurable": self.register_hotkey and self.hotkey_path is not None and self._available,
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
        self._request("copy", Blocks=payload)

    def configure_hotkey(self, value):
        hotkey, modifiers, key = parse_hotkey(value)
        self._request("hotkey", Hotkey=hotkey, Modifiers=modifiers, VirtualKey=key)
        return self.status()

    def _read_key_indicator(self):
        if self.key_indicator_path:
            try:
                return validate_key_indicator(json.loads(self.key_indicator_path.read_text(encoding="utf-8")))
            except FileNotFoundError:
                pass
        return KEY_INDICATOR_DEFAULTS.copy()

    def key_indicator_status(self):
        status = self.status()
        return {"settings": self._read_key_indicator(),
                "available": bool(self.key_indicator_path) and status["available"]}

    def configure_key_indicator(self, settings):
        self._request("key_indicator", Indicator=validate_key_indicator(settings))
        return self.key_indicator_status()

    def preview_key_indicator(self):
        self._request("preview_key_indicator")

    def _request(self, kind, **payload):
        with self._state_lock:
            if not self._available:
                raise RuntimeError(self._error or "Windows 截图组件正在启动")
            if kind == "hotkey" and (not self.register_hotkey or self.hotkey_path is None):
                raise RuntimeError("当前服务未启用截图快捷键设置")
            if self._pending_request is not None:
                raise RuntimeError("Windows 截图组件正在处理上一项操作，请稍后重试")
            self._next_request += 1
            request = self._next_request
            result = concurrent.futures.Future()
            pending = self._pending_request = (request, result)
        try:
            self._send({"Kind": kind, "RequestId": request, **payload,
                        "DeadlineMs": int((time.time() + 6.5) * 1000)})
        except RuntimeError:
            with self._state_lock:
                if self._pending_request is pending:
                    self._pending_request = None
            raise
        try:
            result.result(timeout=7)
        except concurrent.futures.TimeoutError as exc:
            raise RuntimeError("Windows 截图组件操作超时，请稍后重试") from exc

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
            png = base64.b64decode(event["png"], validate=True)
            source = event.get("base_png")
            marks = event.get("marks")
            note = event.get("note", "")
            options = {"tag_id": event["tag_id"]} if event.get("tag_id") is not None else {}
            if source is not None or marks:
                base_png = base64.b64decode(source, validate=True) if source is not None else None
                image = self.add_screenshot(png, note=note, base_png=base_png, marks=marks, **options)
            else:
                image = self.add_screenshot(png, note=note, **options)
        except Exception as exc:
            logging.exception("截图保存失败")
            reason = str(exc) if isinstance(exc, ValueError) else "请查看本机服务日志"
            self._send({"Kind": "finish_capture", "Error": f"截图保存失败。{reason}"})
            return
        try:
            blocks = [{"Image": self._native_image(image)}]
        except RuntimeError as exc:
            self._send({"Kind": "finish_capture", "Error": f"截图已保存，复制失败。{exc}"})
            return
        if image["note"].strip():
            blocks.append({"Text": image["note"]})
        self._send({"Kind": "finish_capture", "Blocks": blocks})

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
                elif kind == "capture_tags" and not self._closing:
                    command = {"Kind": "capture_tags", "RequestId": event["request_id"]}
                    try:
                        command["Tags"] = [{"Id": tag["id"], "Name": tag["name"]}
                                           for tag in self.list_tags()] if self.list_tags else []
                    except Exception:
                        logging.exception("读取截图标签失败")
                        command["Error"] = "标签暂不可用"
                    self._send(command)
                elif kind == "create_capture_tag" and not self._closing:
                    command = {"Kind": "create_capture_tag", "RequestId": event["request_id"]}
                    try:
                        if self.create_tag is None:
                            raise ValueError("标签暂不可用")
                        tag = self.create_tag(event["name"])
                        command["Tag"] = {"Id": tag["id"], "Name": tag["name"]}
                    except ValueError as exc:
                        command["Error"] = str(exc)
                    except Exception:
                        logging.exception("创建截图标签失败")
                        command["Error"] = "创建标签失败，请重试"
                    self._send(command)
                elif kind == "screenshot" and not self._closing:
                    self._finish_screenshot(event)
                elif kind == "capture_result" and event.get("error"):
                    logging.warning("%s", event["error"])
                elif kind in ("copy_result", "hotkey_result", "key_indicator_result"):
                    with self._state_lock:
                        pending = self._pending_request
                        if pending and pending[0] == event["request_id"]:
                            self._pending_request = None
                            if event.get("error"):
                                pending[1].set_exception(RuntimeError(event["error"]))
                            else:
                                if kind == "hotkey_result":
                                    self._hotkey = event["hotkey"]
                                    self._hotkey_registered = True
                                    self._error = None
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
                pending = self._pending_request
                self._pending_request = None
                if pending and not pending[1].done():
                    pending[1].set_exception(RuntimeError(self._error))
            self._ready.set()
            with process.stdout, process.stderr:
                diagnostics = process.stderr.read().strip()
            if diagnostics:
                logging.error("Windows 截图组件：%s", diagnostics)
