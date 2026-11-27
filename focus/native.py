"""Windows session lock state. Input idle time comes from the event collector."""
import ctypes as C
import sys
from ctypes import wintypes as W


class SessionInfo(C.Structure):
    _fields_ = [
        ("SessionId", W.ULONG), ("SessionState", C.c_int), ("SessionFlags", W.LONG),
        ("WinStationName", W.WCHAR * 33), ("UserName", W.WCHAR * 21),
        ("DomainName", W.WCHAR * 18),
        *[(name, C.c_longlong) for name in
          ("LogonTime", "ConnectTime", "DisconnectTime", "LastInputTime", "CurrentTime")],
        *[(name, W.DWORD) for name in
          ("IncomingBytes", "OutgoingBytes", "IncomingFrames", "OutgoingFrames",
           "IncomingCompressedBytes", "OutgoingCompressedBytes")],
    ]


class SessionInfoEx(C.Structure):
    _fields_ = [("Level", W.DWORD), ("Data", SessionInfo)]


class WindowsActivity:
    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("当前采集器仅支持 Windows 10/11")
        self.wts = C.WinDLL("wtsapi32", use_last_error=True)
        self.wts.WTSQuerySessionInformationW.argtypes = [W.HANDLE, W.DWORD, C.c_int,
                                                         C.POINTER(C.c_void_p), C.POINTER(W.DWORD)]
        self.wts.WTSQuerySessionInformationW.restype = W.BOOL
        self.wts.WTSFreeMemory.argtypes = [C.c_void_p]

    def read_locked(self):
        pointer, size = C.c_void_p(), W.DWORD()
        # WTS_CURRENT_SESSION / WTSSessionInfoEx; inspect flags only, never persist identities.
        if not self.wts.WTSQuerySessionInformationW(None, 0xFFFFFFFF, 25,
                                                   C.byref(pointer), C.byref(size)):
            raise C.WinError(C.get_last_error())
        try:
            if size.value < C.sizeof(SessionInfoEx):
                raise RuntimeError("Windows 会话状态返回不完整")
            info = C.cast(pointer, C.POINTER(SessionInfoEx)).contents
            if info.Level != 1 or info.Data.SessionFlags not in (0, 1):
                raise RuntimeError("Windows 会话状态未知")
            locked = info.Data.SessionFlags == 0 or info.Data.SessionState != 0
            return locked
        finally:
            self.wts.WTSFreeMemory(pointer)

