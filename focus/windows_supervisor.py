"""Run the Windows service and recover from unexpected worker exits."""

import ctypes
import logging
import subprocess
import sys
import time
from ctypes import wintypes

from .server import configure_logging, parse_args

RESTART_LIMIT = 3
RESTART_DELAY_SECONDS = 5
STABLE_RUN_SECONDS = 60
ERROR_ALREADY_EXISTS = 183


def supervise(command):
    restarts = 0
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    while True:
        started = time.monotonic()
        try:
            result = subprocess.run(command, creationflags=creationflags)
        except OSError:
            logging.exception("无法启动 Focus Time 服务进程")
            return 1
        if result.returncode == 0:
            logging.info("Focus Time 服务已正常退出")
            return 0
        if time.monotonic() - started >= STABLE_RUN_SECONDS:
            restarts = 0
        if restarts >= RESTART_LIMIT:
            logging.error("Focus Time 服务重复异常退出（退出码 %s），已停止自动重启", result.returncode)
            return 1
        restarts += 1
        logging.warning("Focus Time 服务异常退出（退出码 %s），%s 秒后重启（%s/%s）",
                        result.returncode, RESTART_DELAY_SECONDS, restarts, RESTART_LIMIT)
        time.sleep(RESTART_DELAY_SECONDS)


def main():
    args = parse_args()
    if sys.platform != "win32":
        raise SystemExit("Focus Time 服务守护进程仅支持 Windows")
    configure_logging(args.data)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    # Keep the port's supervisor unique even while its worker is restarting.
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, f"Global\\FocusTimeSupervisor-{args.port}")
    error = ctypes.get_last_error()
    if not handle:
        logging.error("Focus Time 无法取得端口 %s 的启动锁：%s", args.port, ctypes.WinError(error))
        return 1
    try:
        if error == ERROR_ALREADY_EXISTS:
            logging.info("Focus Time 端口 %s 已有守护进程", args.port)
            return 0
        return supervise([sys.executable, "-m", "focus.server", *sys.argv[1:]])
    finally:
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    raise SystemExit(main())
