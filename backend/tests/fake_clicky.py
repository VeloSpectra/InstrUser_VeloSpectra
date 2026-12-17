"""可点击、可输入的模拟仪器，用来测试执行引擎。

- Set temperature: 输入框，回车后生效
- Start 按钮：开始采集，光谱图变化约 3 秒后停止；采集结束后 Signal = 设定温度 × 40
- 把各控件的屏幕位置写到 --geom 指定的 JSON 文件，供测试脚本裁剪标签图

python tests/fake_clicky.py --geom geom.json
"""
import argparse
import json
import math
import random
import tkinter as tk
import ctypes

try:   # 与后台一样按物理像素工作，写出的控件坐标才能对上截图
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

ap = argparse.ArgumentParser()
ap.add_argument("--geom")
ap.add_argument("--title", default="Fake Clicky")
ap.add_argument("--notice", action="store_true", help="每次采集结束弹出 Notice 提示框")
ap.add_argument("--error", type=int, default=0, help="第 N 次采集结束弹出 Error 报错框")
ap.add_argument("--show-notice", action="store_true", help="启动时就弹出 Notice（用于截图标定）")
ap.add_argument("--plot", action="store_true", help="光谱图带坐标轴和刻度：X 400–700 nm 固定，Y 轴随峰高自动缩放")
a = ap.parse_args()

root = tk.Tk()
root.title(a.title)
root.geometry("560x420+260+160")
F = ("Segoe UI", 11)

tk.Label(root, text="Set temperature:", font=F).grid(row=0, column=0, sticky="e", padx=10, pady=8)
ent = tk.Entry(root, font=("Consolas", 12), width=10)
ent.grid(row=0, column=1, sticky="w")
ent.insert(0, "0")
btn = tk.Button(root, text="Start", font=F, width=8)
btn.grid(row=0, column=2, padx=10)
tk.Label(root, text="Signal:", font=F).grid(row=1, column=0, sticky="e", padx=10, pady=8)
sig = tk.Label(root, text="0", font=("Consolas", 12), width=10, anchor="w", relief="sunken", bg="white")
sig.grid(row=1, column=1, sticky="w")
tk.Label(root, text="Spectrum", font=F).grid(row=2, column=0, sticky="ne", padx=10, pady=8)
cv = tk.Canvas(root, width=360, height=220, bg="white", highlightthickness=1, highlightbackground="#888")
cv.grid(row=2, column=1, columnspan=2, sticky="w", pady=8)
status = tk.Label(root, text="Idle", font=F)
status.grid(row=3, column=1, sticky="w")
# 指示灯：空闲灰、采集中绿、完成蓝（带深色边框）
tk.Label(root, text="State", font=F).grid(row=3, column=0, sticky="e", padx=10)
lamp = tk.Canvas(root, width=28, height=28, highlightthickness=0)
lamp.grid(row=3, column=2, sticky="w")
LAMP = {"idle": "#9e9e9e", "run": "#2ecc40", "done": "#1f6fd1"}


def set_lamp(s):
    lamp.delete("all")
    lamp.create_oval(2, 2, 26, 26, fill=LAMP[s], outline="#333333", width=2)


set_lamp("idle")

state = {"set": 0.0, "left": 0, "log": []}


# --plot 时的绘图区（画布内坐标）
PX0, PX1, PY0, PY1 = 56, 350, 10, 182
XMIN, XMAX, PEAK_X, SIGMA = 400.0, 700.0, 550.0, 30.0


def nice(v):
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= v:
            return m * e


