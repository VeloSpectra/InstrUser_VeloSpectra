# SPDX-License-Identifier: GPL-3.0-only
"""截图：按屏幕区域截（所见即所得，坐标可直接用于点击），或用 PrintWindow 采集窗口本身，供识别、监控和只读输出使用。

返回 OpenCV 用的 BGR numpy 数组。坐标为物理像素，支持多显示器和负坐标。
"""
from __future__ import annotations

import ctypes
import logging
import win32con
import win32process
import threading

import mss
import numpy as np
import win32gui
import win32ui

from . import window
from .monitoring import check_sampling

_local = threading.local()  # mss 实例不能跨线程共享


def _sct() -> mss.base.MSSBase:
    s = getattr(_local, "sct", None)
    if s is None:
        s = _local.sct = mss.mss()
    return s


def grab_region(left: int, top: int, width: int, height: int) -> np.ndarray:
    shot = _sct().grab({"left": int(left), "top": int(top), "width": int(width), "height": int(height)})
    return np.ascontiguousarray(np.asarray(shot)[:, :, :3])  # BGRA → BGR


class DesktopChanged(RuntimeError):
    """截图期间无法确认前台状态。"""


class Covered(DesktopChanged):
    """本次需要前台操作的仪器截图被其它窗口覆盖。"""
    def __init__(self, bounds, external):
        self.bounds, self.external = bounds, external
        super().__init__("仪器窗口被其它程序遮挡" if external else "仪器窗口被同一进程的弹窗遮挡")


class ComparedFrame(np.ndarray):
    """仍使用前台原始像素，另持有同次采集的窗口图，只用于核对实际操作区域。"""
    reference: np.ndarray


def verify_region(image, rect):
    if not isinstance(image, ComparedFrame):
        return
    x, y, w, h = rect
    if (min(x, y) < 0 or min(w, h) < 1 or y+h > image.shape[0] or x+w > image.shape[1]
            or not np.array_equal(image[y:y+h, x:x+w], image.reference[y:y+h, x:x+w])):
        raise Covered(None, True)


_reported_covers = set()


def _compare_layer(hwnd, cover, bounds, rect):
    # 外部浮层的矩形可能覆盖整块桌面。只在两份新图确实吻合时按区域复核。
    try:
        if win32process.GetWindowThreadProcessId(cover)[1] == win32process.GetWindowThreadProcessId(hwnd)[1]:
            return None
        style = win32gui.GetWindowLong(cover, win32con.GWL_EXSTYLE)
        kind = win32gui.GetClassName(cover)
        if (kind, style) not in _reported_covers:
            logging.getLogger(__name__).info("前方浮窗 class=%s exstyle=%#x rect=%s", kind, style, window.window_rect(cover))
            _reported_covers.add((kind, style))
        if rect != bounds or not style & (win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT):
            return None
        ref = print_window(hwnd)
        if ref is None or ref.shape[:2] != (rect[3], rect[2]) or ref.max() < 10:
            return None
        screen = grab_region(*rect)
        if screen.shape != ref.shape or np.count_nonzero(screen != ref) > screen.size * .10:
            return None
        frame = screen.view(ComparedFrame)
        frame.reference = ref
        return frame
    except (win32gui.error, win32ui.error, RuntimeError, OSError, ValueError):
        return None


def _guarded_frame(hwnd, bounds, rect):
    """截取前后都确认窗口在前台且未被遮挡。有遮挡时返回可比较的分层帧，持续遮挡则抛出 Covered。"""
    from . import inputq
    # 截图前后都查遮挡和焦点，短暂遮挡消失后只重截图，不重发任何动作。
    def check():
        try:
            cover = window.covering_window(hwnd, rect)
            stable = win32gui.GetForegroundWindow() == hwnd and window.window_rect(hwnd) == bounds
        except (win32gui.error, RuntimeError) as exc:
            raise DesktopChanged("窗口状态发生变化，已丢弃本帧") from exc
        if not stable:
            raise DesktopChanged("仪器窗口失去焦点或位置发生变化，已丢弃本帧")
        return cover

    for delay in (0, .06, .12):
        if delay:
            inputq.sleep(delay)
        cover = check()
        if cover:
            compared = _compare_layer(hwnd, cover, bounds, rect)
            if compared is not None and check() == cover:
                return compared
        else:
            image = grab_region(*rect)
            cover = check()
            if not cover:
                return image
    owner = window.win32process.GetWindowThreadProcessId
    try:
        external = owner(cover)[1] != owner(hwnd)[1]
    except win32gui.error as exc:
        raise DesktopChanged("遮挡窗口发生变化，已丢弃本帧") from exc
    raise Covered(bounds, external)


