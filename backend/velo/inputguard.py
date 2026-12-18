# SPDX-License-Identifier: GPL-3.0-only
"""关键输入瞬间屏蔽用户的鼠标键盘。

点击、拖动、键入的几十到几百毫秒内安装低级键鼠钩子，吞掉不是本程序发出的输入，做完立即卸载。
不需要管理员权限。屏蔽期间仍识别急停热键。屏蔽开始前就按着的键，松开事件照常放行，避免按键卡住；
屏蔽期间被吞掉的按下，对应的松开也一并吞掉，否则用户松开鼠标会打断本程序正在进行的拖动。
每次屏蔽有时间上限，超时后即使没有卸载钩子也自动放行。
"""
import ctypes
import ctypes.wintypes as wt
import logging
import threading
import time

log = logging.getLogger("velo.inputguard")
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

MAGIC = 0x56454C4F            # 本程序发出的键鼠事件带这个标记（dwExtraInfo）
LIMIT = 1.0                   # 单次屏蔽的默认上限（秒）
MAX_LIMIT = 3.0               # 一串连续动作（点击输入框到确认键）的上限
OPEN_LIMIT = 15.0             # 下拉列表或菜单展开期间的上限。此时不受设置开关影响，始终屏蔽
WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_MOUSEMOVE, WM_TIMER = 0x200, 0x113
GRACE = 0.3                   # 屏蔽期间吞过鼠标移动时，结束后这段时间内的按下也吞掉
BUTTON_DOWN = {0x201, 0x204, 0x207, 0x20B}                         # 左、右、中、侧键按下
BUTTON_UP = {0x202: 0x201, 0x205: 0x204, 0x208: 0x207, 0x20C: 0x20B}  # 松开 → 对应的按下
WM_KEYDOWN, WM_SYSKEYDOWN = 0x100, 0x104
WM_APP_ON, WM_APP_OFF, WM_QUIT = 0x8001, 0x8002, 0x12
LLMHF_INJECTED, LLKHF_INJECTED = 0x1, 0x10
MODS = {0x11: 2, 0xA2: 2, 0xA3: 2, 0x12: 1, 0xA4: 1, 0xA5: 1, 0x10: 4, 0xA0: 4, 0xA1: 4, 0x5B: 8, 0x5C: 8}
MOD_VK = {1: 0x12, 2: 0x11, 4: 0x10}
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wt.HINSTANCE, wt.DWORD]
user32.SetWindowsHookExW.restype = wt.HHOOK
user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE


