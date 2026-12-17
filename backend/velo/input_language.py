# SPDX-License-Identifier: GPL-3.0-only
"""仅切换已绑定仪器 UI 线程上的已安装键盘布局，退出时尽力恢复。"""
import logging
import win32api
import win32con
import win32gui

from . import window

log = logging.getLogger(__name__)


def english_layout():
    layouts = [h for h in win32api.GetKeyboardLayoutList() if h & 0x3ff == 9]
    return next((h for h in layouts if h & 0xffff == 0x409), next(iter(layouts), None))


def request(hwnd, layout):
    # 定向请求目标 UI 线程，不模拟系统热键，不安装或写入默认布局。
    win32gui.SendMessageTimeout(hwnd, win32con.WM_INPUTLANGCHANGEREQUEST, 0, layout,
                                win32con.SMTO_ABORTIFHUNG | win32con.SMTO_BLOCK, 250)


class EnglishInput:
    def __init__(self, settings, say):
        self.enabled = settings.get("english_input", "是") == "是"
        self.say = say
        self.changed = {}
        self.warned = set()

    def warn(self, key, reason):
        if key not in self.warned:
            self.warned.add(key)
            self.say("warn", reason)

    def prepare(self, hwnd, pid, created):
        """把仪器窗口所在线程切到英文键盘布局并记下原布局。切换成功返回 True。"""
        if not self.enabled or hwnd in self.warned:
            return
        try:
            ident = window.identity(hwnd)
            if (ident[0], ident[3]) != (pid, created):
                return
            tid = ident[1]
            key = pid, created, tid
            original = win32api.GetKeyboardLayout(tid)
            if not original or original & 0x3ff == 9 or key in self.warned:
                return
            target = english_layout()
            if not target:
                self.enabled = False
                self.warn("layout", "系统未加载英文键盘布局，请留意输入法候选条是否遮挡仪器。")
                return
            if window.identity(hwnd) != ident:
                return
            self.changed.setdefault(key, (hwnd, ident, original, target))
            request(hwnd, target)
            if win32api.GetKeyboardLayout(tid) != target:
                self.warn(key, f"仪器进程 {pid} 未切换至英文输入，请检查输入法状态。")
            else:
                self.say("info", f"仪器进程 {pid} 已切换至英文输入")
                return True
        except (LookupError, OSError, win32gui.error, OverflowError):
            self.warn(hwnd, f"无法切换仪器进程 {pid} 的输入法，请检查输入法状态。")

    def restore(self):
        for hwnd, ident, original, target in reversed(list(self.changed.values())):
            try:
                if window.identity(hwnd) != ident or win32api.GetKeyboardLayout(ident[1]) != target:
                    continue
                request(hwnd, original)
                if win32api.GetKeyboardLayout(ident[1]) != original:
                    self.say("warn", f"仪器进程 {ident[0]} 未恢复原键盘布局")
            except (LookupError, OSError, win32gui.error, OverflowError):
                log.warning("仪器窗口已变化或无法恢复原键盘布局 HWND=%s", hwnd)
        self.changed.clear()