def grab_window(hwnd: int, activate: bool = True, *, guard=False) -> tuple[np.ndarray, tuple[int, int, int, int], bool]:
    """截取窗口所在的屏幕区域。activate=True 时先恢复并置前，避免被遮挡。

    返回 (图像, 窗口矩形, 是否成功置前)。
    """
    ok = window.activate(hwnd) if activate else win32gui.GetForegroundWindow() == hwnd
    l, t, w, h = window.window_rect(hwnd)
    # 窗口可能有一部分在所有显示器之外（例如被拖出屏幕的弹窗），只截可见部分
    v = _sct().monitors[0]  # 所有显示器合起来的虚拟屏幕
    x0, y0 = max(l, v["left"]), max(t, v["top"])
    x1, y1 = min(l + w, v["left"] + v["width"]), min(t + h, v["top"] + v["height"])
    if x1 <= x0 or y1 <= y0:
        raise RuntimeError("窗口不在任何显示器的可见范围内（可能已最小化）")
    rect = (x0, y0, x1 - x0, y1 - y0)
    if guard:
        if not ok:
            raise DesktopChanged("未能确认仪器窗口在前台，已丢弃本帧")
        return _guarded_frame(hwnd, (l, t, w, h), rect), rect, True
    return grab_region(*rect), rect, ok


def delayed_menu(hwnd, delay, busy, label, offset):
    """提前置前一次，倒计时结束后仅读取屏幕像素，避免关闭已展开的列表。"""
    import time
    from . import inputq, vision
    identity = window.identity(hwnd)
    before, bounds, focused = grab_window(hwnd, activate=True)
    if not focused:
        raise RuntimeError("无法切换至仪器窗口")
    parent_bounds = window.window_rect(hwnd)
    existing = inputq.visible_menus(hwnd)
    time.sleep(delay)
    if busy():
        raise RuntimeError("运行期间不能标定下拉列表")
    if not win32gui.IsWindow(hwnd) or window.identity(hwnd) != identity:
        raise RuntimeError("仪器窗口已改变，已取消截图")
    found = vision.locate(before, vision.decode_image(label), offset)
    if not found["found"] or not found["box_rect"]:
        raise RuntimeError("在展开前的画面中没有找到值框，请检查标签和输入框位置")
    x, y, w, h = found["box_rect"]
    box = (bounds[0] + x, bounds[1] + y, w, h)
    menus = inputq.menu_candidates(existing, inputq.visible_menus(hwnd), box)
    fg = win32gui.GetForegroundWindow()
    if fg != hwnd and fg not in menus:
        raise RuntimeError("仪器窗口已失去焦点，请重新截取")
    if len(menus) > 1:
        raise RuntimeError("值框附近有多个候选窗口，请只展开一个下拉菜单")
    target = next(iter(menus), hwnd)
    stamp = menus.get(target)
    img, rect, _ = grab_window(target, activate=False)
    if win32gui.GetForegroundWindow() != fg or (target != hwnd and not inputq.menu_valid(target, hwnd, stamp)):
        raise RuntimeError("截图期间下拉窗口发生变化，请重新截取")
    if window.window_rect(hwnd) != parent_bounds:
        raise RuntimeError("标定过程中仪器窗口移动，请重新截取")
    anchor = [bounds[0] + x - rect[0], bounds[1] + y - rect[1], w, h]
    return img, rect, (target if target != hwnd else None), anchor


def print_window(hwnd: int) -> np.ndarray | None:
    """不置前截取窗口内容。部分用 DirectX/OpenGL 绘制的程序会得到黑图；最小化窗口返回 None。"""
    check_sampling()
    if win32gui.IsIconic(hwnd):
        return None
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    w, h = r - l, b - t
    if w <= 0 or h <= 0:
        return None
    hdc = win32gui.GetWindowDC(hwnd)
    src = win32ui.CreateDCFromHandle(hdc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(src, w, h)
        mem.SelectObject(bmp)
        check_sampling()
        if not ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 2):  # PW_RENDERFULLCONTENT
            return None
        check_sampling()
        buf = bmp.GetBitmapBits(True)
        img = np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, :3].copy()
    finally:
        win32gui.DeleteObject(bmp.GetHandle())
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)
    # 裁掉 GetWindowRect 与可见边框之间的透明阴影
    vl, vt, vw, vh = window.window_rect(hwnd)
    x0, y0 = max(0, vl - l), max(0, vt - t)
    return img[y0:y0 + vh, x0:x0 + vw]
