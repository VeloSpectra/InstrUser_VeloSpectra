# SPDX-License-Identifier: GPL-3.0-only
"""窗口管理：列出任务栏窗口、按规则重新绑定、恢复并置前、取位置和所在显示器。

坐标一律是物理像素（需先调用 dpi.set_dpi_aware）。
"""
from __future__ import annotations

import ctypes
import os
import ctypes.wintypes as wt
import time
from dataclasses import dataclass, asdict

import psutil
import win32api
import win32con
import win32gui
import win32process

_dwmapi = ctypes.windll.dwmapi
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
_SYSTEM_UI_CLASSES = frozenset(("#32768", "tooltips_class32", "SysShadow", "Progman", "WorkerW", "Shell_TrayWnd"))


@dataclass
class WinInfo:
    hwnd: int
    title: str
    process: str
    pid: int
    cls: str
    rect: tuple[int, int, int, int]  # left, top, width, height（不含阴影的可见边框）
    minimized: bool
    monitor: int  # 显示器序号，从 0 开始
    hung: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _cloaked(hwnd: int) -> bool:
    v = wt.DWORD()
    r = _dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
    return r == 0 and v.value != 0


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """窗口可见矩形（DWM 扩展边框，去掉 Win10/11 的透明阴影）。"""
    r = wt.RECT()
    if _dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                     ctypes.byref(r), ctypes.sizeof(r)) != 0:
        l, t, rr, b = win32gui.GetWindowRect(hwnd)
        return l, t, rr - l, b - t
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def covering_window(hwnd, area):
    """只检查目标上方实际相交的可见顶层窗口，包含不抢焦点的输入候选条。"""
    x, y, w, h = area
    seen = {hwnd}
    top = hwnd
    while True:
        top = win32gui.GetWindow(top, win32con.GW_HWNDPREV)
        if not top:
            return None
        if top in seen or len(seen) > 512:
            raise RuntimeError("窗口顺序发生变化，无法确认截图")
        seen.add(top)
        if not win32gui.IsWindowVisible(top) or win32gui.IsIconic(top) or _cloaked(top):
            continue
        l, t, width, height = window_rect(top)
        if max(l, x) < min(l+width, x+w) and max(t, y) < min(t+height, y+h):
            return top


def monitors() -> list[dict]:
    out = []
    for i, (hmon, _, _) in enumerate(win32api.EnumDisplayMonitors()):
        info = win32api.GetMonitorInfo(hmon)
        l, t, r, b = info["Monitor"]
        out.append({"index": i, "handle": int(hmon), "device": info["Device"],
                    "rect": (l, t, r - l, b - t), "primary": bool(info["Flags"] & 1)})
    return out


def _monitor_index(hwnd: int) -> int:
    hmon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    if not hmon:
        # 枚举后窗口可能已被销毁（例如刚关闭的弹窗），按窗口已失效处理，由调用方跳过。
        raise win32gui.error(1400, "MonitorFromWindow", "窗口句柄已失效")
    h = int(hmon)
    for m in monitors():
        if m["handle"] == h:
            return m["index"]
    return 0


def _process_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, OSError):
        return ""


def info(hwnd: int) -> WinInfo:
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    return WinInfo(
        hwnd=hwnd,
        title=win32gui.GetWindowText(hwnd),
        process=_process_name(pid),
        pid=pid,
        cls=win32gui.GetClassName(hwnd),
        rect=window_rect(hwnd),
        minimized=bool(win32gui.IsIconic(hwnd)),
        monitor=_monitor_index(hwnd),
        hung=bool(ctypes.windll.user32.IsHungAppWindow(hwnd)),
    )


def _is_taskbar_window(hwnd: int) -> bool:
    """近似任务栏规则：可见、有标题、非工具窗口；无所有者或带 APPWINDOW；未被 DWM 隐藏。"""
    if not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowText(hwnd):
        return False
    ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    if ex & win32con.WS_EX_TOOLWINDOW and not ex & win32con.WS_EX_APPWINDOW:
        return False
    if win32gui.GetWindow(hwnd, win32con.GW_OWNER) and not ex & win32con.WS_EX_APPWINDOW:
        return False
    return not _cloaked(hwnd)


def list_windows() -> list[WinInfo]:
    hwnds: list[int] = []
    win32gui.EnumWindows(lambda h, _: hwnds.append(h) or True, None)
    out = []
    for h in hwnds:
        try:
            if _is_taskbar_window(h):
                out.append(info(h))
        except Exception:  # 窗口在枚举过程中关闭
            continue
    return out


def desktop_mark() -> frozenset:
    """当前可见的顶层窗口句柄。动作开始前记下，失败后用 intruders 判断期间是否冒出了别的窗口。"""
    hwnds: list[int] = []
    win32gui.EnumWindows(lambda h, _: hwnds.append(h) or True, None)
    return frozenset(h for h in hwnds if win32gui.IsWindowVisible(h))