class Guard:
    def __init__(self):
        self.enabled = True
        self.hotkey = None            # (修饰键位, 虚拟键码)，与 inputq.parse_hotkey 相同
        self.on_hotkey = None
        self.swallowed = 0            # 本次屏蔽吞掉的用户输入数，供日志和测试使用
        self.total = 0
        self._lock = threading.Lock()
        self._depth = 0
        self._deadline = 0.0
        self._started = 0.0
        self._cap = MAX_LIMIT
        self._skipped = 0             # 设置关闭时未生效的 acquire 次数，release 时对应抵消
        self._tid = 0
        self._thread = None
        self._ack = threading.Event()
        self._installed = False
        self._held = 0                # 屏蔽期间用户按下并被吞掉的修饰键
        self._buttons, self._keys = set(), set()   # 屏蔽期间被吞掉按下、还没松开的鼠标键和按键
        self._moved = False           # 本次屏蔽吞掉过鼠标移动
        self._grace = 0.0             # 屏蔽结束后继续吞掉鼠标按下的截止时间
        self._timer = 0
        self._mouse = HOOKPROC(self._mouse_proc)
        self._keyboard = HOOKPROC(self._keyboard_proc)
        self._hooks = []
        self.failed = False

    # ------------------------------------------------------------ 钩子回调（钩子线程）

    def _active(self):
        return self._depth > 0 and time.monotonic() < self._deadline

    def _mouse_proc(self, code, wparam, lparam):
        if code == 0:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            # SetCursorPos 不经过低级钩子，所以这里看到的未标记事件都不是本程序发的。
            if info.dwExtraInfo != MAGIC:
                if wparam in BUTTON_UP:
                    # 被吞掉的按下，对应的松开无论何时到达都吞掉。
                    if BUTTON_UP[wparam] in self._buttons:
                        self._buttons.discard(BUTTON_UP[wparam])
                        self.swallowed += 1
                        return 1
                elif self._active():
                    if wparam in BUTTON_DOWN:
                        self._buttons.add(wparam)
                    elif wparam == WM_MOUSEMOVE:
                        self._moved = True
                    self.swallowed += 1
                    return 1
                elif wparam in BUTTON_DOWN and time.monotonic() < self._grace:
                    # 屏蔽刚结束：用户的移动被吞掉了，光标还停在本程序留下的位置，这一下会点错地方。
                    self._buttons.add(wparam)
                    self.swallowed += 1
                    return 1
                elif wparam == WM_MOUSEMOVE:
                    self._grace = 0.0      # 用户看着光标重新移动过了，之后的点击是有意的
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _keyboard_proc(self, code, wparam, lparam):
        if code == 0 and self._active():
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if info.dwExtraInfo != MAGIC:
                down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                bit = MODS.get(info.vkCode, 0)
                if not down:
                    self._held &= ~bit
                    if info.vkCode in self._keys:
                        self._keys.discard(info.vkCode)
                        self.swallowed += 1
                        return 1
                else:
                    self._keys.add(info.vkCode)
                    self._held |= bit
                    if self.hotkey and info.vkCode == self.hotkey[1] and self._mods() == self.hotkey[0] & 7:
                        self._deadline = 0.0
                        threading.Thread(target=self._fire, daemon=True, name="guard-hotkey").start()
                    self.swallowed += 1
                    return 1
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _mods(self):
        mods = self._held & 7
        for bit, vk in MOD_VK.items():
            if user32.GetAsyncKeyState(vk) & 0x8000:
                mods |= bit
        return mods

    def _fire(self):
        log.warning("屏蔽用户输入期间按下急停热键")
        try:
            if self.on_hotkey:
                self.on_hotkey()
        except Exception:
            log.exception("急停处理出错")

    # ------------------------------------------------------------ 钩子线程

    def _run(self, ready):
        self._tid = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)   # 建立消息队列
        ready.set()
        module = kernel32.GetModuleHandleW(None)
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_APP_ON and not self._hooks:
                for kind, proc in ((WH_MOUSE_LL, self._mouse), (WH_KEYBOARD_LL, self._keyboard)):
                    h = user32.SetWindowsHookExW(kind, proc, module, 0)
                    if h:
                        self._hooks.append(h)
                self._installed = len(self._hooks) == 2
                self._ack.set()
            elif msg.message in (WM_APP_OFF, WM_TIMER):
                if self._timer:
                    user32.KillTimer(None, self._timer)
                    self._timer = 0
                # 两次屏蔽紧挨着时，卸载请求可能排在新一次安装之后：仍在屏蔽中就保留钩子。
                if self._depth == 0:
                    left = self._grace - time.monotonic()
                    if left > 0 or self._buttons and left > -1:
                        # 宽限期内钩子要留着；被吞掉按下的键还没松开时也多等一会儿。
                        self._timer = user32.SetTimer(None, 0, int(max(left, 0.05) * 1000) + 20, None)
                    else:
                        self._buttons.clear()
                        self._unhook()
        self._unhook()

    def _unhook(self):
        for h in self._hooks:
            user32.UnhookWindowsHookEx(h)
        self._hooks.clear()
        self._installed = False

    def _ensure_thread(self):
        if self._thread and self._thread.is_alive():
            return True
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="input-guard")
        self._thread.start()
        return ready.wait(1)

    # ------------------------------------------------------------ 对外

    def acquire(self, limit=LIMIT, force=False):
        """开始屏蔽。返回是否生效。可嵌套，最外层决定总时长上限。

        force：列表或菜单已展开，用户一点别处就会把它关掉，所以即使设置里关闭了屏蔽也要屏蔽。
        """
        if self.failed:
            return False
        with self._lock:
            if self._depth:
                self._depth += 1
                # 嵌套的动作可以把上限往后延，但总时长不超过最外层的上限。
                self._deadline = max(self._deadline, min(time.monotonic() + limit, self._started + self._cap))
                return self._installed
            if not (self.enabled or force):
                self._skipped += 1
                return False
            if not self._ensure_thread():
                self.failed = True
                return False
            self.swallowed, self._held = 0, 0
            self._keys = set()
            self._moved, self._grace = False, 0.0
            self._started = time.monotonic()
            self._cap = min(max(limit, 0.05), OPEN_LIMIT if force else MAX_LIMIT)
            self._deadline = self._started + self._cap
            self._ack.clear()
            self._depth = 1
            if self._hooks:
                return self._installed
            if not user32.PostThreadMessageW(self._tid, WM_APP_ON, 0, 0) or not self._ack.wait(0.3) \
                    or not self._installed:
                log.warning("无法安装输入屏蔽钩子，本次运行不再屏蔽用户输入")
                self.failed = True
                self._depth = 0
                user32.PostThreadMessageW(self._tid, WM_APP_OFF, 0, 0)
                return False
            return True

    def release(self):
        with self._lock:
            if self._skipped and not self._depth:
                self._skipped -= 1
                return
            if not self._depth:
                return
            self._depth -= 1
            if self._depth:
                return
            self.total += self.swallowed
            if self._moved:
                self._grace = time.monotonic() + GRACE
            user32.PostThreadMessageW(self._tid, WM_APP_OFF, 0, 0)

    def stop(self):
        with self._lock:
            self._depth = 0
            if self._thread and self._thread.is_alive() and self._tid:
                user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
                self._thread.join(1)
            self._thread = None


guard = Guard()
