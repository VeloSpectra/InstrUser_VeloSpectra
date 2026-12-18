# SPDX-License-Identifier: GPL-3.0-only
"""键鼠：本程序唯一发出鼠标和键盘事件的模块。

- 所有动作经同一把锁逐个执行（多台仪器、流程和以后的报错处理共用一个“队列”）。
- 每个动作前确认目标窗口在前台，点击前确认点击点确实落在目标窗口上，防止点到别的程序。
- 急停：全局热键（默认 Ctrl+Q）或界面上的停止按钮置 estop 标志，正在等待和之后的动作全部放弃。

坐标为物理像素（进程已设为 Per-Monitor DPI Aware），支持多显示器和负坐标。
"""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as wt
import functools
import logging
import threading
import time
from typing import NamedTuple

import win32api
import win32clipboard as clip
import win32con
import win32gui
import win32process

from . import inputguard, window

log = logging.getLogger("velo.input")
user32 = ctypes.windll.user32

_lock = threading.RLock()
emergency = threading.Event()  # 急停独立锁存，普通流程启动不得清除
DEFAULT_HOTKEY = "Ctrl+Q"
estop = threading.Event()   # 急停：置位后所有动作抛 Aborted，直到 reset()


class Aborted(Exception):
    """急停或停止运行时，正在执行的动作被放弃。"""


class InputError(Exception):
    """动作无法安全执行（窗口切不到前台、点击点被其它窗口挡住等）。"""


class Cancelled(InputError):
    """点击或拖动在发出任何鼠标事件之前被取消（前台或鼠标被动过、点击点被挡住）。仪器没有收到操作，重新定位后可以重试。"""


class MenuCancelled(InputError):
    """已展开的菜单或列表内的点击在发出前被取消。菜单仍需复核，只能由展开它的代码决定是否原地再点。

    moved 为真表示唯一的原因是鼠标被移开了，菜单和目标窗口本身没有变化。
    """
    moved = False


class FocusLost(InputError):
    """按键发出前发现目标窗口失去焦点。这一次按键没有发出。"""


@contextlib.contextmanager
def guarded(limit: float = inputguard.LIMIT, force: bool = False):
    """在这段动作期间屏蔽用户的鼠标键盘（设置里可关闭，force 时不受设置影响）。急停热键仍然有效。"""
    inputguard.guard.acquire(limit, force)
    try:
        yield
    finally:
        inputguard.guard.release()


def _guarded(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with _lock, guarded():
            return fn(*a, **kw)
    return wrapper


def reset() -> None:
    if not emergency.is_set():
        estop.clear()


def check() -> None:
    if emergency.is_set() or estop.is_set():
        raise Aborted("已急停")


def sleep(sec: float) -> None:
    """可被急停打断的等待。"""
    if emergency.is_set() or estop.wait(max(0.0, sec)):
        raise Aborted("已急停")

def wait_quiet(quiet: float, limit: float) -> None:
    """等鼠标连续 quiet 秒不动再返回，最多等 limit 秒。可被急停打断。用于点击被人为干扰后的重试。"""
    end = time.monotonic() + max(quiet, limit)
    last, since = win32api.GetCursorPos(), time.monotonic()
    while time.monotonic() - since < quiet and time.monotonic() < end:
        sleep(0.1)
        now = win32api.GetCursorPos()
        if now != last:
            last, since = now, time.monotonic()

# ---------------------------------------------------------------- 底层事件

ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x2, 0x4
MOUSE = {"left": (0x2, 0x4), "right": (0x8, 0x10)}


def _send(*items: INPUT, release=False) -> None:
    if not release:
        check()
    arr = (INPUT * len(items))(*items)
    if user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)) != len(items):
        raise InputError("系统拒绝了模拟键鼠（仪器程序可能以更高权限运行，请以管理员身份运行本程序）")


KEYEVENTF_EXTENDEDKEY = 0x1
# Home/End/Delete/方向键等是扩展键；不带扩展标志会被当成小键盘按键（NumLock 开时变成数字）
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E}