def intruders(mark: frozenset, own_pids) -> list[str]:
    """mark 之后新出现的、不属于 own_pids 的可见窗口，以及被别的程序抢走的前台窗口。返回便于日志的描述。"""
    found = {}

    def describe(h):
        try:
            _, pid = win32process.GetWindowThreadProcessId(h)
            if pid in own_pids or not win32gui.IsWindowVisible(h) or win32gui.IsIconic(h) or _cloaked(h):
                return
            l, t, r, b = win32gui.GetWindowRect(h)
            if r - l < 8 or b - t < 8:
                return
            found[h] = win32gui.GetWindowText(h).strip()[:40] or _process_name(pid) or win32gui.GetClassName(h)
        except Exception:  # 窗口在检查过程中关闭
            return

    for h in desktop_mark() - mark:
        describe(h)
    try:
        front = win32gui.GetForegroundWindow()
    except Exception:
        front = 0
    if front:
        describe(front)
    return list(found.values())


def process_stamp(pid: int) -> float:
    """PID 会重用，绑定始终包含进程创建时间。"""
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError, ValueError) as exc:
        raise LookupError("进程已退出或无法验证身份") from exc


def verify_process(pid: int, created: float) -> None:
    if not pid or pid == os.getpid() or process_stamp(pid) != created:
        raise LookupError("原进程已退出或 PID 已被复用，请重新绑定")


def verify_owner(hwnd: int, pid: int, created: float) -> None:
    current = identity(hwnd)
    if (current[0], current[3]) != (pid, created):
        raise LookupError("窗口已不属于绑定的进程")


def input_indicator(hwnd, cls):
    """无标题、无所有者的系统输入提示窗不属于仪器页面、菜单或报错框。"""
    return (cls in ("UAC_InputIndicatorOverlayWnd", "UAC Input Indicator")
            and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
            and not win32gui.GetWindowText(hwnd))


def process_windows(pid: int | None = None) -> list[WinInfo]:
    """含无标题窗口、独立顶层窗口和弹窗，不含工具自身、提示气泡和菜单。"""
    handles = []
    win32gui.EnumWindows(lambda h, _: handles.append(h) or True, None)
    result = []
    for h in handles:
        try:
            owner = win32process.GetWindowThreadProcessId(h)[1]
            if owner == os.getpid() or (pid is not None and owner != pid):
                continue
            if not win32gui.IsWindowVisible(h) or _cloaked(h):
                continue
            if win32gui.GetClassName(h) in _SYSTEM_UI_CLASSES:
                continue
            w = info(h)
            if input_indicator(h, w.cls):
                continue
            if w.pid == owner and (w.minimized or (w.rect[2] >= 40 and w.rect[3] >= 30)):
                result.append(w)
        except (win32gui.error, OSError, RuntimeError):
            continue  # 窗口正在切换
    return result


def process_target(pid: int, created: float, hwnd: int | None = None) -> WinInfo:
    verify_process(pid, created)
    candidates = [w for w in process_windows(pid) if hwnd is None or w.hwnd == hwnd]
    if not candidates:
        raise LookupError("所选窗口已关闭，请重新选择窗口")
    if len(candidates) != 1:
        raise LookupError("同一进程有多个窗口，请选择要截图的窗口")
    verify_owner(candidates[0].hwnd, pid, created)
    return candidates[0]


def popups(main: WinInfo) -> list[dict]:
    """只接受目标窗口拥有的弹窗，或进程只有一个主窗口时的独立对话框。

    弹窗可以在主窗口范围之外，甚至在另一个显示器上，所以各自按自己的位置截图。
    owned=True 表示有所有者窗口（典型的对话框/报错框），排在前面。
    """
    hwnds: list[int] = []
    win32gui.EnumWindows(lambda h, _: hwnds.append(h) or True, None)
    out = []
    for h in hwnds:
        if h == main.hwnd:
            continue
        try:
            if win32process.GetWindowThreadProcessId(h)[1] != main.pid:
                continue
            if not win32gui.IsWindowVisible(h) or win32gui.IsIconic(h) or _cloaked(h):
                continue
            r = window_rect(h)
            if r[2] < 40 or r[3] < 30:  # 忽略提示气泡、光标阴影之类的小窗口
                continue
            w = info(h)
            if input_indicator(h, w.cls):
                continue
            d = w.to_dict()
            d["owned"] = bool(win32gui.GetWindow(h, win32con.GW_OWNER))
            d["dialog"] = w.cls == "#32770"
            if d["owned"]:
                if win32gui.GetAncestor(h, win32con.GA_ROOTOWNER) != main.hwnd:
                    continue
            elif (not d["dialog"] and _is_taskbar_window(h)) or any(
                x not in (h, main.hwnd) and win32process.GetWindowThreadProcessId(x)[1] == main.pid
                and _is_taskbar_window(x) for x in hwnds
            ):
                continue
            out.append(d)
        except Exception:
            continue
    out.sort(key=lambda d: (not d["dialog"], not d["owned"]))
    return out


def alert_popups(main: WinInfo) -> list[dict]:
    """系统菜单和阴影不参与报错识别。按本次枚举的类名判断，不能永久屏蔽复用的句柄。"""
    return [p for p in popups(main) if p.get("cls") not in _SYSTEM_UI_CLASSES]


