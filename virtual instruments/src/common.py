"""模拟仪器共用的小部件：曲线图、指示灯、七段数码管。只用 tkinter，不依赖第三方库。"""
import ctypes
import json
import os
from pathlib import Path
import sys


def _locale():
    # Use a fixed language while this particular calibrated window is open.
    if "--lang" in sys.argv and sys.argv.index("--lang") + 1 < len(sys.argv):
        requested = sys.argv[sys.argv.index("--lang") + 1]
        if requested in ("zh-CN","en-US"):
            return requested
    try:
        folder = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "InstrUser_VeloSpectra"
        value = json.loads((folder / "language.json").read_text(encoding="utf8"))["choice"]
        if value in ("zh-CN", "en-US"):
            return value
    except (OSError, ValueError, TypeError, KeyError):
        pass
    try:
        return "zh-CN" if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff) == 4 else "en-US"
    except (AttributeError, OSError):
        return "zh-CN"


LANGUAGE = _locale()


def is_english():
    return LANGUAGE == "en-US"


def tr(chinese, english):
    return english if is_english() else chinese


import math
import tkinter as tk


def init_dpi():
    """让窗口在高分屏下清晰（不改系统 DPI 设置，只声明本进程感知 DPI）。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def nice_ticks(lo, hi, n=6):
    if not hi > lo:
        hi = lo + 1.0
    span = hi - lo
    raw = span / max(1, n)
    mag = 10 ** math.floor(math.log10(raw))
    step = mag
    for m in (1, 2, 5, 10):
        step = m * mag
        if span / step <= n:
            break
    k = math.ceil(lo / step - 1e-9)
    ticks = []
    while k * step <= hi + step * 1e-9:
        ticks.append(k * step)
        k += 1
    dec = max(0, math.ceil(-math.log10(step) - 1e-9))
    return ticks, dec


class Plot(tk.Canvas):
    """简单的折线图：自动/固定坐标范围、网格、刻度、坐标轴标题、水平参考线、图例。"""

    def __init__(self, master, width=500, height=300, bg="white", fg="black", grid="#dddddd",
                 font=("Segoe UI", 9), title="", xlabel="", ylabel="", margins=(64, 24, 16, 44),
                 frame_color=None, **kw):
        super().__init__(master, width=width, height=height, bg=bg, highlightthickness=0, **kw)
        self.fg, self.gridc, self.font = fg, grid, font
        self.frame_color = frame_color or fg
        self.title, self.xlabel, self.ylabel = title, xlabel, ylabel
        self.m = margins
        self.series = {}
        self.hlines = []
        self.xr = None
        self.yr = None
        self.show_grid = True
        self.legend = False
        self.markers = []  # (x, y, text)
        self.bind("<Configure>", lambda e: self.redraw())

    def set_series(self, name, xs, ys, color="#1f77b4", width=1.5, dash=None):
        self.series[name] = (list(xs), list(ys), color, width, dash)

    def redraw(self):
        self.delete("all")
        W, H = self.winfo_width(), self.winfo_height()
        if W < 60 or H < 60:
            return
        l, t, r, b = self.m
        x0, y0, x1, y1 = l, t, W - r, H - b
        allx = [x for s in self.series.values() for x in s[0]]
        ally = [y for s in self.series.values() for y in s[1] if y == y] + [h[0] for h in self.hlines]
        xr = self.xr or ((min(allx), max(allx)) if allx else (0.0, 1.0))
        if xr[1] <= xr[0]:
            xr = (xr[0], xr[0] + 1.0)
        if self.yr:
            yr = self.yr
        elif ally:
            lo, hi = min(ally), max(ally)
            pad = (hi - lo) * 0.08 or max(abs(hi) * 0.05, 1.0)
            yr = (lo - pad, hi + pad)
        else:
            yr = (0.0, 1.0)

        def sx(x):
            return x0 + (x - xr[0]) / (xr[1] - xr[0]) * (x1 - x0)

        def sy(y):
            return y1 - (y - yr[0]) / (yr[1] - yr[0]) * (y1 - y0)

        xt, xd = nice_ticks(xr[0], xr[1], max(2, int((x1 - x0) / 85)))
        yt, yd = nice_ticks(yr[0], yr[1], max(2, int((y1 - y0) / 40)))
        for v in xt:
            X = sx(v)
            if self.show_grid:
                self.create_line(X, y0, X, y1, fill=self.gridc)
            self.create_line(X, y1, X, y1 + 4, fill=self.fg)
            self.create_text(X, y1 + 6, text=f"{v:.{xd}f}", anchor="n", fill=self.fg, font=self.font)
        for v in yt:
            Y = sy(v)
            if self.show_grid:
                self.create_line(x0, Y, x1, Y, fill=self.gridc)
            self.create_line(x0 - 4, Y, x0, Y, fill=self.fg)
            self.create_text(x0 - 6, Y, text=f"{v:.{yd}f}", anchor="e", fill=self.fg, font=self.font)
        for yv, c, dash in self.hlines:
            if yr[0] <= yv <= yr[1]:
                self.create_line(x0, sy(yv), x1, sy(yv), fill=c, dash=dash or (6, 4), width=1.5)
        for name, (xs, ys, c, w, dash) in self.series.items():
            pts = []
            for x, y in zip(xs, ys):
                if xr[0] <= x <= xr[1] and y == y:
                    pts += [sx(x), min(max(sy(y), y0), y1)]
            if len(pts) >= 4:
                self.create_line(*pts, fill=c, width=w, dash=dash)
        for x, y, text in self.markers:
            if xr[0] <= x <= xr[1] and yr[0] <= y <= yr[1]:
                X, Y = sx(x), sy(y)
                self.create_polygon(X, Y - 3, X - 5, Y - 12, X + 5, Y - 12, fill="#d62728", outline="")
                self.create_text(X, Y - 14, text=text, anchor="s", fill=self.fg, font=self.font)
        self.create_rectangle(x0, y0, x1, y1, outline=self.frame_color)
        if self.xlabel:
            self.create_text((x0 + x1) / 2, H - 4, text=self.xlabel, anchor="s", fill=self.fg, font=self.font)
        if self.ylabel:
            self.create_text(12, (y0 + y1) / 2, text=self.ylabel, angle=90, fill=self.fg, font=self.font)
        if self.title:
            self.create_text((x0 + x1) / 2, 4, text=self.title, anchor="n", fill=self.fg, font=self.font)
        if self.legend:
            yy = y0 + 8
            for name, s in self.series.items():
                self.create_line(x1 - 110, yy, x1 - 88, yy, fill=s[2], width=2, dash=s[4])
                self.create_text(x1 - 84, yy, text=name, anchor="w", fill=self.fg, font=self.font)
                yy += 16


class Led(tk.Canvas):
    """圆形指示灯。set(True/False) 或 set(color=...)。"""

    def __init__(self, master, size=14, bg=None, off="#5a5a5a", on="#2ecc40", outline="#222222"):
        if bg is None:
            try:
                bg = master.cget("bg")
            except tk.TclError:
                bg = "SystemButtonFace"
        super().__init__(master, width=size + 4, height=size + 4, bg=bg, highlightthickness=0)
        self.off_c, self.on_c = off, on
        self.o = self.create_oval(2, 2, size + 2, size + 2, fill=off, outline=outline)
        self.hl = self.create_oval(5, 5, 5 + size * 0.35, 5 + size * 0.35, fill="", outline="")
        self.state = False

    def set(self, state=True, color=None):
        self.state = bool(state)
        self.itemconfig(self.o, fill=color or (self.on_c if state else self.off_c))


SEGS = {'0': 'abcdef', '1': 'bc', '2': 'abged', '3': 'abgcd', '4': 'fgbc', '5': 'afgcd', '6': 'afgecd',
        '7': 'abc', '8': 'abcdefg', '9': 'abcdfg', '-': 'g', ' ': '', 'E': 'afged', 'r': 'eg', 'o': 'cdeg',
        'P': 'abefg', 'L': 'fed', 'H': 'bcefg', 'C': 'afed', 'n': 'ceg', 'A': 'abcefg', 'U': 'bcdef',
        'S': 'afgcd', 't': 'fged', 'F': 'afge', 'd': 'bcdeg', 'b': 'fgcde'}


class SevenSeg(tk.Canvas):
    """七段数码管显示（画在画布上的，不是文字）。"""

    def __init__(self, master, digits=6, h=56, on="#ff3b1f", off="#3a1410", bg="#140707"):
        self.n, self.h = digits, h
        self.w = h * 0.55
        self.gap = h * 0.28
        self.t = max(3, h * 0.11)
        W = int(digits * (self.w + self.gap) + self.gap + 8)
        super().__init__(master, width=W, height=int(h + self.t * 2 + 12), bg=bg, highlightthickness=0)
        self.on, self.off = on, off
        self.text = None
        self.show("")

    def show(self, text):
        if text == self.text:
            return
        self.text = text
        cells = []
        for ch in str(text):
            if ch == '.' and cells and not cells[-1][1]:
                cells[-1] = (cells[-1][0], True)
            else:
                cells.append((ch, False))
        cells = [(' ', False)] * max(0, self.n - len(cells)) + cells[-self.n:]
        self.delete("all")
        h, w, t = self.h, self.w, self.t
        for i, (ch, dot) in enumerate(cells):
            x = self.gap + i * (w + self.gap) + 4
            y = t + 6
            lit = SEGS.get(ch, '')
            sl = 0.08

            def P(px, py):
                return px + (y + h - py) * sl, py

            segs = {'a': (P(x + t, y), P(x + w - t, y)),
                    'b': (P(x + w, y + t), P(x + w, y + h / 2 - t)),
                    'c': (P(x + w, y + h / 2 + t), P(x + w, y + h - t)),
                    'd': (P(x + t, y + h), P(x + w - t, y + h)),
                    'e': (P(x, y + h / 2 + t), P(x, y + h - t)),
                    'f': (P(x, y + t), P(x, y + h / 2 - t)),
                    'g': (P(x + t, y + h / 2), P(x + w - t, y + h / 2))}
            for k, (p, q) in segs.items():
                self.create_line(*p, *q, width=t, capstyle="round", fill=self.on if k in lit else self.off)
            dx, dy = P(x + w + self.gap * 0.45, y + h)
            self.create_oval(dx - t * 0.6, dy - t * 0.6, dx + t * 0.6, dy + t * 0.6, outline="",
                             fill=self.on if dot else self.off)