def _key(vk: int, up: bool = False) -> INPUT:
    i = INPUT(type=1)
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED else 0)
    i.u.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, inputguard.MAGIC)
    return i


def _uni(ch: int, up: bool = False) -> INPUT:
    i = INPUT(type=1)
    i.u.ki = KEYBDINPUT(0, ch, KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0), 0, inputguard.MAGIC)
    return i


def _mouse(flag: int) -> INPUT:
    i = INPUT(type=0)
    i.u.mi = MOUSEINPUT(0, 0, 0, flag, 0, inputguard.MAGIC)
    return i


VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "home": 0x24, "end": 0x23, "shift": 0x10,
      "ctrl": 0x11, "alt": 0x12, "delete": 0x2E, "backspace": 0x08}

VK.update({chr(i).lower(): i for i in (*range(65, 91), *range(48, 58))})
VK.update({f"f{i}": 0x6f + i for i in range(1, 25)})
VK.update(space=32, left=37, up=38, right=39, down=40, pageup=33, pagedown=34, insert=45, win=91)


def shortcut(combo):
    parts = [p.strip().lower() for p in str(combo or "").split("+")]
    if (len(set(parts)) != len(parts) or any(p not in MODS for p in parts[:-1])
            or parts[-1] in MODS or parts[-1] not in VK):
        raise InputError("快捷键格式无效，请填写 F1–F24、字母、数字或组合键，例如 Ctrl+Shift+F5")
    return "+".join(parts)


# ---------------------------------------------------------------- 安全检查


def _same_app(hwnd_at: int, target: int) -> bool:
    """只接受目标顶层窗口及其子控件，同进程的其他窗口也不能点击。"""
    return bool(hwnd_at) and win32gui.GetAncestor(hwnd_at, win32con.GA_ROOT) == target


def _pid(hwnd):
    return win32process.GetWindowThreadProcessId(hwnd)[1]


MENU_MIN_COVERAGE = 0.50


class MenuStamp(NamedTuple):
    identity: tuple
    rect: tuple
    owner: int


def popup_stamp(menu, hwnd):
    """同进程的可见无标题栏顶层窗口，可由同一进程的其他窗口持有。"""
    try:
        if (not menu or menu == hwnd or not win32gui.IsWindow(menu)
                or not win32gui.IsWindowVisible(menu) or not _same_app(menu, menu)
                or window._cloaked(menu)):
            return None
        pid = _pid(hwnd)
        if _pid(menu) != pid:
            return None
        style = win32gui.GetWindowLong(menu, win32con.GWL_STYLE)
        if (style & win32con.WS_CAPTION) == win32con.WS_CAPTION:
            return None
        if style & win32con.WS_CHILD:
            # ttk::combobox 的 popdown 可能带 WS_CHILD，却是可枚举的 GA_ROOT。
            # 仅放行同一 Tk UI 线程的这种根窗口，普通子控件仍不能成为菜单。
            if (win32gui.GetClassName(menu) != "TkTopLevel"
                    or win32gui.GetWindowText(menu) != "popdown"
                    or win32gui.GetClassName(hwnd) != "TkTopLevel"
                    or win32process.GetWindowThreadProcessId(menu) != win32process.GetWindowThreadProcessId(hwnd)):
                return None
        owner = win32gui.GetWindow(menu, win32con.GW_OWNER)
        if owner and _pid(owner) != pid:
            return None
        identity = window.identity(menu)
        if window.input_indicator(menu, identity[2]):
            return None
        if identity[0] != pid or identity[2] in ("#32770", "tooltips_class32", "SysShadow"):
            return None
        rect = window.window_rect(menu)
        if min(rect[2:]) > 0:
            return MenuStamp(identity, rect, owner)
    except (LookupError, win32gui.error):
        pass  # 枚举或校验期间关闭
    return None


def menu_valid(menu, hwnd, stamp):
    return stamp is not None and popup_stamp(menu, hwnd) == stamp


