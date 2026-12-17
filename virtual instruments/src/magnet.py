"""模拟磁场电源控制器 MagCtrl —— 现代扁平卡片风格（中文界面）。

覆盖：菜单（含单位子菜单）、数值输入、滑块与输入框联动、快捷预设按钮组、下拉框、复选框、
单选（极性）、大号文字读数、进度条、磁场-时间曲线 + 电流曲线（磁场与目标值双曲线带图例）、指示灯、
线圈参数对话框、失超/过温报错弹窗、确认弹窗。
设定后磁场按扫场速率线性变化，到达附近有阻尼振荡，最后稳定在目标值。
"""
import math
import random
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from common import init_dpi, Plot, Led

BG = "#f4f3f8"
CARD = "#ffffff"
ACC = "#6750a4"
ACC2 = "#e8def8"
TXT = "#1c1b1f"
SUB = "#625b71"
BMAX = 1000.0          # mT
K_MT_PER_A = 50.0      # 线圈常数
L_H, R_OHM = 0.8, 0.05
UNITS = {"mT": 1.0, "Gs": 10.0, "Oe": 10.0, "T": 0.001}
F = "Microsoft YaHei UI"


class App:
    def __init__(self, root):
        self.root = root
        root.title("MagCtrl 磁场控制器  —  电磁铁 EM-100 / 电源 PS-20A")
        root.geometry("1200x760")
        root.configure(bg=BG)
        self.B = 0.0
        self.Bv = 0.0
        self.target = 0.0
        self.start_B = 0.0
        self.state = "idle"     # idle / ramping / settling / paused / quench
        self.stable_since = None
        self.quench = False
        self.overtemp = False
        self.coil_T = 4.2
        self.t0 = time.time()
        self.last = self.t0
        self.ht, self.hB, self.hI, self.hS = [], [], [], []
        self.unit = tk.StringVar(value="mT")
        self.v_target = tk.StringVar(value="0")
        self.v_rate = tk.StringVar(value="20")
        self.v_slider = tk.DoubleVar(value=0.0)
        self.pol = tk.StringVar(value="+")
        self.mode = tk.StringVar(value="驱动模式")
        self.auto_hold = tk.BooleanVar(value=True)
        self.show_I = tk.BooleanVar(value=True)
        self.max_I = 20.0
        self._style()
        self._menu()
        self._build()
        root.after(100, self.tick)

    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=CARD, foreground=TXT, font=(F, 10))
        s.configure("TCheckbutton", background=CARD)
        s.configure("TRadiobutton", background=CARD)
        s.configure("Accent.Horizontal.TProgressbar", troughcolor=ACC2, background=ACC, bordercolor=ACC2,
                    lightcolor=ACC, darkcolor=ACC)
        s.configure("Horizontal.TScale", background=CARD, troughcolor=ACC2)
        s.configure("TCombobox", fieldbackground="#fbfaff")

    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="导出曲线数据...", command=self.export)
        f.add_separator()
        f.add_command(label="退出", command=self.quit)
        m.add_cascade(label="文件", menu=f)
        c = tk.Menu(m, tearoff=0)
        c.add_command(label="开始扫场", command=self.go)
        c.add_command(label="暂停", command=self.pause)
        c.add_command(label="归零", command=self.zero)
        c.add_separator()
        c.add_command(label="复位故障", command=self.reset)
        m.add_cascade(label="控制", menu=c)
        s = tk.Menu(m, tearoff=0)
        um = tk.Menu(s, tearoff=0)
        for u in UNITS:
            um.add_radiobutton(label=u, value=u, variable=self.unit, command=self.unit_changed)
        s.add_cascade(label="磁场单位", menu=um)
        s.add_command(label="线圈参数...", command=self.coil_dialog)
        s.add_checkbutton(label="曲线显示目标值", variable=self.show_I)
        m.add_cascade(label="设置", menu=s)
        sm = tk.Menu(m, tearoff=0)
        sm.add_command(label="磁体失超", command=self.sim_quench)
        sm.add_command(label="电源过温", command=self.sim_overtemp)
        m.add_cascade(label="模拟故障", menu=sm)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="关于", command=lambda: messagebox.showinfo("关于", "MagCtrl 2.0\n模拟磁场电源控制软件"))
        m.add_cascade(label="帮助", menu=h)
        self.root.config(menu=m)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    def card(self, parent, title):
        outer = tk.Frame(parent, bg="#e2dfea", padx=1, pady=1)
        inner = tk.Frame(outer, bg=CARD, padx=16, pady=12)
        inner.pack(fill="both", expand=True)
        tk.Label(inner, text=title, bg=CARD, fg=ACC, font=(F, 11, "bold")).pack(anchor="w", pady=(0, 8))
        body = tk.Frame(inner, bg=CARD)
        body.pack(fill="both", expand=True)
        return outer, body

    def pill(self, parent, text, cmd, primary=True, w=None):
        b = tk.Button(parent, text=text, command=cmd, relief="flat", bd=0, cursor="hand2", padx=16, pady=5,
                      font=(F, 10, "bold"), bg=ACC if primary else ACC2, fg="white" if primary else ACC,
                      activebackground="#4f378b" if primary else "#d0bcff",
                      activeforeground="white" if primary else ACC)
        if w:
            b.config(width=w)
        return b

    def _build(self):
        hdr = tk.Frame(self.root, bg=BG)
        hdr.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(hdr, text="MagCtrl", bg=BG, fg=ACC, font=("Segoe UI Semibold", 20)).pack(side="left")
        tk.Label(hdr, text="  磁场控制器", bg=BG, fg=SUB, font=(F, 12)).pack(side="left", pady=(6, 0))
        self.v_banner = tk.StringVar(value="● 待机")
        self.banner = tk.Label(hdr, textvariable=self.v_banner, bg=ACC2, fg=ACC, font=(F, 11, "bold"), padx=14, pady=4)
        self.banner.pack(side="right")

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=16, pady=8)
        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="y")

        o, c = self.card(left, "设定")
        o.pack(fill="x")
        tk.Label(c, text="目标磁场", bg=CARD, fg=SUB, font=(F, 10)).grid(row=0, column=0, sticky="w")
        ef = tk.Frame(c, bg="#fbfaff", highlightthickness=2, highlightbackground=ACC2, highlightcolor=ACC)
        ef.grid(row=1, column=0, columnspan=3, sticky="we", pady=(2, 6))
        e = tk.Entry(ef, textvariable=self.v_target, font=("Segoe UI", 18), width=10, relief="flat", bg="#fbfaff",
                     justify="right")
        e.pack(side="left", padx=6, pady=2)
        e.bind("<Return>", lambda ev: self.go())
        self.lab_unit = tk.Label(ef, text="mT", bg="#fbfaff", fg=SUB, font=("Segoe UI", 14))
        self.lab_unit.pack(side="left", padx=(0, 8))
        tk.Label(c, text="滑块设定 (mT)", bg=CARD, fg=SUB, font=(F, 9)).grid(row=2, column=0, sticky="w")
        ttk.Scale(c, from_=-BMAX, to=BMAX, variable=self.v_slider, length=290, command=self.slider_moved).grid(
            row=3, column=0, columnspan=3, sticky="we")
        sl = tk.Frame(c, bg=CARD)
        sl.grid(row=4, column=0, columnspan=3, sticky="we")
        for t, side in (("-1000", "left"), ("0", None), ("+1000", "right")):
            lab = tk.Label(sl, text=t, bg=CARD, fg=SUB, font=("Segoe UI", 8))
            lab.pack(side=side or "left", expand=side is None)

        tk.Label(c, text="快捷设定", bg=CARD, fg=SUB, font=(F, 9)).grid(row=5, column=0, sticky="w", pady=(8, 2))
        pf = tk.Frame(c, bg=CARD)
        pf.grid(row=6, column=0, columnspan=3, sticky="w")
        for i, v in enumerate((-500, -100, 0, 100, 500, 1000)):
            self.pill(pf, f"{v:+d}" if v else "0", lambda v=v: self.preset(v), primary=False).grid(
                row=0, column=i, padx=2)

        tk.Label(c, text="扫场速率 (mT/s)", bg=CARD, fg=SUB, font=(F, 10)).grid(row=7, column=0, sticky="w", pady=(10, 0))
        tk.Entry(c, textvariable=self.v_rate, width=8, font=("Segoe UI", 12), relief="solid", bd=1,
                 justify="right").grid(row=7, column=1, sticky="w", pady=(10, 0))
        tk.Label(c, text="极性", bg=CARD, fg=SUB, font=(F, 10)).grid(row=8, column=0, sticky="w", pady=(8, 0))
        pf2 = tk.Frame(c, bg=CARD)
        pf2.grid(row=8, column=1, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Radiobutton(pf2, text="正向 (+)", value="+", variable=self.pol).pack(side="left")
        ttk.Radiobutton(pf2, text="反向 (−)", value="-", variable=self.pol).pack(side="left", padx=8)
        tk.Label(c, text="运行模式", bg=CARD, fg=SUB, font=(F, 10)).grid(row=9, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(c, textvariable=self.mode, values=("驱动模式", "持续电流模式", "电流直设模式"), state="readonly",
                     width=14).grid(row=9, column=1, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Checkbutton(c, text="到达后自动保持", variable=self.auto_hold).grid(row=10, column=0, columnspan=3,
                                                                          sticky="w", pady=(8, 0))
        bf = tk.Frame(c, bg=CARD)
        bf.grid(row=11, column=0, columnspan=3, pady=(14, 0), sticky="w")
        self.pill(bf, "▶ 开始", self.go).pack(side="left", padx=(0, 6))
        self.pill(bf, "❚❚ 暂停", self.pause, primary=False).pack(side="left", padx=6)
        self.pill(bf, "⟲ 归零", self.zero, primary=False).pack(side="left", padx=6)
        self.pill(bf, "复位", self.reset, primary=False).pack(side="left", padx=6)

        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        o, c = self.card(right, "实时读数")
        o.pack(fill="x")
        self.v_B = tk.StringVar()
        self.v_I = tk.StringVar()
        self.v_V = tk.StringVar()
        self.v_T = tk.StringVar()
        self.v_tg = tk.StringVar()
        g = tk.Frame(c, bg=CARD)
        g.pack(fill="x")
        bb = tk.Frame(g, bg=CARD)
        bb.pack(side="left", padx=(0, 30))
        tk.Label(bb, text="磁场 B", bg=CARD, fg=SUB, font=(F, 10)).pack(anchor="w")
        tk.Label(bb, textvariable=self.v_B, bg=CARD, fg=TXT, font=("Segoe UI Light", 40), width=11, anchor="w").pack(anchor="w")
        tk.Label(bb, textvariable=self.v_tg, bg=CARD, fg=SUB, font=(F, 10)).pack(anchor="w")
        for title, var in (("电流", self.v_I), ("电压", self.v_V), ("线圈温度", self.v_T)):
            f = tk.Frame(g, bg=CARD)
            f.pack(side="left", padx=14, anchor="n", pady=(6, 0))
            tk.Label(f, text=title, bg=CARD, fg=SUB, font=(F, 10)).pack(anchor="w")
            tk.Label(f, textvariable=var, bg=CARD, fg=TXT, font=("Segoe UI", 18), width=9, anchor="w").pack(anchor="w")
        lf = tk.Frame(c, bg=CARD)
        lf.pack(fill="x", pady=(10, 0))
        self.leds = {}
        for k, t, col in (("ramp", "扫场中", "#f9a825"), ("stable", "已稳定", "#2e7d32"), ("hold", "保持", ACC),
                          ("quench", "失超", "#c62828"), ("temp", "过温", "#ef6c00")):
            self.leds[k] = Led(lf, bg=CARD, size=14, on=col, off="#d9d4e4", outline="#b8b2c6")
            self.leds[k].pack(side="left")
            tk.Label(lf, text=t, bg=CARD, fg=TXT, font=(F, 10)).pack(side="left", padx=(2, 16))
        pf = tk.Frame(c, bg=CARD)
        pf.pack(fill="x", pady=(10, 0))
        tk.Label(pf, text="进度", bg=CARD, fg=SUB, font=(F, 9)).pack(side="left")
        self.prog = ttk.Progressbar(pf, style="Accent.Horizontal.TProgressbar", maximum=100, length=400)
        self.prog.pack(side="left", fill="x", expand=True, padx=8)
        self.v_pct = tk.StringVar(value="0 %")
        tk.Label(pf, textvariable=self.v_pct, bg=CARD, fg=SUB, font=("Segoe UI", 9), width=6).pack(side="left")

        o, c = self.card(right, "磁场曲线")
        o.pack(fill="both", expand=True, pady=(12, 0))
        self.plot = Plot(c, width=700, height=300, bg=CARD, fg=SUB, grid="#eeeaf4", font=("Segoe UI", 9),
                         xlabel="时间 (s)", ylabel="B (mT)", margins=(66, 10, 14, 40), frame_color="#cfc8dc")
        self.plot.legend = True
        self.plot.pack(fill="both", expand=True)
        self.v_sb = tk.StringVar(value="就绪")
        tk.Label(self.root, textvariable=self.v_sb, bg="#e8e5ef", fg=SUB, anchor="w", font=(F, 9), padx=10).pack(
            side="bottom", fill="x")

    # ---------- helpers ----------
    def cv(self, mt):
        return mt * UNITS[self.unit.get()]

    def fmtB(self, mt):
        u = self.unit.get()
        return f"{self.cv(mt):.4f} {u}" if u == "T" else f"{self.cv(mt):.2f} {u}"

    def unit_changed(self):
        self.lab_unit.config(text=self.unit.get())
        self.v_target.set(f"{self.cv(self.target):g}")
        self.plot.ylabel = f"B ({self.unit.get()})"

    def slider_moved(self, v):
        mt = round(float(v) / 5) * 5
        self.v_target.set(f"{self.cv(mt):g}")

    def preset(self, v):
        self.v_target.set(f"{self.cv(v):g}")
        self.v_slider.set(v)

    def blocked(self):
        if self.quench:
            messagebox.showerror("失超保护", "磁体处于失超保护状态，禁止励磁。\n请检查后执行“控制 > 复位故障”。")
            return True
        if self.overtemp:
            messagebox.showerror("电源过温", "电源过温保护中，请等待冷却并复位。")
            return True
        return False

    # ---------- actions ----------
    def go(self):
        if self.blocked():
            return
        try:
            v = float(self.v_target.get()) / UNITS[self.unit.get()]
        except ValueError:
            messagebox.showerror("输入错误", f"目标磁场“{self.v_target.get()}”不是有效数字。")
            return
        if self.pol.get() == "-":
            v = -abs(v)
        if abs(v) > BMAX + 1e-9:
            messagebox.showerror("超出范围", f"目标磁场超出允许范围 ±{self.cv(BMAX):g} {self.unit.get()}。")
            return
        try:
            r = float(self.v_rate.get())
        except ValueError:
            r = -1
        if not 0.1 <= r <= 50:
            messagebox.showerror("输入错误", "扫场速率必须在 0.1 ~ 50 mT/s 之间。")
            return
        if abs(v) > 800 and abs(self.target) <= 800:
            if not messagebox.askyesno("高场确认", f"目标磁场 {self.fmtB(v)} 超过 800 mT，线圈将大电流运行。\n确定继续吗？"):
                return
        if self.mode.get() == "电流直设模式":
            messagebox.showinfo("提示", "当前为电流直设模式，仍按磁场目标换算电流执行。")
        self.start_B = self.B
        self.target = v
        self.v_slider.set(v)
        self.state = "ramping"
        self.stable_since = None
        self.v_sb.set(f"扫场到 {self.fmtB(v)}，速率 {r:g} mT/s")

    def pause(self):
        if self.state in ("ramping", "settling"):
            self.state = "paused"
            self.v_sb.set("已暂停，磁场保持在当前值")

    def zero(self):
        if self.blocked():
            return
        if abs(self.B) > 1 and not messagebox.askyesno("归零", "确定将磁场降到 0 吗？"):
            return
        self.v_target.set("0")
        self.pol.set("+")
        self.start_B = self.B
        self.target = 0.0
        self.state = "ramping"
        self.stable_since = None
        self.v_sb.set("归零中")

    def reset(self):
        if self.quench and self.coil_T > 6:
            messagebox.showwarning("无法复位", f"线圈温度 {self.coil_T:.1f} K 仍偏高，请等待降到 6 K 以下。")
            return
        self.quench = False
        self.overtemp = False
        self.state = "idle"
        self.v_sb.set("故障已复位")

    def sim_quench(self):
        self.quench = True
        self.state = "quench"
        self.target = 0.0
        self.coil_T = 25.0
        self.v_sb.set("失超！磁体紧急泄能")
        messagebox.showerror("失超报警", "检测到磁体失超（Quench）！\n电源已切断，磁场正在快速衰减。\n"
                                     "待线圈温度恢复后执行“复位故障”。")

    def sim_overtemp(self):
        self.overtemp = True
        self.state = "paused"
        self.v_sb.set("电源过温，输出已冻结")
        messagebox.showwarning("电源过温", "电源散热器温度过高（92 °C），输出已冻结。\n请检查冷却水后复位。")

    def coil_dialog(self):
        d = tk.Toplevel(self.root)
        d.title("线圈参数")
        d.configure(bg=CARD)
        d.transient(self.root)
        d.resizable(False, False)
        vk = tk.StringVar(value=f"{K_MT_PER_A:g}")
        vi = tk.StringVar(value=f"{self.max_I:g}")
        for i, (t, var, ro) in enumerate((("线圈常数 (mT/A)", vk, True), ("最大电流 (A)", vi, False))):
            tk.Label(d, text=t, bg=CARD, font=(F, 10)).grid(row=i, column=0, sticky="w", padx=14, pady=6)
            e = tk.Entry(d, textvariable=var, width=10, font=("Segoe UI", 11))
            e.grid(row=i, column=1, padx=14, pady=6)
            if ro:
                e.config(state="readonly")

        def ok():
            try:
                v = float(vi.get())
                assert 1 <= v <= 20
            except (ValueError, AssertionError):
                messagebox.showerror("输入错误", "最大电流必须在 1 ~ 20 A 之间。", parent=d)
                return
            self.max_I = v
            d.destroy()

        bf = tk.Frame(d, bg=CARD)
        bf.grid(row=2, column=0, columnspan=2, pady=10)
        self.pill(bf, "确定", ok).pack(side="left", padx=4)
        self.pill(bf, "取消", d.destroy, primary=False).pack(side="left", padx=4)
        d.grab_set()

    def export(self):
        fn = filedialog.asksaveasfilename(title="导出曲线数据", defaultextension=".csv",
                                          filetypes=[("CSV", "*.csv")], initialfile="field_log.csv")
        if not fn:
            return
        with open(fn, "w", encoding="utf-8") as f:
            f.write("time_s,B_mT,I_A,target_mT\n")
            for row in zip(self.ht, self.hB, self.hI, self.hS):
                f.write("%.2f,%.4f,%.4f,%.3f\n" % row)
        messagebox.showinfo("导出", "数据已导出。")

    def quit(self):
        if abs(self.B) > 1 and not messagebox.askyesno("退出", f"磁场仍为 {self.fmtB(self.B)}，确定退出吗？"):
            return
        self.root.destroy()

    # ---------- simulation ----------
    def tick(self):
        now = time.time()
        dt = min(0.5, now - self.last)
        self.last = now
        try:
            rate = max(0.1, min(50.0, float(self.v_rate.get())))
        except ValueError:
            rate = 20.0
        lim = self.max_I * K_MT_PER_A
        tgt = max(-lim, min(lim, self.target))
        prevB = self.B
        if self.state == "quench":
            self.B *= math.exp(-dt / 0.8)
            self.coil_T += (4.2 - self.coil_T) * dt / 20
        elif self.state == "ramping":
            d = tgt - self.B
            if abs(d) <= rate * dt:
                self.state = "settling"
                self.Bv = math.copysign(rate, d) * 0.3 if d else 0.0
                self.ref = tgt
            else:
                self.B += math.copysign(rate * dt, d)
        elif self.state == "settling":
            wn, z = 2 * math.pi / 2.5, 0.25
            a = wn * wn * (tgt - self.B) - 2 * z * wn * self.Bv
            self.Bv += a * dt
            self.B += self.Bv * dt
        self.coil_T += (4.2 + abs(self.B) / 1000 * 0.3 - self.coil_T) * dt / 30 if self.state != "quench" else 0
        Bm = self.B + random.gauss(0, 0.01)
        I = self.B / K_MT_PER_A
        V = L_H * (self.B - prevB) / K_MT_PER_A / max(dt, 1e-3) + R_OHM * I
        settled = self.state == "settling" and abs(Bm - tgt) < 0.05
        if settled:
            self.stable_since = self.stable_since or now
        elif self.state != "idle":
            self.stable_since = None
        stable = self.stable_since is not None and now - self.stable_since >= 5
        if stable and self.state == "settling":
            self.state = "idle"
            self.B = tgt
            self.v_sb.set(f"已稳定在 {self.fmtB(tgt)}")

        self.v_B.set(self.fmtB(Bm))
        self.v_I.set(f"{I:+.3f} A")
        self.v_V.set(f"{V:+.3f} V")
        self.v_T.set(f"{self.coil_T:.2f} K")
        self.v_tg.set(f"目标 {self.fmtB(self.target)}")
        self.leds["ramp"].set(self.state in ("ramping", "settling"))
        self.leds["stable"].set(stable or (self.state == "idle" and not self.quench))
        self.leds["hold"].set(self.auto_hold.get() and self.state == "idle" and abs(self.B) > 0.5)
        self.leds["quench"].set(self.quench)
        self.leds["temp"].set(self.overtemp)
        span = abs(tgt - self.start_B)
        pct = 100.0 if span < 1e-6 else max(0.0, min(100.0, 100 * (1 - abs(tgt - self.B) / span)))
        self.prog["value"] = pct
        self.v_pct.set(f"{pct:.0f} %")
        txt, bg, fg = {"idle": ("● 已稳定" if abs(self.B) > 0.5 else "● 待机", ACC2, ACC),
                       "ramping": ("▲ 扫场中", "#fff3cd", "#8a6d00"), "settling": ("◆ 稳定中", "#fff3cd", "#8a6d00"),
                       "paused": ("❚❚ 已暂停", "#e3e3e3", "#444"),
                       "quench": ("✖ 失超", "#fdecea", "#c62828")}[self.state]
        self.v_banner.set(txt)
        self.banner.config(bg=bg, fg=fg)

        t = now - self.t0
        self.ht.append(t)
        self.hB.append(Bm)
        self.hI.append(I)
        self.hS.append(self.target)
        if len(self.ht) > 3000:
            for h in (self.ht, self.hB, self.hI, self.hS):
                del h[0]
        n = 1200
        xs = self.ht[-n:]
        self.plot.xr = (max(0.0, t - 300), max(t, 10.0))
        self.plot.series.clear()
        self.plot.set_series("B", xs, [self.cv(b) for b in self.hB[-n:]], color=ACC, width=2)
        if self.show_I.get():
            self.plot.set_series("目标", xs, [self.cv(b) for b in self.hS[-n:]], color="#f9a825", width=1.5, dash=(5, 3))
        self.plot.redraw()
        self.root.after(100, self.tick)


if __name__ == "__main__":
    init_dpi()
    root = tk.Tk()
    App(root)
    root.mainloop()
