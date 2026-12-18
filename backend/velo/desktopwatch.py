# SPDX-License-Identifier: GPL-3.0-only
"""记录前台窗口的切换。

别的程序弹出的提示窗口可能只出现一瞬间：抢走前台、把仪器的菜单顶掉，然后自己消失。
事后枚举窗口看不到它，所以用系统事件把每次前台切换记下来，供失败后判断是否受到了打扰。
只读，不拦截任何事件。
"""
import collections
import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time

log = logging.getLogger("velo.desktopwatch")
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT, WINEVENT_SKIPOWNPROCESS = 0x0, 0x2
WM_QUIT = 0x12
WINEVENTPROC = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
user32.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HMODULE, WINEVENTPROC, wt.DWORD, wt.DWORD, wt.DWORD]
user32.SetWinEventHook.restype = wt.HANDLE
user32.UnhookWinEvent.argtypes = [wt.HANDLE]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]


class Watch:
    def __init__(self):
        self.events = collections.deque(maxlen=200)     # (时间, 进程号, 标题)
        self._thread = None
        self._tid = 0
        self._proc = WINEVENTPROC(self._on_foreground)
        self._lock = threading.Lock()

    def _on_foreground(self, hook, event, hwnd, id_object, id_child, thread, stamp):
        if not hwnd:
            return
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        text = ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, text, 64)
        self.events.append((time.monotonic(), pid.value, text.value.strip()[:40]))

    def _run(self, ready):
        self._tid = kernel32.GetCurrentThreadId()
        hook = user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, self._proc, 0, 0,
                                      WINEVENT_OUTOFCONTEXT)
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        ready.set()
        if not hook:
            log.warning("无法监听前台窗口切换")
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWinEvent(hook)

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            ready = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="desktop-watch")
            self._thread.start()
            ready.wait(1)

    def stop(self):
        with self._lock:
            if self._thread and self._thread.is_alive() and self._tid:
                user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
                self._thread.join(1)
            self._thread = None

    def since(self, when, own_pids):
        """when 之后取得过前台的、不属于 own_pids 的窗口标题。"""
        return [title or f"进程 {pid}" for t, pid, title in list(self.events) if t >= when and pid not in own_pids]


watch = Watch()