def visible_menus(hwnd, point=None):
    """保留几何快照以识别复用同一句柄的列表。选项中心补查晚于枚举出现的菜单。"""
    handles = set()
    win32gui.EnumWindows(lambda m, _: handles.add(m) or True, None)
    if point is not None:
        at = win32gui.WindowFromPoint(point)
        if at:
            handles.add(win32gui.GetAncestor(at, win32con.GA_ROOT))
    result = {}
    pid = _pid(hwnd)
    for m in handles:
        try:
            if m and m != hwnd and _pid(m) == pid:
                stamp = popup_stamp(m, hwnd)
                if stamp:
                    result[m] = stamp
        except win32gui.error:
            continue
    return result


def menu_overlap(area, rect):
    """用标定范围作分母，不用整个弹窗面积。矩形坐标均为屏幕物理像素。"""
    x, y, w, h = area
    l, t, width, height = rect
    left, top = max(l, x), max(t, y)
    dx = max(0, min(x + w, l + width) - left)
    dy = max(0, min(y + h, t + height) - top)
    return (left, top, dx, dy), dx * dy / (w * h) if min(w, h) > 0 else 0.0


def menu_candidates(before, after, box, trigger=None, area=None):
    """标定时尚无列表范围，只按控件位置过滤。实际选择时还必须达到覆盖率。"""
    candidates = {}
    for handle, stamp in after.items():
        old = before.get(handle)
        if old and old.rect == stamp.rect:
            continue
        if not menu_near(stamp.rect, box, trigger):
            continue
        if area is not None:
            # 先确认窗口变化及其与控件的距离，再把菜单内的标定选区映射到本次窗口。
            expected = area(stamp.rect) if callable(area) else area
            if expected is None:
                continue
            _, ratio = menu_overlap(expected, stamp.rect)
            log.info("下拉候选 HWND=%s 列表覆盖率 %.2f%% 窗口=%s 本次选区=%s",
                     handle, ratio * 100, stamp.rect, expected)
            if ratio < MENU_MIN_COVERAGE:
                continue
        candidates[handle] = stamp
    return candidates


