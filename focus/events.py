"""Passive Windows input notifications, including key and mouse button identity.

Mouse movement is ignored. Keyboard, buttons and wheel events are individual.
Callbacks do no disk I/O and always pass events to the next hook.
"""
import ctypes as C
from ctypes import wintypes as W
import queue
import threading
import time
from typing import NamedTuple


class InputEvent(NamedTuple):
    start: float
    end: float
    kind: str
    count: int
    injected: int
    vk_code: int | None = None
    scan_code: int | None = None
    key_name: str | None = None
    mouse_button: str | None = None
    wheel_delta: int | None = None
    flags: int | None = None


KEY_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0C: "Clear", 0x0D: "Enter",
    0x13: "Pause", 0x14: "Caps Lock", 0x1B: "Esc", 0x20: "Space",
    0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home",
    0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
    0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "左 Win", 0x5C: "右 Win", 0x5D: "Menu",
    0x6A: "Numpad *", 0x6B: "Numpad +", 0x6C: "Numpad Separator",
    0x6D: "Numpad -", 0x6E: "Numpad .", 0x6F: "Numpad /",
    0x90: "Num Lock", 0x91: "Scroll Lock", 0xA0: "左 Shift", 0xA1: "右 Shift",
    0xA2: "左 Ctrl", 0xA3: "右 Ctrl", 0xA4: "左 Alt", 0xA5: "右 Alt",
    0xAD: "Mute", 0xAE: "Volume Down", 0xAF: "Volume Up",
    0xB0: "Media Next", 0xB1: "Media Previous", 0xB2: "Media Stop", 0xB3: "Media Play/Pause",
    0xBA: "OEM_1", 0xBB: "OEM_PLUS", 0xBC: "OEM_COMMA", 0xBD: "OEM_MINUS",
    0xBE: "OEM_PERIOD", 0xBF: "OEM_2", 0xC0: "OEM_3", 0xDB: "OEM_4",
    0xDC: "OEM_5", 0xDD: "OEM_6", 0xDE: "OEM_7", 0xDF: "OEM_8", 0xE2: "OEM_102",
}