def draw_plot(noise):
    amp = state["set"] * 40 if state["set"] > 0 else 100.0
    state["amp"] = amp
    ymax = nice(amp * 1.15)
    state["ymax"] = ymax
    X = lambda v: PX0 + (v - XMIN) / (XMAX - XMIN) * (PX1 - PX0)
    Y = lambda v: PY1 - v / ymax * (PY1 - PY0)
    cv.create_line(PX0, PY0, PX0, PY1, PX1, PY1, fill="#000")
    for k in range(5):
        v = ymax * k / 4
        cv.create_line(PX0 - 4, Y(v), PX0, Y(v), fill="#000")
        cv.create_text(PX0 - 6, Y(v), text=f"{v:g}", anchor="e", font=("Segoe UI", 9))
    for v in (400, 500, 600, 700):
        cv.create_line(X(v), PY1, X(v), PY1 + 4, fill="#000")
        cv.create_text(X(v), PY1 + 7, text=str(v), anchor="n", font=("Segoe UI", 9))
    pts = []
    for i in range(0, 301, 2):
        xv = XMIN + i
        yv = amp * math.exp(-((xv - PEAK_X) / SIGMA) ** 2 / 2) + random.uniform(0, amp * 0.15) * noise
        pts += [X(xv), Y(yv)]
    cv.create_line(*pts, fill="#2a7ae2", width=2)


def draw(noise=1.0):
    cv.delete("all")
    if a.plot:
        return draw_plot(noise)
    pts = []
    for i in range(0, 360, 4):
        y = 180 - 120 * math.exp(-((i - 180) / 40) ** 2) * (state["set"] / 40 + 0.2) - random.uniform(0, 20) * noise
        pts += [i, y]
    cv.create_line(*pts, fill="#2a7ae2", width=2)


def on_enter(_=None):
    try:
        state["set"] = float(ent.get())
        state["log"].append(("set", ent.get()))
    except ValueError:
        pass


state["n"] = 0
state["pop"] = None


def popup(kind):
    """采集结束后的提示弹窗（--notice）或报错弹窗（--error N：第 N 次采集后）。"""
    d = tk.Toplevel(root)
    d.title("Notice" if kind == "notice" else "Error")
    d.transient(root)
    d.geometry("340x140+360+300")
    tk.Label(d, text="Acquisition complete" if kind == "notice" else "Error 5001: detector overheat",
             font=F).pack(pady=18)

    def ok():
        state["log"].append(("ok", kind))
        state["pop"] = None
        d.destroy()
    b = tk.Button(d, text="OK", font=F, width=8, command=ok)
    b.pack()
    state["pop"] = (d, b)


def tick():
    if state["left"] > 0:
        state["left"] -= 1
        draw()
        if state["left"] == 0:
            draw(0)
            sig.config(text=f"{state['set'] * 40:.0f}")
            status.config(text="Done")
            set_lamp("done")
            if a.error and state["n"] == a.error:
                popup("error")
            elif a.notice:
                popup("notice")
        root.after(100, tick)


def start():
    state["n"] += 1
    state["log"].append(("start", state["set"]))
    status.config(text="Acquiring")
    set_lamp("run")
    sig.config(text="---")
    state["left"] = 30
    tick()


ent.bind("<Return>", on_enter)
btn.config(command=start)
draw(0)


def dump():
    if not a.geom:
        return
    def g(w):
        return [w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()]
    labels = {w.cget("text"): g(w) for w in root.grid_slaves() if isinstance(w, tk.Label) and w.cget("relief") == "flat"}
    try:
        pop = {"ok": g(state["pop"][1]), "win": g(state["pop"][0])} if state["pop"] else None
    except tk.TclError:   # 弹窗刚被关掉
        pop = None
    with open(a.geom, "w", encoding="utf-8") as f:
        json.dump({"labels": labels, "entry": g(ent), "start": g(btn), "signal": g(sig), "canvas": g(cv), "lamp": g(lamp),
                   "plot": [cv.winfo_rootx() + PX0 + 1, cv.winfo_rooty() + PY0, PX1 - PX0 - 1, PY1 - PY0 + 2],
                   "xt": [cv.winfo_rootx() + PX0 - 30, cv.winfo_rooty() + PY1 + 3, PX1 - PX0 + 46, 22],
                   "yt": [cv.winfo_rootx(), cv.winfo_rooty() + PY0 - 10, PX0 - 3, PY1 - PY0 + 20],
                   "truth": {"peak": state.get("amp"), "pos": PEAK_X, "fwhm": 2 * math.sqrt(2 * math.log(2)) * SIGMA,
                             "ymax": state.get("ymax")},
                   "pop": pop, "log": state["log"]}, f)
    root.after(300, dump)


if a.show_notice:
    root.after(300, lambda: popup("notice"))
root.after(800, dump)
root.mainloop()
