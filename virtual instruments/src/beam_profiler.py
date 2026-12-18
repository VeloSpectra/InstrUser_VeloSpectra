"""模拟光斑分析仪 BeamView —— 深色科技风格（中文界面）。

覆盖：菜单（含子菜单单选/复选）、扁平工具按钮、伪彩色光斑图像 + 色标、X/Y 剖面曲线、
滑块（曝光/增益）、分页选项卡、下拉框、复选框、只读数值框、指示灯、日志列表、报错/警告弹窗。
"""
from common import tr, is_english
import math
import random
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from common import init_dpi, Plot, Led

BG = "#16191d"
PANEL = "#20252b"
FG = "#d8dee6"
DIM = "#8a96a3"
ACC = "#18c0d8"
IW, IH = 200, 150      # 传感器像素（显示时放大）
ZOOM = 3
PIX_UM = 5.5           # 每像素 µm
FULL = 4095


def lut(name):
    out = []
    for i in range(256):
        t = i / 255
        if name == tr("灰度", "Grayscale"):
            r = g = b = t
        elif name == tr("热度", "Heat"):
            r, g, b = min(1, 3 * t), min(1, max(0, 3 * t - 1)), min(1, max(0, 3 * t - 2))
        else:  # 彩虹
            r = min(1, max(0, 1.5 - abs(4 * t - 3)))
            g = min(1, max(0, 1.5 - abs(4 * t - 2)))
            b = min(1, max(0, 1.5 - abs(4 * t - 1)))
        out.append("#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255)))
    return out


class App:
    def __init__(self, root):
        self.root = root
        root.title(tr("BeamView 光斑分析仪  v2.3", "BeamView Beam Profiler  v2.3"))
        root.geometry("1220x780")
        root.configure(bg=BG)
        self.running = False
        self.connected = True
        self.laser_on = True
        self.drift = tk.BooleanVar(value=True)
        self.cross = tk.BooleanVar(value=True)
        self.ellipse = tk.BooleanVar(value=True)
        self.palette = tk.StringVar(value=tr("彩虹", "Rainbow"))
        self.exp = tk.DoubleVar(value=10.0)
        self.gain = tk.DoubleVar(value=6.0)
        self.auto_exp = tk.BooleanVar(value=False)
        self.bg_sub = tk.BooleanVar(value=False)
        self.fps = tk.StringVar(value="10")
        self.frames = 0
        self.lost_warned = False
        self.cx, self.cy = IW * 0.52, IH * 0.47
        self.wx, self.wy = 30.0, 22.0
        self.rd = {k: tk.StringVar(value="---") for k in ("cx", "cy", "dx", "dy", "ell", "peak", "sat", "fps")}
        self.lutc = lut(self.palette.get())
        self.img = tk.PhotoImage(width=IW, height=IH)
        self._style()
        self._menu()
        self._toolbar()
        self._body()
        self.last = 0.0
        self.root.after(100, self.tick)
        self.log(tr("相机 BV-CMOS-1/2\" 已连接", "Camera BV-CMOS-1/2\" Connected"))

    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=PANEL, foreground=FG, fieldbackground="#2b3138", bordercolor="#3a424b")
        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab", background="#2b3138", foreground=DIM, padding=(14, 5))
        s.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", ACC)])
        s.configure("TCombobox", arrowcolor=FG, foreground=FG)
        s.map("TCombobox", fieldbackground=[("readonly", "#2b3138")], foreground=[("readonly", FG)])
        s.configure("TCheckbutton", background=PANEL, foreground=FG)
        s.map("TCheckbutton", background=[("active", PANEL)])
        s.configure("Horizontal.TScale", background=PANEL, troughcolor="#3a424b")
        self.root.option_add("*TCombobox*Listbox.background", "#2b3138")
        self.root.option_add("*TCombobox*Listbox.foreground", FG)

    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label=tr("保存图像...", "Save Image..."), command=self.save)
        f.add_command(label=tr("导出测量结果...", "Export Results..."), command=self.export)
        f.add_separator()
        f.add_command(label=tr("退出", "Exit"), command=self.root.destroy)
        m.add_cascade(label=tr("文件(F)", "File(F)"), menu=f, underline=3)
        a = tk.Menu(m, tearoff=0)
        a.add_command(label=tr("开始采集", "Start Acquisition"), accelerator="Space", command=self.start)
        a.add_command(label=tr("停止采集", "Stop acquisition"), command=self.stop)
        a.add_command(label=tr("单帧采集", "Single Frame"), command=self.single)
        a.add_separator()
        a.add_command(label=tr("采集背景", "Capture Background"), command=self.take_bg)
        m.add_cascade(label=tr("采集(A)", "Acquire(A)"), menu=a, underline=3)
        v = tk.Menu(m, tearoff=0)
        pm = tk.Menu(v, tearoff=0)
        for p in (tr("彩虹", "Rainbow"), tr("热度", "Heat"), tr("灰度", "Grayscale")):
            pm.add_radiobutton(label=p, value=p, variable=self.palette, command=self.pal_changed)
        v.add_cascade(label=tr("调色板", "Palette"), menu=pm)
        v.add_checkbutton(label=tr("显示十字线", "Show Crosshairs"), variable=self.cross)
        v.add_checkbutton(label=tr("显示 D4σ 椭圆", "Display D4σ Ellipse"), variable=self.ellipse)
        m.add_cascade(label=tr("视图(V)", "View(V)"), menu=v, underline=3)
        sm = tk.Menu(m, tearoff=0)
        sm.add_checkbutton(label=tr("光斑缓慢漂移", "Slow Beam Drift"), variable=self.drift)
        sm.add_command(label=tr("激光器关闭/打开", "Toggle Laser"), command=self.sim_laser)
        sm.add_command(label=tr("相机连接中断", "Camera Disconnected"), command=self.sim_cam)
        sm.add_command(label=tr("重新连接相机", "Reconnect Camera"), command=self.reconnect)
        m.add_cascade(label=tr("模拟故障(S)", "Simulate Fault(S)"), menu=sm, underline=5)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label=tr("关于 BeamView", "About BeamView"), command=lambda: messagebox.showinfo(
            tr("关于", "About"), tr("BeamView 光斑分析仪 v2.3\n用于 GUI 自动化测试的模拟软件", "BeamView Beam Profiler v2.3\nFor GUI Simulation software for automated testing")))
        m.add_cascade(label=tr("帮助(H)", "Help(H)"), menu=h, underline=3)
        self.root.config(menu=m)
        self.root.bind("<space>", lambda e: self.stop() if self.running else self.start())

    def _btn(self, parent, text, cmd, color=ACC):
        b = tk.Button(parent, text=text, command=cmd, bg="#2b3138", fg=color, activebackground="#38414b",
                      activeforeground=color, relief="flat", bd=0, padx=14, pady=6, font=(tr("Microsoft YaHei UI", "Segoe UI"), 10, "bold"),
                      cursor="hand2")
        return b

    def _toolbar(self):
        tb = tk.Frame(self.root, bg=BG)
        tb.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(tb, text="◉ BeamView", bg=BG, fg=ACC, font=("Segoe UI Semibold", 15)).pack(side="left", padx=(0, 18))
        self._btn(tb, tr("▶ 开始", "▶ Start"), self.start, "#44e08a").pack(side="left", padx=3)
        self._btn(tb, tr("■ 停止", "■ Stop"), self.stop, "#ff6b6b").pack(side="left", padx=3)
        self._btn(tb, tr("◎ 单帧", "◎ Single"), self.single).pack(side="left", padx=3)
        self._btn(tb, tr("⊘ 采集背景", "⊘ Capture Background"), self.take_bg).pack(side="left", padx=3)
        self._btn(tb, tr("💾 保存", "💾 Save"), self.save, FG).pack(side="left", padx=3)
        self.v_state = tk.StringVar(value=tr("已停止", "Stopped"))
        tk.Label(tb, textvariable=self.v_state, bg=BG, fg=DIM, font=(tr("Microsoft YaHei UI", "Segoe UI"), 10)).pack(side="right", padx=6)
        self.led_run = Led(tb, bg=BG, on="#44e08a", off="#3a424b")
        self.led_run.pack(side="right")

    def _body(self):
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=8, pady=4)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)

        top = tk.Frame(left, bg=PANEL)
        top.pack(fill="x")
        self.cv = tk.Canvas(top, width=IW * ZOOM, height=IH * ZOOM, bg="black", highlightthickness=0)
        self.cv.pack(side="left", padx=8, pady=8)
        self.big = self.img.zoom(ZOOM, ZOOM)
        self.cv_img = self.cv.create_image(0, 0, anchor="nw", image=self.big)
        self.cbar = tk.Canvas(top, width=74, height=IH * ZOOM + 16, bg=PANEL, highlightthickness=0)
        self.cbar.pack(side="left", pady=0)
        self.draw_cbar()

        prof = tk.Frame(left, bg=BG)
        prof.pack(fill="both", expand=True, pady=(8, 0))
        kw = dict(bg=PANEL, fg=FG, grid="#323a43", font=(tr("Microsoft YaHei UI", "Segoe UI"), 8), margins=(52, 22, 10, 36),
                  frame_color="#4a545f")
        self.px = Plot(prof, width=340, height=220, title=tr("X 剖面", "X Profile"), xlabel="X (µm)", ylabel=tr("强度", "Intensity"), **kw)
        self.px.pack(side="left", fill="both", expand=True, padx=(0, 4))
        self.py = Plot(prof, width=340, height=220, title=tr("Y 剖面", "Y Profile"), xlabel="Y (µm)", ylabel=tr("强度", "Intensity"), **kw)
        self.py.pack(side="left", fill="both", expand=True, padx=(4, 0))
        for p in (self.px, self.py):
            p.yr = (0, FULL * 1.05)

        right = tk.Frame(body, bg=BG, width=330)
        right.pack(side="left", fill="y", padx=(10, 0))
        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)
        t1 = tk.Frame(nb, bg=PANEL, padx=12, pady=10)
        t2 = tk.Frame(nb, bg=PANEL, padx=12, pady=10)
        t3 = tk.Frame(nb, bg=PANEL, padx=6, pady=6)
        nb.add(t1, text=tr("测量结果", "Results"))
        nb.add(t2, text=tr("相机设置", "Camera Settings"))
        nb.add(t3, text=tr("日志", "Log"))

        rows = ((tr("质心 X (µm)", "Centroid X (µm)"), "cx"), (tr("质心 Y (µm)", "Centroid Y (µm)"), "cy"), (tr("D4σ 宽度 X (µm)", "D4σ Width X (µm)"), "dx"), (tr("D4σ 宽度 Y (µm)", "D4σ Width Y (µm)"), "dy"),
                (tr("椭圆度", "Ellipticity"), "ell"), (tr("峰值 (counts)", "Peak (counts)"), "peak"), (tr("饱和度 (%)", "Saturation (%)"), "sat"), (tr("帧率 (fps)", "Frame Rate (fps)"), "fps"))
        for i, (t, k) in enumerate(rows):
            tk.Label(t1, text=t, bg=PANEL, fg=DIM, font=(tr("Microsoft YaHei UI", "Segoe UI"), 10)).grid(row=i, column=0, sticky="w", pady=5)
            tk.Label(t1, textvariable=self.rd[k], bg="#111417", fg="#7ff3ff", width=10, anchor="e",
                     font=("Consolas", 14, "bold"), padx=6).grid(row=i, column=1, sticky="e", pady=5, padx=(10, 0))
        lf = tk.Frame(t1, bg=PANEL)
        lf.grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=(14, 0))
        self.led_sat = Led(lf, bg=PANEL, on="#ff4d4d", off="#3a424b")
        self.led_sat.pack(side="left")
        tk.Label(lf, text=tr("饱和", "Saturated"), bg=PANEL, fg=FG).pack(side="left", padx=(2, 14))
        self.led_lost = Led(lf, bg=PANEL, on="#ffb02e", off="#3a424b")
        self.led_lost.pack(side="left")
        tk.Label(lf, text=tr("光斑丢失", "Beam Lost"), bg=PANEL, fg=FG).pack(side="left", padx=(2, 14))
        self.led_cam = Led(lf, bg=PANEL, on="#44e08a", off="#3a424b")
        self.led_cam.pack(side="left")
        self.led_cam.set(True)
        tk.Label(lf, text=tr("相机", "Camera"), bg=PANEL, fg=FG).pack(side="left", padx=2)

        def lab(r, text):
            tk.Label(t2, text=text, bg=PANEL, fg=DIM, font=(tr("Microsoft YaHei UI", "Segoe UI"), 10)).grid(row=r, column=0, sticky="w", pady=(10, 0))

        lab(0, tr("曝光时间 (ms)", "Exposure (ms)"))
        self.v_exp_txt = tk.StringVar()
        tk.Label(t2, textvariable=self.v_exp_txt, bg=PANEL, fg=ACC, font=("Consolas", 12, "bold")).grid(row=0, column=1, sticky="e", pady=(10, 0))
        ttk.Scale(t2, from_=0.1, to=50.0, variable=self.exp, length=280,
                  command=lambda v: self.v_exp_txt.set(f"{float(v):.2f}")).grid(row=1, column=0, columnspan=2, sticky="we")
        lab(2, tr("增益 (dB)", "Gain (dB)"))
        self.v_gain_txt = tk.StringVar()
        tk.Label(t2, textvariable=self.v_gain_txt, bg=PANEL, fg=ACC, font=("Consolas", 12, "bold")).grid(row=2, column=1, sticky="e", pady=(10, 0))
        ttk.Scale(t2, from_=0, to=24, variable=self.gain, length=280,
                  command=lambda v: self.v_gain_txt.set(f"{float(v):.1f}")).grid(row=3, column=0, columnspan=2, sticky="we")
        self.v_exp_txt.set(f"{self.exp.get():.2f}")
        self.v_gain_txt.set(f"{self.gain.get():.1f}")
        ttk.Checkbutton(t2, text=tr("自动曝光（目标峰值 70%）", "Auto Exposure (Target Peak 70%) "), variable=self.auto_exp).grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Checkbutton(t2, text=tr("扣除背景", "Subtract Background"), variable=self.bg_sub, command=self.bg_toggled).grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        lab(6, tr("帧率 (fps)", "Frame Rate (fps)"))
        ttk.Combobox(t2, textvariable=self.fps, values=("2", "5", "10", "15"), state="readonly", width=8).grid(row=6, column=1, sticky="e", pady=(10, 0))
        lab(7, tr("曝光时间输入 (ms)", "Exposure Input (ms)"))
        ef = tk.Frame(t2, bg=PANEL)
        ef.grid(row=8, column=0, columnspan=2, sticky="we", pady=(4, 0))
        self.v_exp_in = tk.StringVar(value="10")
        e = tk.Entry(ef, textvariable=self.v_exp_in, width=10, bg="#111417", fg=FG, insertbackground=FG,
                     relief="flat", font=("Consolas", 12))
        e.pack(side="left", ipady=3)
        e.bind("<Return>", lambda ev: self.set_exp())
        self._btn(ef, tr("设置", "Settings"), self.set_exp).pack(side="left", padx=8)

        self.logbox = tk.Listbox(t3, bg="#111417", fg="#b8c4cf", font=("Consolas", 9), relief="flat",
                                 highlightthickness=0, height=30, width=42)
        self.logbox.pack(fill="both", expand=True)

        sb = tk.Frame(self.root, bg="#0f1114")
        sb.pack(side="bottom", fill="x")
        self.v_sb = tk.StringVar(value=tr("就绪", "Ready"))
        tk.Label(sb, textvariable=self.v_sb, bg="#0f1114", fg=DIM, anchor="w").pack(side="left", padx=8)
        self.v_fr = tk.StringVar(value=tr("帧: 0", "Frame: 0"))
        tk.Label(sb, textvariable=self.v_fr, bg="#0f1114", fg=DIM).pack(side="right", padx=8)

    def draw_cbar(self):
        c = self.cbar
        c.delete("all")
        H = IH * ZOOM
        for i in range(H):
            c.create_line(4, H + 8 - i, 22, H + 8 - i, fill=self.lutc[int(i / (H - 1) * 255)])
        c.create_rectangle(4, 8, 22, H + 8, outline="#4a545f")
        for v in range(0, FULL + 1, 500):
            y = H + 8 - v / FULL * (H - 1)
            c.create_line(22, y, 27, y, fill=FG)
            c.create_text(30, y, text=str(v), anchor="w", fill=FG, font=("Consolas", 8))

    def log(self, msg):
        self.logbox.insert("end", time.strftime("%H:%M:%S ") + msg)
        self.logbox.see("end")

    def pal_changed(self):
        self.lutc = lut(self.palette.get())
        self.draw_cbar()
        self.log(tr("调色板: ", "Palette: ") + self.palette.get())

    def set_exp(self):
        try:
            v = float(self.v_exp_in.get())
        except ValueError:
            messagebox.showerror(tr("参数错误", "Invalid Parameter"), tr("曝光时间必须是数字。", "Enter a numeric exposure time. "))
            return
        if not 0.1 <= v <= 50:
            messagebox.showerror(tr("参数错误", "Invalid Parameter"), tr("曝光时间超出范围（0.1 ~ 50 ms）。", "Exposure time is out of range (0.1 ~ 50 ms). "))
            return
        self.exp.set(v)
        self.v_exp_txt.set(f"{v:.2f}")
        self.log((f"Exposure set to {v:g} ms" if is_english() else f"曝光时间设为 {v:g} ms"))

    def start(self):
        if not self.connected:
            messagebox.showerror(tr("相机错误", "Camera Error"), tr("相机未连接，无法开始采集。\n请使用“模拟故障 > 重新连接相机”。", "Cannot start acquisition. Camera disconnected. \nUse “Simulate Fault > Reconnect Camera”. "))
            return
        self.running = True
        self.led_run.set(True)
        self.v_state.set(tr("采集中", "Acquiring"))
        self.log(tr("开始采集", "Start Acquisition"))

    def stop(self):
        self.running = False
        self.led_run.set(False)
        self.v_state.set(tr("已停止", "Stopped"))
        self.log(tr("停止采集", "Stop acquisition"))

    def single(self):
        if not self.connected:
            messagebox.showerror(tr("相机错误", "Camera Error"), tr("相机未连接。", "Camera disconnected. "))
            return
        self.frame()
        self.log(tr("单帧采集", "Single Frame"))

    def take_bg(self):
        self.bg_level = 60 + 30 * random.random()
        self.log(tr("背景已采集", "Background captured"))
        messagebox.showinfo(tr("背景", "Background"), tr("背景帧已采集，可勾选“扣除背景”。", "Background captured. Select “Subtract Background”. "))

    def bg_toggled(self):
        if self.bg_sub.get() and not hasattr(self, "bg_level"):
            messagebox.showwarning(tr("提示", "Info"), tr("尚未采集背景帧，请先点击“采集背景”。", "No background frame. Click “Capture Background”. "))
            self.bg_sub.set(False)

    def sim_laser(self):
        self.laser_on = not self.laser_on
        self.lost_warned = False
        self.log(tr("激光器", "Laser") + (tr("打开", "Open") if self.laser_on else tr("关闭", "Close")))

    def sim_cam(self):
        self.stop()
        self.connected = False
        self.led_cam.set(True, color="#ff4d4d")
        self.v_sb.set(tr("错误：相机连接中断", "Error: Camera Disconnected"))
        self.log(tr("错误 -1004：相机连接中断", "Error -1004: Camera Disconnected"))
        messagebox.showerror(tr("相机错误", "Camera Error"), tr("错误码 -1004：相机连接中断。\nUSB3 链路丢失，采集已停止。", "Error -1004: Camera Disconnected. \nUSB3 link lost. Acquisition stopped. "))

    def reconnect(self):
        self.connected = True
        self.led_cam.set(True)
        self.v_sb.set(tr("相机已重新连接", "Camera reconnected"))
        self.log(tr("相机已重新连接", "Camera reconnected"))

    def save(self):
        fn = filedialog.asksaveasfilename(title=tr("保存图像", "Save Image"), defaultextension=".png",
                                          filetypes=[(tr("PNG 图像", "PNG Image"), "*.png")], initialfile="beam.png")
        if fn:
            try:
                self.img.write(fn, format="png")
                self.log(tr("已保存 ", "Saved ") + fn)
            except tk.TclError as ex:
                messagebox.showerror(tr("保存失败", "Save failed"), str(ex))

    def export(self):
        fn = filedialog.asksaveasfilename(title=tr("导出测量结果", "Export Results"), defaultextension=".txt",
                                          filetypes=[(tr("文本文件", "Text files"), "*.txt")], initialfile="beam_results.txt")
        if fn:
            with open(fn, "w", encoding="utf-8") as f:
                for k, v in self.rd.items():
                    f.write(f"{k}\t{v.get()}\n")
            messagebox.showinfo(tr("导出", "Export"), tr("测量结果已导出。", "Results exported. "))

    # ---------- 模拟 ----------
    def frame(self):
        t = time.time()
        if self.drift.get():
            self.cx = IW * 0.5 + 18 * math.sin(t / 9.0) + random.gauss(0, 0.3)
            self.cy = IH * 0.5 + 12 * math.sin(t / 13.0 + 1) + random.gauss(0, 0.3)
            self.wx = 30 + 4 * math.sin(t / 17.0)
            self.wy = 22 + 3 * math.sin(t / 11.0)
        gain_lin = 10 ** (self.gain.get() / 20)
        amp = self.exp.get() * gain_lin * 115 * (1 if self.laser_on else 0)
        if self.auto_exp.get() and self.laser_on:
            want = 0.7 * FULL / (gain_lin * 115)
            e = max(0.1, min(50, self.exp.get() + 0.5 * (want - self.exp.get())))
            self.exp.set(e)
            self.v_exp_txt.set(f"{e:.2f}")
        gx = [math.exp(-2 * ((x - self.cx) / self.wx) ** 2) for x in range(IW)]
        gy = [math.exp(-2 * ((y - self.cy) / self.wy) ** 2) for y in range(IH)]
        bg = 0 if self.bg_sub.get() else getattr(self, "bg_level", 70)
        rows, sx, sy = [], [0.0] * IW, [0.0] * IH
        peak = 0
        lut_ = self.lutc
        rnd = random.random
        ry, rx = int(self.cy) % IH, int(self.cx) % IW
        rowv, colv = [], []
        for y in range(IH):
            ay = amp * gy[y]
            row = []
            acc = 0.0
            for x in range(IW):
                v = bg + ay * gx[x] + (rnd() - 0.5) * 24
                v = 0 if v < 0 else (FULL if v > FULL else v)
                sx[x] += v
                acc += v
                if x == rx:
                    colv.append(v)
                if y == ry:
                    rowv.append(v)
                if v > peak:
                    peak = v
                row.append(lut_[int(v * 255 / FULL)])
            sy[y] = acc
            rows.append("{" + " ".join(row) + "}")
        self.img.put(" ".join(rows))
        self.big = self.img.zoom(ZOOM, ZOOM)
        self.cv.itemconfig(self.cv_img, image=self.big)
        self.cv.delete("ov")
        lost = peak < bg + 200
        self.led_lost.set(lost)
        self.led_sat.set(peak >= FULL)
        self.rd["peak"].set(f"{peak:.0f}")
        self.rd["sat"].set(f"{100 * peak / FULL:.1f}")
        self.px.set_series("x", [i * PIX_UM for i in range(IW)], rowv, color="#ffd34d")
        self.py.set_series("y", [i * PIX_UM for i in range(IH)], colv, color="#7ff3ff")
        self.px.redraw()
        self.py.redraw()
        if lost:
            for k in ("cx", "cy", "dx", "dy", "ell"):
                self.rd[k].set("---")
            if not self.lost_warned and self.running:
                self.lost_warned = True
                self.log(tr("警告：未检测到光斑", "Warning: No beam detected"))
                self.root.after(10, lambda: messagebox.showwarning(tr("光斑丢失", "Beam Lost"), tr("未检测到光斑！\n请检查激光器是否打开、光路是否遮挡。", "No beam detected!\nCheck that the laser is on, and the beam path is clear. ")))
            return
        self.lost_warned = False
        # 二阶矩（去背景）
        sxp = [max(0.0, s - bg * IH) for s in sx]
        syp = [max(0.0, s - bg * IW) for s in sy]
        tx, ty = sum(sxp) or 1, sum(syp) or 1
        mx = sum(i * v for i, v in enumerate(sxp)) / tx
        my = sum(i * v for i, v in enumerate(syp)) / ty
        vx = sum((i - mx) ** 2 * v for i, v in enumerate(sxp)) / tx
        vy = sum((i - my) ** 2 * v for i, v in enumerate(syp)) / ty
        dx, dy = 4 * math.sqrt(vx) * PIX_UM, 4 * math.sqrt(vy) * PIX_UM
        self.rd["cx"].set(f"{mx * PIX_UM:.1f}")
        self.rd["cy"].set(f"{my * PIX_UM:.1f}")
        self.rd["dx"].set(f"{dx:.1f}")
        self.rd["dy"].set(f"{dy:.1f}")
        self.rd["ell"].set(f"{min(dx, dy) / max(dx, dy):.3f}")
        X, Y = mx * ZOOM, my * ZOOM
        if self.cross.get():
            self.cv.create_line(X, 0, X, IH * ZOOM, fill="white", dash=(4, 3), tags="ov")
            self.cv.create_line(0, Y, IW * ZOOM, Y, fill="white", dash=(4, 3), tags="ov")
        if self.ellipse.get():
            rx, ry = dx / PIX_UM / 2 * ZOOM, dy / PIX_UM / 2 * ZOOM
            self.cv.create_oval(X - rx, Y - ry, X + rx, Y + ry, outline="white", width=1.5, tags="ov")

    def tick(self):
        if self.running:
            now = time.time()
            period = 1.0 / float(self.fps.get())
            if now - self.last >= period:
                dt = now - self.last
                self.last = now
                self.frame()
                self.frames += 1
                self.v_fr.set((f"Frame: {self.frames}" if is_english() else f"帧: {self.frames}"))
                self.rd["fps"].set(f"{min(float(self.fps.get()), 1 / dt):.1f}")
        self.root.after(20, self.tick)


if __name__ == "__main__":
    init_dpi()
    root = tk.Tk()
    App(root)
    root.mainloop()
