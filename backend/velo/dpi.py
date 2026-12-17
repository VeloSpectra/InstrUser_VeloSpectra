# SPDX-License-Identifier: GPL-3.0-only
"""DPI 感知：必须在创建任何窗口、调用任何坐标相关 API 之前设置。

设为 Per-Monitor V2 后，窗口矩形、截图、鼠标坐标都是物理像素，
多显示器各自不同的缩放比例也不会互相影响。
"""
import ctypes

_done = False


def set_dpi_aware() -> str:
    global _done
    if _done:
        return "already"
    _done = True
    user32 = ctypes.windll.user32
    try:  # Windows 10 1703+
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:  # Windows 8.1+
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    user32.SetProcessDPIAware()
    return "system"