def menu_near(rect, box, trigger=None):
    """列表可以在值框上方、下方或覆盖当前值，展开箭头也可能位于值框外。"""
    l, t, w, h = rect
    x, y, bw, bh = box
    return ((l < x + bw and x < l + w and t - 80 <= y + bh // 2 <= t + h + 80)
            or bool(trigger and l - 8 <= trigger[0] <= l + w + 8 and t - 80 <= trigger[1] <= t + h + 80))


def _click_target(at, hwnd, menu):
    return _same_app(at, menu or hwnd) and (not menu or _pid(at) == _pid(hwnd))


def _blocked_click(at, expected, x, y):
    reason = "其它程序的窗口"
    try:
        if at:
            root = win32gui.GetAncestor(at, win32con.GA_ROOT)
            if _pid(at) == _pid(expected):
                reason = "仪器进程内未确认的另一窗口"
            log.warning("点击被拦截 (%d,%d) 预期 HWND=%s PID=%s 命中 HWND=%s PID=%s 类=%s owner=%s style=%#x",
                        x, y, expected, _pid(expected), root, _pid(at), win32gui.GetClassName(root),
                        win32gui.GetWindow(root, win32con.GW_OWNER), win32gui.GetWindowLong(root, win32con.GWL_STYLE) & 0xffffffff)
    except win32gui.error:
        reason = "已变化的窗口"
    return InputError(f"点击点 ({x}, {y}) 上是{reason}，已取消点击")


def _ensure_front(hwnd: int) -> None:
    if not win32gui.IsWindow(hwnd):
        raise InputError("仪器窗口已关闭")
    if win32gui.GetForegroundWindow() != hwnd and not window.activate(hwnd):
        raise InputError("仪器窗口无法切到前台（可能被其它程序挡住）")

# ---------------------------------------------------------------- 动作


def click(hwnd: int, x: int, y: int, how: str = "单击", hold_ms: int = 800,
          menu: int | None = None, *, stamp=None, before_commit=None) -> None:
    """在屏幕坐标 (x, y) 点击。how：单击 / 双击 / 右键。"""
    sent = []
    try:
        _click(hwnd, x, y, how, hold_ms, menu, stamp, before_commit, sent)
    except (Cancelled, MenuCancelled):
        raise
    except InputError as exc:
        if sent:
            raise
        # 菜单内的点击依赖已展开的菜单链，上层不能重新定位后重试。
        cancelled = (MenuCancelled if menu else Cancelled)(str(exc))
        cancelled.moved = getattr(exc, "moved", False)
        raise cancelled from exc


@_guarded
def _click(hwnd, x, y, how, hold_ms, menu, stamp, before_commit, sent) -> None:
    with _lock:
        check()
        if menu:
            # 原生菜单可以自己取得前台。重新激活父窗口会关闭菜单。
            if win32gui.GetForegroundWindow() not in (hwnd, menu) or not menu_valid(menu, hwnd, stamp):
                raise InputError("下拉菜单已关闭或目标改变")
        else:
            _ensure_front(hwnd)
        at = win32gui.WindowFromPoint((x, y))
        if not _click_target(at, hwnd, menu):
            raise _blocked_click(at, menu or hwnd, x, y)
        win32api.SetCursorPos((x, y))
        time.sleep(0.05)
        down, up = MOUSE["right" if how == "右键" else "left"]

        def verify_target():
            check()
            intact = not (win32gui.GetForegroundWindow() not in (hwnd, menu or hwnd)
                          or (menu and not menu_valid(menu, hwnd, stamp))
                          or not _click_target(win32gui.WindowFromPoint((x, y)), hwnd, menu))
            if not intact or win32api.GetCursorPos() != (x, y):
                exc = InputError("点击前目标发生变化，已取消点击")
                exc.moved = intact
                raise exc

        for k in range(2 if how == "双击" else 1):
            verify_target()
            if k == 0 and before_commit is not None:
                before_commit()
                verify_target()
            sent.append(k)
            if how == "长按":
                _send(_mouse(down))
                try:
                    end = time.monotonic() + hold_ms / 1000
                    while time.monotonic() < end:
                        check()
                        if win32gui.GetForegroundWindow() != hwnd or win32api.GetCursorPos() != (x, y):
                            raise InputError("长按期间目标改变")
                        time.sleep(0.015)
                finally:
                    _send(_mouse(up), release=True)
            else:
                _send(_mouse(down), _mouse(up))
            if k == 0 and how == "双击":
                time.sleep(0.05)
        log.info("点击 %s (%d, %d)", how, x, y)


def drag(hwnd: int, start: tuple[int, int], end: tuple[int, int], *, before_press) -> None:
    """按住左键拖动滑块。按下前被取消时抛 Cancelled，可以重新定位后重试。"""
    pressed = []
    try:
        _drag(hwnd, start, end, before_press, pressed)
    except Cancelled:
        raise
    except InputError as exc:
        if pressed:
            raise
        raise Cancelled(str(exc)) from exc


def _drag(hwnd, start, end, before_press, pressed) -> None:
    """按下后即使急停或窗口变化，也必须释放按键。按住鼠标期间用户一动就会带偏滑块，所以始终屏蔽用户输入。"""
    with _lock, guarded(inputguard.MAX_LIMIT, force=True):
        check()
        _ensure_front(hwnd)
        bounds = window.window_rect(hwnd)

        def verify(point, *, cursor=False):
            check()
            if win32gui.GetForegroundWindow() != hwnd or window.window_rect(hwnd) != bounds:
                raise InputError("拖动目标窗口失去焦点或位置已改变")
            if not _same_app(win32gui.WindowFromPoint(point), hwnd):
                raise InputError("滑块或拖动路径被其他窗口遮挡")
            if cursor and win32api.GetCursorPos() != point:
                raise InputError("拖动时鼠标位置发生变化")

        verify(start)
        verify(end)
        if win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000:
            raise InputError("鼠标左键已按下，已取消拖动")
        win32api.SetCursorPos(start)
        sleep(.05)
        verify(start, cursor=True)
        before_press()
        verify(end)
        verify(start, cursor=True)
        down, up = MOUSE["left"]
        pressed.append(1)
        _send(_mouse(down))
        try:
            sleep(.035)
            dx, dy = end[0] - start[0], end[1] - start[1]
            steps = max(1, min(24, (max(abs(dx), abs(dy)) + 7) // 8))
            previous = start
            for i in range(1, steps+1):
                point = start[0] + round(dx*i/steps), start[1] + round(dy*i/steps)
                verify(previous, cursor=True)
                verify(point)
                win32api.SetCursorPos(point)
                sleep(.012 if i < steps else .035)
                previous = point
            verify(end, cursor=True)
        finally:
            _send(_mouse(up), release=True)
        log.info("拖动滑块 %s → %s", start, end)


def move_away(hwnd: int) -> None:
    """把鼠标移出仪器窗口，免得悬停高亮影响下一次识别。"""
    with _lock:
        check()
        try:
            l, t, w, h = window.window_rect(hwnd)
            vx, vy = win32api.GetSystemMetrics(76), win32api.GetSystemMetrics(77)
            vw, vh = win32api.GetSystemMetrics(78), win32api.GetSystemMetrics(79)
            for x, y in ((l + w + 4, t + h // 2), (l - 4, t + h // 2), (l + w // 2, t + h + 4), (l + w // 2, t - 4)):
                if vx <= x < vx + vw and vy <= y < vy + vh:
                    win32api.SetCursorPos((x, y))
                    return
            win32api.SetCursorPos((l + w // 2, t + 3))   # 窗口占满所有屏幕：停在标题栏
        except Exception:
            pass


@_guarded
def keys(hwnd: int, *names: str) -> None:
    """依次按键。名称见 VK；"shift+home" 这种写法表示组合键。"""
    with _lock:
        for name in names:
            check()
            if win32gui.GetForegroundWindow() != hwnd:
                raise FocusLost("输入期间目标窗口失去焦点")
            parts = [VK[p] for p in name.lower().split("+")]
            _send(*[_key(v) for v in parts], *[_key(v, True) for v in reversed(parts)])
            time.sleep(0.04)


@_guarded
def type_text(hwnd: int, text: str) -> None:
    """按 Unicode 字符键入（不受输入法和键盘布局影响）。"""
    with _lock:
        for ch in text:
            check()
            if win32gui.GetForegroundWindow() != hwnd:
                raise FocusLost("输入期间目标窗口失去焦点")
            _send(_uni(ord(ch)), _uni(ord(ch), True))
            time.sleep(0.02)

# 整表粘贴仅暂借系统剪贴板。保存原格式的副本，用户中途复制了其他内容时不覆盖。
def _copy_formats():
    """复制剪贴板现有的全部格式，供粘贴后还原。遇到无法安全备份的格式时拒绝粘贴。"""
    duplicate = ctypes.windll.ole32.OleDuplicateData
    duplicate.argtypes = [wt.HANDLE, wt.UINT, wt.UINT]
    duplicate.restype = wt.HANDLE
    formats = []
    fmt = clip.EnumClipboardFormats(0)
    while fmt:
        formats.append(fmt)
        fmt = clip.EnumClipboardFormats(fmt)
    saved = {}
    try:
        for fmt in formats:
            # Windows 会从这些标准格式自动合成等价格式。
            if ((fmt in (clip.CF_TEXT, clip.CF_OEMTEXT) and clip.CF_UNICODETEXT in formats)
                    or (fmt == clip.CF_BITMAP and clip.CF_DIB in formats)
                    or (fmt == clip.CF_METAFILEPICT and clip.CF_ENHMETAFILE in formats)):
                continue
            if fmt in (clip.CF_OWNERDISPLAY, clip.CF_METAFILEPICT, clip.CF_DSPMETAFILEPICT):
                raise InputError("剪贴板有无法安全备份的格式，请改用逐格写入")
            handle = clip.GetClipboardDataHandle(fmt)
            clone = duplicate(int(handle), fmt, 0) if handle else None
            if not clone:
                raise InputError("无法备份剪贴板，未发送粘贴操作")
            saved[fmt] = clone
        return saved
    except Exception:
        _free_formats(saved)
        raise


def _free_formats(saved):
    for fmt, handle in saved.items():
        if fmt in (clip.CF_BITMAP, clip.CF_DSPBITMAP, clip.CF_PALETTE):
            ctypes.windll.gdi32.DeleteObject(wt.HANDLE(handle))
        elif fmt in (clip.CF_ENHMETAFILE, clip.CF_DSPENHMETAFILE):
            ctypes.windll.gdi32.DeleteEnhMetaFile(wt.HANDLE(handle))
        else:
            ctypes.windll.kernel32.GlobalFree(wt.HANDLE(handle))


def _restore_formats(saved):
    clip.EmptyClipboard()
    set_data = user32.SetClipboardData
    set_data.argtypes = [wt.UINT, wt.HANDLE]
    set_data.restype = wt.HANDLE
    failed = False
    for fmt, handle in list(saved.items()):
        if set_data(fmt, wt.HANDLE(handle)):
            del saved[fmt]  # 句柄所有权已转交给系统
        else:
            failed = True
    if failed:
        raise InputError("未能完整恢复剪贴板，请检查表格写入结果")


def _open_clipboard(owner):
    for attempt in range(10):
        try:
            clip.OpenClipboard(owner)
            return
        except clip.error:
            if attempt == 9:
                raise InputError("系统剪贴板正在被占用")
            time.sleep(.02)


def paste_table(hwnd, text):
    """向当前表格发送一次 Ctrl+V。失败时不重发，也不自动切换为逐格输入。"""
    with _lock:
        check()
        if win32gui.GetForegroundWindow() != hwnd:
            raise InputError("粘贴前仪器窗口失去焦点")
        owner = win32gui.CreateWindow("STATIC", "", 0, 0, 0, 0, 0, win32con.HWND_MESSAGE, 0, 0, None)
        saved = {}
        try:
            _open_clipboard(owner)
            try:
                saved = _copy_formats()
                clip.EmptyClipboard()
                try:
                    clip.SetClipboardText(text, clip.CF_UNICODETEXT)
                    sequence = clip.GetClipboardSequenceNumber()
                except Exception:
                    _restore_formats(saved)
                    raise
            finally:
                clip.CloseClipboard()
            try:
                if clip.GetClipboardSequenceNumber() != sequence:
                    raise InputError("粘贴前剪贴板内容已被更改")
                keys(hwnd, "ctrl+v")
                sleep(.35)
            finally:
                _open_clipboard(owner)
                try:
                    if clip.GetClipboardSequenceNumber() == sequence:
                        _restore_formats(saved)
                finally:
                    clip.CloseClipboard()
        except (clip.error, OSError, ValueError, TypeError, ctypes.ArgumentError) as exc:
            raise InputError(f"剪贴板操作失败：{exc}") from exc
        finally:
            _free_formats(saved)
            win32gui.DestroyWindow(owner)


# ---------------------------------------------------------------- 急停热键

MODS = {"ctrl": win32con.MOD_CONTROL, "alt": win32con.MOD_ALT, "shift": win32con.MOD_SHIFT, "win": win32con.MOD_WIN}
MOD_NOREPEAT = 0x4000


def parse_hotkey(s: str) -> tuple[int, int]:
    mods, vk = 0, 0
    for part in (s or "").lower().split("+"):
        p = part.strip()
        if p in MODS and not mods & MODS[p]:
            mods |= MODS[p]
        elif not vk and len(p) == 1 and p.isascii() and p.isalnum():
            vk = ord(p.upper())
        elif not vk and p.startswith("f") and p[1:].isdigit() and 1 <= int(p[1:]) <= 24:
            vk = 0x6F + int(p[1:])
        elif not vk and p in ("esc", "pause", "scrolllock"):
            vk = {"esc": 0x1B, "pause": 0x13, "scrolllock": 0x91}[p]
        else:
            raise ValueError(f"无法识别或重复的按键：{part or '空'}")
    if not vk:
        raise ValueError("请指定一个主键，例如 Ctrl+Q")
    return mods, vk


class Hotkey:
    """全局急停热键：在自己的线程里 RegisterHotKey + 消息循环。"""

    def __init__(self, on_press):
        self.on_press = on_press
        self.combo = None
        self.error = None
        self._tid = 0
        self._thread = None

    def probe(self, combo):
        mods, vk = parse_hotkey(combo)
        if (self._thread and self._thread.is_alive() and not self.error
                and parse_hotkey(self.combo) == (mods, vk)):
            return
        if not user32.RegisterHotKey(None, 0x531, mods | MOD_NOREPEAT, vk):
            raise ValueError(f"热键 {combo} 已被占用或由系统保留")
        user32.UnregisterHotKey(None, 0x531)

    def set(self, combo: str) -> None:
        if combo == self.combo and self._thread and self._thread.is_alive():
            return
        self.stop()
        self.combo, self.error = combo, None
        try:
            # 屏蔽用户输入期间系统热键收不到按键，由屏蔽钩子自己识别同一个组合键。
            inputguard.guard.hotkey = parse_hotkey(combo)
            inputguard.guard.on_hotkey = self._pressed
        except ValueError:
            inputguard.guard.hotkey = None
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(combo, ready), daemon=True, name="hotkey")
        self._thread.start()
        if not ready.wait(2):
            self.error = "注册急停热键超时"

    def stop(self) -> None:
        if self._thread and self._thread.is_alive() and self._tid:
            user32.PostThreadMessageW(self._tid, win32con.WM_QUIT, 0, 0)
            self._thread.join(1)
        self._thread = None

    def _pressed(self) -> None:
        emergency.set()
        estop.set()
        try:
            self.on_press()
        except Exception:
            log.exception("急停处理出错")

    def _run(self, combo: str, ready: threading.Event) -> None:
        """热键线程：注册全局急停热键并等待按下。按下后置位急停标志并调用回调。"""
        self._tid = win32api.GetCurrentThreadId()
        try:
            mods, vk = parse_hotkey(combo)
            if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
                raise OSError(f"热键 {combo} 已被其它程序占用")
        except Exception as e:
            self.error = str(e)
            log.warning("急停热键注册失败：%s", e)
            ready.set()
            return
        log.info("急停热键：%s", combo)
        ready.set()
        msg = wt.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == win32con.WM_HOTKEY:
                    log.warning("按下急停热键 %s", combo)
                    self._pressed()
        finally:
            user32.UnregisterHotKey(None, 1)


# ---------------------------------------------------------------- 防休眠

ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2


def keep_awake(on: bool) -> None:
    """运行期间不让电脑休眠、不关屏幕（锁屏后无法截图和点击）。"""
    flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED if on else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(flags))


@_guarded
def menu_action(hwnd, point, how, menu, guard, checkpoint, waypoint=None, on_commit=None):
    """在同一次操作内检查当前菜单链。禁止激活父窗口或移开鼠标。"""
    with _lock:
        committed = False
        def verify(pos, *, hovering=False):
            check()
            if hovering:
                # 鼠标已移到悬停项，子菜单可先取得焦点。交给展开阶段确认后再处理中断。
                checkpoint(False, hovering=True)
            else:
                checkpoint(not committed)
            if not _click_target(win32gui.WindowFromPoint(pos), hwnd, menu):
                raise InputError("菜单目标被其他窗口遮挡")

        verify(point)
        if waypoint is not None:
            win32api.SetCursorPos(waypoint)
            sleep(.015)
            verify(point)
        win32api.SetCursorPos(point)
        sleep(.045)
        down, up = MOUSE["right" if how == "右键" else "left"]
        for i in range(2 if how == "双击" else 1):
            if i:
                sleep(.05)
            verify(point, hovering=how == "悬停")
            guard()
            verify(point, hovering=how == "悬停")
            if win32api.GetCursorPos() != point:
                raise InputError("操作期间鼠标被移动")
            if how != "悬停":
                # 第一下已发出后只检查停止和目标，不能因监控请求重放双击。
                committed = True
                if on_commit is not None:
                    on_commit()     # 从这里起点击可能已经生效，调用方不得重试
                _send(_mouse(down), _mouse(up))