def keyboard_details(vk_code, scan_code, flags):
    if 0x30 <= vk_code <= 0x39 or 0x41 <= vk_code <= 0x5A:
        name = chr(vk_code)
    elif 0x70 <= vk_code <= 0x87:
        name = f"F{vk_code - 0x6F}"
    elif 0x60 <= vk_code <= 0x69:
        name = f"Numpad {vk_code - 0x60}"
    elif vk_code == 0x0D and flags & 1:
        name = "Numpad Enter"
    elif vk_code in (0x10, 0x11, 0x12):
        right = scan_code == 0x36 if vk_code == 0x10 else bool(flags & 1)
        name = ("右 " if right else "左 ") + {0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt"}[vk_code]
    else:
        name = KEY_NAMES.get(vk_code, f"VK_0x{vk_code:02X}")
    return dict(vk_code=vk_code, scan_code=scan_code, key_name=name, flags=flags)


def mouse_details(message, mouse_data, flags):
    button = {0x201: "left", 0x202: "left", 0x204: "right", 0x205: "right",
              0x207: "middle", 0x208: "middle"}.get(message)
    high_word = (mouse_data >> 16) & 0xFFFF
    if message in (0x20B, 0x20C):
        button = {1: "x1", 2: "x2", 3: "x1+x2"}.get(high_word, f"x{high_word}")
    delta = None
    if message in (0x20A, 0x20E):
        delta = high_word if high_word < 0x8000 else high_word - 0x10000
    return dict(mouse_button=button, wheel_delta=delta, flags=flags)


class KeyboardPacket(C.Structure):
    _fields_ = [("vkCode", W.DWORD), ("scanCode", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class MousePacket(C.Structure):
    _fields_ = [("pt", W.POINT), ("mouseData", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class InputEvents:
    def __init__(self, recording=True):
        self.queue = queue.SimpleQueue()
        self.lock = threading.Lock()
        self.recording = recording
        self.last_activity = None
        self.ready = threading.Event()
        self.error = None
        self.thread_id = None
        self.thread = threading.Thread(target=self._listen, name="input-events", daemon=True)

    def start(self):
        self.thread.start()
        if not self.ready.wait(5):
            raise RuntimeError("键鼠事件采集启动超时")
        if self.error:
            raise RuntimeError(self.error)

    def set_recording(self, value):
        with self.lock:
            self.recording = value

    def _emit(self, kind, read_details):
        if kind == "mouse_move":
            return
        with self.lock:
            self.last_activity = time.monotonic()
            # Pause keeps the activity clock but never reads or queues input details.
            if self.recording:
                now = time.time()
                injected, details = read_details()
                self.queue.put(InputEvent(now, now, kind, 1, injected, **details))

    def idle_seconds(self):
        with self.lock:
            return None if self.last_activity is None else max(0, time.monotonic() - self.last_activity)

    def drain(self):
        events = []
        while True:
            try:
                events.append(self.queue.get_nowait())
            except queue.Empty:
                return sorted(events, key=lambda e: e[0])

    def _listen(self):
        user, kernel = C.WinDLL("user32", use_last_error=True), C.WinDLL("kernel32", use_last_error=True)
        callback_type = C.WINFUNCTYPE(C.c_ssize_t, C.c_int, W.WPARAM, W.LPARAM)
        user.SetWindowsHookExW.argtypes = [C.c_int, callback_type, W.HINSTANCE, W.DWORD]
        user.SetWindowsHookExW.restype = W.HANDLE
        user.CallNextHookEx.argtypes = [W.HANDLE, C.c_int, W.WPARAM, W.LPARAM]
        user.CallNextHookEx.restype = C.c_ssize_t
        user.UnhookWindowsHookEx.argtypes = [W.HANDLE]
        user.GetMessageW.argtypes = [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT]
        user.GetMessageW.restype = W.BOOL
        user.TranslateMessage.argtypes = [C.POINTER(W.MSG)]
        user.DispatchMessageW.argtypes = [C.POINTER(W.MSG)]
        user.DispatchMessageW.restype = C.c_ssize_t
        kernel.GetModuleHandleW.argtypes = [W.LPCWSTR]
        kernel.GetModuleHandleW.restype = W.HMODULE
        keyboard_names = {0x100: "key_down", 0x101: "key_up", 0x104: "key_down", 0x105: "key_up"}
        mouse_names = {0x201: "mouse_left_down", 0x202: "mouse_left_up",
                       0x204: "mouse_right_down", 0x205: "mouse_right_up", 0x207: "mouse_middle_down",
                       0x208: "mouse_middle_up", 0x20A: "mouse_wheel", 0x20B: "mouse_extra_down",
                       0x20C: "mouse_extra_up", 0x20E: "mouse_wheel_horizontal"}

        def read_keyboard(packet):
            data = C.cast(packet, C.POINTER(KeyboardPacket)).contents
            return int(bool(data.flags & 0x10)), keyboard_details(data.vkCode, data.scanCode, data.flags)

        def read_mouse(message, packet):
            data = C.cast(packet, C.POINTER(MousePacket)).contents
            return int(bool(data.flags & 1)), mouse_details(message, data.mouseData, data.flags)

        def keyboard(code, message, packet):
            if code >= 0 and message in keyboard_names:
                try:
                    self._emit(keyboard_names[message], lambda: read_keyboard(packet))
                except Exception as exc:
                    self.error = str(exc)
            return user.CallNextHookEx(None, code, message, packet)

        def mouse(code, message, packet):
            if code >= 0 and message in mouse_names:
                try:
                    self._emit(mouse_names[message], lambda: read_mouse(message, packet))
                except Exception as exc:
                    self.error = str(exc)
            return user.CallNextHookEx(None, code, message, packet)

        hooks = []
        try:
            self.thread_id = kernel.GetCurrentThreadId()
            self._keyboard_callback, self._mouse_callback = callback_type(keyboard), callback_type(mouse)
            for hook_type, callback in [(13, self._keyboard_callback), (14, self._mouse_callback)]:
                hook = user.SetWindowsHookExW(hook_type, callback, kernel.GetModuleHandleW(None), 0)
                if not hook:
                    raise C.WinError(C.get_last_error())
                hooks.append(hook)
            self.ready.set()
            msg = W.MSG()
            while True:
                result = user.GetMessageW(C.byref(msg), None, 0, 0)
                if result == 0:
                    break
                if result == -1:
                    raise C.WinError(C.get_last_error())
                user.TranslateMessage(C.byref(msg))
                user.DispatchMessageW(C.byref(msg))
        except Exception as exc:
            self.error = str(exc)
            self.ready.set()
        finally:
            for hook in hooks:
                user.UnhookWindowsHookEx(hook)

    def stop(self):
        if self.thread_id:
            C.windll.user32.PostThreadMessageW(self.thread_id, 0x12, 0, 0)
            self.thread.join(5)