def match_rule(w: WinInfo) -> dict:
    """保存到配置里的窗口识别信息。"""
    return {"title": w.title, "process": w.process, "cls": w.cls}


def _matches(w: WinInfo, target: dict) -> bool:
    if target.get("process") and target["process"] != w.process:
        return False
    if target.get("cls") and target["cls"] != w.cls:
        return False
    return bool(target.get("title")) and target["title"] == w.title


def find(match: dict) -> WinInfo | None:
    """标题和指定的进程、类名必须匹配。拒绝按枚举顺序选择同名窗口。"""
    hits = [w for w in list_windows() if _matches(w, match)]
    if hits and match.get("labels"):
        from . import capture, vision
        labels = [vision.decode_image(v) for v in match["labels"]]
        matched = []
        def matches(img, candidate):
            threshold = match.get("threshold", vision.DEFAULT_THRESHOLD)
            if not match.get("report"):
                return vision.all_labels(img, labels, threshold)
            details = vision.label_details(img, labels, threshold)
            match["report"](candidate, img, details)
            return all(t["ok"] for t in details)

        for w in hits:
            try:
                img = capture.print_window(w.hwnd)
            except Exception:
                img = None
            if img is None or not matches(img, w):
                img, _, fg = capture.grab_window(w.hwnd, True)
                if not fg:
                    raise LookupError("无法验证候选窗口的身份标签")
                if not matches(img, w):
                    continue
            matched.append(w)
        if not matched:
            raise LookupError("没有窗口同时符合精确匹配条件和所有身份标签")
        hits = matched
    if len(hits) > 1:
        raise LookupError("多个窗口符合条件，请框选能区分仪器的固定身份标签")
    return hits[0] if hits else None


def resolve(target: dict) -> WinInfo:
    if target.get("hwnd"):
        h = int(target["hwnd"])
        if win32gui.IsWindow(h):
            w = info(h)
            if not any(target.get(k) for k in ("process", "cls", "title")) or _matches(w, target):
                return w
        raise LookupError("指定窗口已关闭或身份改变，请重新选择")
    w = find(target)
    if not w:
        raise LookupError(f"未找到精确匹配窗口：{target.get('title') or target}，请检查标题并重新选择")
    return w


def identity(hwnd: int) -> tuple:
    """同一运行期间允许标题变化，禁止句柄被另一进程复用。"""
    try:
        tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        return pid, tid, win32gui.GetClassName(hwnd), psutil.Process(pid).create_time()
    except (psutil.Error, win32gui.error, OSError) as exc:
        raise LookupError("无法验证窗口身份") from exc


def is_alive(w: WinInfo) -> bool:
    return bool(win32gui.IsWindow(w.hwnd)) and psutil.pid_exists(w.pid)


def _wait_settled(hwnd: int, timeout: float = 1.5) -> None:
    """恢复最小化有约 0.3 秒的动画：等窗口矩形连续不变，再留时间给程序重绘。"""
    end, last, same = time.time() + timeout, None, 0
    while time.time() < end and same < 3:
        time.sleep(0.05)
        r = window_rect(hwnd)
        same = same + 1 if r == last else 0
        last = r
    time.sleep(0.3)


def activate(hwnd: int, timeout: float = 2.0) -> bool:
    """恢复最小化并置前。返回是否成功成为前台窗口。"""
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _wait_settled(hwnd)
    if win32gui.GetForegroundWindow() == hwnd:
        return True
    # Windows 限制后台进程抢前台。依次尝试：直接置前 → 挂接前台线程输入后置前 → 发一个空按键事件后置前。
    # （不用常见的 Alt 键做法，因为 Alt 会激活前台程序的菜单栏。）
    user32 = ctypes.windll.user32
    for attempt in range(3):
        if attempt == 1:
            fg = win32gui.GetForegroundWindow()
            fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
            me = win32api.GetCurrentThreadId()
            if fg_tid and fg_tid != me:
                user32.AttachThreadInput(me, fg_tid, True)
                try:
                    win32gui.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                finally:
                    user32.AttachThreadInput(me, fg_tid, False)
        elif attempt == 2:
            win32api.keybd_event(0, 0, 0, 0)  # 虚拟键码 0，不会被任何程序当成按键
            user32.SetForegroundWindow(hwnd)
        else:
            user32.SetForegroundWindow(hwnd)
        end = time.time() + timeout / 3
        while time.time() < end:
            if win32gui.GetForegroundWindow() == hwnd:
                # 普通切换等待一次桌面合成并确认位置。最小化恢复仍走上面的稳定等待。
                start, initial = time.monotonic(), window_rect(hwnd)
                time.sleep(.04)
                try:
                    painted = _dwmapi.DwmFlush() == 0
                except (AttributeError, OSError):
                    painted = False
                if not painted or initial != window_rect(hwnd):
                    time.sleep(max(0, .15 - (time.monotonic() - start)))
                return win32gui.GetForegroundWindow() == hwnd
            time.sleep(0.05)
    return False
