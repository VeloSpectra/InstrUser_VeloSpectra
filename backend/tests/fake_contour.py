"""模拟仪器：一张填色康托图（等高线填色图），用来测试读康托图。

- X 0–100、Y 0–50（Y 向上），Z = 100 + 800·exp(-((x-62)²/2·12² + (y-20)²/2·8²))，最大值 900 在 (62, 20)
- --cmap jet|gray：色表；--colorbar：右边画色条和刻度（0–1000）；--grid：画灰色虚线网格（只在 jet 时有意义）
- --shift：Start 按钮让峰左移 10，并在约 2 秒内“变化”（用于测试图形稳定）
- 把各控件的屏幕位置写到 --geom 指定的 JSON 文件

python tests/fake_contour.py --geom geom.json --cmap jet --colorbar --grid
"""
import argparse
import base64
import ctypes
import json
import tkinter as tk

import cv2
import numpy as np

try:   # 与后台一样按物理像素工作，写出的控件坐标才能对上截图
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

ap = argparse.ArgumentParser()
ap.add_argument("--geom")
ap.add_argument("--title", default="Fake Contour")
ap.add_argument("--cmap", default="jet", choices=["jet", "gray"])
ap.add_argument("--colorbar", action="store_true")
ap.add_argument("--grid", action="store_true")
a = ap.parse_args()

root = tk.Tk()
root.title(a.title)
root.geometry("620x380+300+180")
F = ("Segoe UI", 11)
tk.Label(root, text="Intensity map", font=F).grid(row=0, column=0, sticky="nw", padx=10, pady=8)
cv = tk.Canvas(root, width=480, height=300, bg="white", highlightthickness=0)
cv.grid(row=0, column=1, pady=8)
btn = tk.Button(root, text="Start", font=F, width=8)
btn.grid(row=1, column=1, sticky="w")

PX0, PY0, PW, PH = 50, 20, 300, 200          # 绘图区（画布内坐标）
CBX, CBW = PX0 + PW + 30, 18                # 色条
XMIN, XMAX, YMIN, YMAX, ZMIN, ZMAX = 0.0, 100.0, 0.0, 50.0, 0.0, 1000.0
state = {"x0": 62.0, "y0": 20.0, "left": 0, "img": None}


def cmap(t):
    t = np.clip(t, 0, 1)
    if a.cmap == "gray":
        r = g = b = t
    else:
        r = np.clip(1.5 - np.abs(4 * t - 3), 0, 1)
        g = np.clip(1.5 - np.abs(4 * t - 2), 0, 1)
        b = np.clip(1.5 - np.abs(4 * t - 1), 0, 1)
    return np.round(np.stack([b, g, r], -1) * 255).astype(np.uint8)


def field(x0, y0):
    xs = XMIN + (np.arange(PW) + 0.5) / PW * (XMAX - XMIN)
    ys = YMAX - (np.arange(PH) + 0.5) / PH * (YMAX - YMIN)
    X, Y = np.meshgrid(xs, ys)
    return 100 + 800 * np.exp(-((X - x0) ** 2 / (2 * 12 ** 2) + (Y - y0) ** 2 / (2 * 8 ** 2)))


def photo(bgr):
    ok, png = cv2.imencode(".png", bgr)
    return tk.PhotoImage(data=base64.b64encode(png.tobytes()).decode())


def draw():
    cv.delete("all")
    Z = field(state["x0"], state["y0"])
    img = cmap((Z - ZMIN) / (ZMAX - ZMIN))
    state["img"] = photo(img)
    cv.create_image(PX0, PY0, image=state["img"], anchor="nw")
    X = lambda v: PX0 + (v - XMIN) / (XMAX - XMIN) * PW   # noqa: E731
    Y = lambda v: PY0 + PH - (v - YMIN) / (YMAX - YMIN) * PH   # noqa: E731
    if a.grid:
        for v in (20, 40, 60, 80):
            cv.create_line(X(v), PY0, X(v), PY0 + PH, fill="#808080", dash=(3, 3))
        for v in (10, 20, 30, 40):
            cv.create_line(PX0, Y(v), PX0 + PW, Y(v), fill="#808080", dash=(3, 3))
    cv.create_rectangle(PX0 - 1, PY0 - 1, PX0 + PW, PY0 + PH, outline="#000")
    for v in (0, 20, 40, 60, 80, 100):
        cv.create_line(X(v), PY0 + PH, X(v), PY0 + PH + 4, fill="#000")
        cv.create_text(X(v), PY0 + PH + 7, text=str(v), anchor="n", font=("Segoe UI", 9))
    for v in (0, 10, 20, 30, 40, 50):
        cv.create_line(PX0 - 4, Y(v), PX0, Y(v), fill="#000")
        cv.create_text(PX0 - 6, Y(v), text=str(v), anchor="e", font=("Segoe UI", 9))
    if a.colorbar:
        t = 1 - (np.arange(PH) + 0.5) / PH
        bar = np.repeat(cmap(t)[:, None, :], CBW, axis=1)
        state["bar"] = photo(bar)
        cv.create_image(CBX, PY0, image=state["bar"], anchor="nw")
        cv.create_rectangle(CBX - 1, PY0 - 1, CBX + CBW, PY0 + PH, outline="#000")
        for v in range(0, 1001, 200):
            yy = PY0 + PH - v / ZMAX * PH
            cv.create_line(CBX + CBW, yy, CBX + CBW + 4, yy, fill="#000")
            cv.create_text(CBX + CBW + 6, yy, text=str(v), anchor="w", font=("Segoe UI", 9))


def tick():
    if state["left"] > 0:
        state["left"] -= 1
        state["x0"] -= 0.5
        draw()
        root.after(100, tick)


def start():
    state["left"] = 20
    tick()


btn.config(command=start)
draw()


def dump():
    if a.geom:
        rx, ry = cv.winfo_rootx(), cv.winfo_rooty()
        lab = root.grid_slaves(row=0, column=0)[0]
        with open(a.geom, "w", encoding="utf-8") as f:
            json.dump({"label": [lab.winfo_rootx(), lab.winfo_rooty(), lab.winfo_width(), lab.winfo_height()],
                       "start": [btn.winfo_rootx(), btn.winfo_rooty(), btn.winfo_width(), btn.winfo_height()],
                       "plot": [rx + PX0, ry + PY0, PW, PH],
                       "xt": [rx + PX0 - 20, ry + PY0 + PH + 5, PW + 40, 20],
                       "yt": [rx + 2, ry + PY0 - 10, PX0 - 9, PH + 20],
                       "cb": [rx + CBX, ry + PY0, CBW, PH],
                       "zt": [rx + CBX + CBW + 5, ry + PY0 - 10, 40, PH + 20],
                       "truth": {"max": 900.0, "x": state["x0"], "y": state["y0"], "min": float(field(state["x0"], state["y0"]).min()),
                                 "mean": float(field(state["x0"], state["y0"]).mean())}}, f)
    root.after(300, dump)


root.after(500, dump)
root.mainloop()
