"""模拟冷热台温控器 CryoStage TC-500 —— 复古仪器前面板风格（中英文界面）。

覆盖：菜单、七段数码管读数（非文字）、设定值输入 + SET 按钮、Spinbox（升降温速率）、
单选（Ramp/Fast）、下拉框（加热量程/单位）、RUN/HOLD/STOP 按钮、加热功率条、温度-时间趋势曲线、
指示灯（加热/变温中/稳定/报警/液氮低）、PID 参数对话框、报错/警告弹窗、CSV 记录。
温度按速率逐渐变化，到达后有小幅超调，最后稳定在设定值。
"""
import math
import random
import time
from common import tr, is_english
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from common import init_dpi, Plot, Led, SevenSeg

PANEL = "#3a3d40"
FACE = "#2a2c2e"
SILK = "#e8e2c8"
BEIGE = "#d9d2b6"
TMIN, TMAX = -190.0, 400.0
BATH = -196.0
RATE_MAX = {tr('关闭', "Off"): 0.0, tr('低', "Low"): 2.0, tr('中', "Medium"): 10.0, tr('高', "High"): 50.0}


class App:
    def __init__(self, root):
        self.root = root
        root.title(tr('CryoStage TC-500 温度控制器', "CryoStage TC-500 Temperature Controller"))
        root.geometry("1100x760")
        root.configure(bg=PANEL)
        self.T = 22.0 + random.uniform(-0.3, 0.3)
        self.v = 0.0
        self.sp = 22.0
        self.ramp_sp = self.T
        self.state = "STOP"      # RUN / HOLD / STOP
        self.stable_since = None
        self.sensor_ok = True
        self.ln2_low = False
        self.P, self.I, self.D = 50.0, 20.0, 5.0
        self.hist_t, self.hist_T, self.hist_S = [], [], []
        self.t0 = time.time()
        self.last = self.t0
        self.logf = None
        self.blink = False
        self.v_sp = tk.StringVar(value="22.00")
        self.v_rate = tk.StringVar(value="10.0")
        self.v_mode = tk.StringVar(value=tr('斜坡', "Ramp"))
        self.v_range = tk.StringVar(value=tr('中', "Medium"))
        self.v_unit = tk.StringVar(value="°C")
        self.v_span = tk.StringVar(value="10 min")
        self._menu()
        self._build()
        root.after(100, self.tick)

    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label=tr('开始记录到 CSV...', "Start Logging to CSV..."), command=self.start_log)
        f.add_command(label=tr('停止记录', "Stop Logging"), command=self.stop_log)
        f.add_separator()
        f.add_command(label=tr('退出', "Exit"), command=self.root.destroy)
        m.add_cascade(label=tr('文件', "File"), menu=f)
        c = tk.Menu(m, tearoff=0)
        c.add_command(label=tr('运行（到达设定值）', "Run (go to setpoint)"), accelerator="F9", command=self.run)
        c.add_command(label=tr('保持当前温度', "Hold at current temperature"), command=self.hold)
        c.add_command(label=tr('停止加热', "Stop heater"), command=self.stop)
        m.add_cascade(label=tr('控制', "Control"), menu=c)
        s = tk.Menu(m, tearoff=0)
        s.add_command(label=tr('PID 参数...', "PID Parameters..."), command=self.pid_dialog)
        um = tk.Menu(s, tearoff=0)
        for u in ("°C", "K"):
            um.add_radiobutton(label=u, value=u, variable=self.v_unit, command=self.unit_changed)
        s.add_cascade(label=tr('显示单位', "Display Unit"), menu=um)
        m.add_cascade(label=tr('设置', "Setup"), menu=s)
        sm = tk.Menu(m, tearoff=0)
        sm.add_command(label=tr('液氮液位低（切换）', "LN2 Level Low (toggle)"), command=self.sim_ln2)
        sm.add_command(label=tr('传感器开路', "Sensor Open Circuit"), command=self.sim_sensor)
        sm.add_command(label=tr('清除传感器故障', "Clear Sensor Fault"), command=self.clear_sensor)
        m.add_cascade(label=tr('模拟', "Simulate"), menu=sm)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label=tr('关于', "About"), command=lambda: messagebox.showinfo(
            tr('关于', "About"), tr('CryoStage TC-500\n模拟温控台控制器\n固件版本 4.02', "CryoStage TC-500\nSimulated heating/cooling stage controller\nFirmware 4.02")))
        m.add_cascade(label=tr('帮助', "Help"), menu=h)
        self.root.config(menu=m)
        self.root.bind("<F9>", lambda e: self.run())

    def silk(self, parent, text, size=9, bold=True, **kw):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=SILK,
                        font=("Arial", size, "bold" if bold else "normal"), **kw)

    def pbtn(self, parent, text, cmd, color=BEIGE, fg="#222", w=7):
        return tk.Button(parent, text=text, command=cmd, bg=color, fg=fg, activebackground="#bfb79a",
                         font=("Arial", 11, "bold"), relief="raised", bd=3, width=w)

    def _build(self):
        top = tk.Frame(self.root, bg=PANEL)
        top.pack(fill="x", padx=12, pady=(12, 6))
        brand = tk.Frame(top, bg=PANEL)
        brand.pack(side="left", anchor="n")
        tk.Label(brand, text="CRYOSTAGE", bg=PANEL, fg="#f2a541", font=("Arial Black", 20)).pack(anchor="w")
        tk.Label(brand, text=tr('TC-500  温度控制器', "TC-500  TEMPERATURE CONTROLLER"), bg=PANEL, fg=SILK, font=("Arial", 9, "bold")).pack(anchor="w")

        disp = tk.Frame(top, bg=FACE, bd=4, relief="sunken", padx=10, pady=6)
        disp.pack(side="left", padx=24)
        self.silk(disp, tr('PV  实际值', "PV  (PROCESS VALUE)")).grid(row=0, column=0, sticky="w")
        self.seg_pv = SevenSeg(disp, digits=7, h=64, on="#3cff5a", off="#0e2213", bg="#071208")
        self.seg_pv.grid(row=1, column=0)
        self.lab_u1 = self.silk(disp, "°C", 16)
        self.lab_u1.grid(row=1, column=1, sticky="s", padx=4)
        self.silk(disp, tr('SP  设定值', "SP  (SETPOINT)")).grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.seg_sp = SevenSeg(disp, digits=7, h=34, on="#ffb02e", off="#241907", bg="#120c03")
        self.seg_sp.grid(row=3, column=0, sticky="w")
        self.lab_u2 = self.silk(disp, "°C", 12)
        self.lab_u2.grid(row=3, column=1, sticky="s", padx=4)

        lamps = tk.Frame(top, bg=PANEL)
        lamps.pack(side="left", anchor="n", padx=6)
        self.leds = {}
        for i, (k, t, col) in enumerate((("heat", tr('加热', "HEATER"), "#ff5a2a"), ("ramp", tr('变温', "RAMPING"), "#ffd400"),
                                          ("stable", tr('稳定', "STABLE"), "#3cff5a"), ("alarm", tr('报警', "ALARM"), "#ff2020"),
                                          ("ln2", tr('液氮不足', "LN2 LOW"), "#3fa9ff"), ("log", tr('记录中', "LOGGING"), "#ffffff"))):
            self.leds[k] = Led(lamps, size=16, bg=PANEL, on=col, off="#55585b", outline="#111")
            self.leds[k].grid(row=i, column=0, pady=3)
            self.silk(lamps, t).grid(row=i, column=1, sticky="w", padx=4)

        hp = tk.Frame(top, bg=PANEL)
        hp.pack(side="left", anchor="n", padx=16)
        self.silk(hp, tr('加热输出', "HEATER OUTPUT")).pack(anchor="w")
        self.hbar = tk.Canvas(hp, width=46, height=170, bg=FACE, highlightthickness=2, highlightbackground="#111")
        self.hbar.pack(pady=4)
        self.v_hp = tk.StringVar(value="0.0 %")
        tk.Label(hp, textvariable=self.v_hp, bg=PANEL, fg=SILK, font=("Consolas", 12, "bold")).pack()

        ctl = tk.Frame(self.root, bg=PANEL)
        ctl.pack(fill="x", padx=12, pady=6)
        box = tk.LabelFrame(ctl, text=tr(' 设定值 ', " SETPOINT "), bg=PANEL, fg=SILK, font=("Arial", 9, "bold"), padx=10, pady=8)
        box.pack(side="left", fill="y")
        e = tk.Entry(box, textvariable=self.v_sp, width=9, font=("Consolas", 18, "bold"), justify="right",
                     bg="#101010", fg="#ffb02e", insertbackground="#ffb02e", relief="sunken", bd=3)
        e.grid(row=0, column=0, rowspan=2)
        e.bind("<Return>", lambda ev: self.set_sp())
        self.lab_u3 = self.silk(box, "°C", 12)
        self.lab_u3.grid(row=0, column=1, rowspan=2, padx=4)
        self.pbtn(box, tr('设置', "SET"), self.set_sp, color="#f2a541", w=5).grid(row=0, column=2, rowspan=2, padx=6)
        self.silk(box, (f"Range {TMIN:.0f} … {TMAX:.0f} °C" if is_english() else f'范围 {TMIN:.0f} … {TMAX:.0f} °C'), 8, bold=False).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        box = tk.LabelFrame(ctl, text=tr(' 变温 ', " RAMP "), bg=PANEL, fg=SILK, font=("Arial", 9, "bold"), padx=10, pady=8)
        box.pack(side="left", fill="y", padx=10)
        self.silk(box, tr('速率 (°C/min)', "Rate (°C/min)")).grid(row=0, column=0, sticky="w")
        tk.Spinbox(box, from_=0.1, to=50, increment=0.5, textvariable=self.v_rate, width=7, font=("Consolas", 12),
                   bg="#101010", fg=SILK, buttonbackground=BEIGE, insertbackground=SILK).grid(row=0, column=1, padx=6)
        self.silk(box, tr('模式', "Mode")).grid(row=1, column=0, sticky="w", pady=(6, 0))
        rf = tk.Frame(box, bg=PANEL)
        rf.grid(row=1, column=1, sticky="w", pady=(6, 0))
        for t in (tr('斜坡', "Ramp"), tr('快速', "Fast")):
            tk.Radiobutton(rf, text=t, value=t, variable=self.v_mode, bg=PANEL, fg=SILK, selectcolor=FACE,
                           activebackground=PANEL, activeforeground=SILK, font=("Arial", 10, "bold")).pack(side="left")
        self.silk(box, tr('加热档位', "Heater range")).grid(row=2, column=0, sticky="w", pady=(6, 0))
        cb = ttk.Combobox(box, textvariable=self.v_range, values=(tr('关闭', "Off"), tr('低', "Low"), tr('中', "Medium"), tr('高', "High")), state="readonly", width=8)
        cb.grid(row=2, column=1, sticky="w", padx=6, pady=(6, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self.log((f"Heater range: {self.v_range.get()}" if is_english() else f'加热档位：{self.v_range.get()}')))

        box = tk.LabelFrame(ctl, text=tr(' 控制 ', " CONTROL "), bg=PANEL, fg=SILK, font=("Arial", 9, "bold"), padx=10, pady=8)
        box.pack(side="left", fill="y")
        self.pbtn(box, tr("运行","RUN"), self.run, color="#5fbf5f").grid(row=0, column=0, padx=4, pady=2)
        self.pbtn(box, tr("保持","HOLD"), self.hold, color="#e0c040").grid(row=0, column=1, padx=4, pady=2)
        self.pbtn(box, tr("停止","STOP"), self.stop, color="#d85050", fg="white").grid(row=0, column=2, padx=4, pady=2)
        self.v_state = tk.StringVar(value=tr('状态：停止', "STATE: STOP"))
        tk.Label(box, textvariable=self.v_state, bg="#101010", fg="#3cff5a", font=("Consolas", 12, "bold"),
                 width=28, anchor="w", padx=6).grid(row=1, column=0, columnspan=3, pady=(8, 0))

        box = tk.LabelFrame(ctl, text=tr(' 消息 ', " MESSAGES "), bg=PANEL, fg=SILK, font=("Arial", 9, "bold"), padx=6, pady=6)
        box.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.msg = tk.Text(box, height=5, width=30, bg="#101010", fg="#c8c8c8", font=("Consolas", 9), relief="flat")
        self.msg.pack(fill="both", expand=True)

        trend_panel = tk.Frame(self.root, bg=PANEL)
        trend_panel.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        hdr = tk.Frame(trend_panel, bg=PANEL)
        hdr.pack(fill="x")
        self.silk(hdr, tr('温度曲线', "TEMPERATURE TREND")).pack(side="left")
        cb = ttk.Combobox(hdr, textvariable=self.v_span, values=("2 min", "10 min", "30 min"), state="readonly", width=7)
        cb.pack(side="right")
        self.silk(hdr, tr('时间跨度', "Time span:"), bold=False).pack(side="right", padx=4)
        self.plot = Plot(trend_panel, width=900, height=260, bg="#0c0f0c", fg="#a8d8a8", grid="#1e2a1e",
                         font=("Consolas", 9), xlabel=tr('时间 (s)', "Time (s)"), ylabel=tr('温度 (°C)', "Temperature (°C)"), margins=(66, 12, 16, 40),
                         frame_color="#4a6a4a")
        self.plot.legend = True
        self.plot.pack(fill="both", expand=True, pady=(4, 0))

    # ---------- helpers ----------
    def log(self, s):
        self.msg.insert("end", time.strftime("%H:%M:%S ") + s + "\n")
        self.msg.see("end")

    def u(self, t):
        return t + 273.15 if self.v_unit.get() == "K" else t

    def unit_changed(self):
        un = self.v_unit.get()
        for lab in (self.lab_u1, self.lab_u2, self.lab_u3):
            lab.config(text=un)
        self.v_sp.set(f"{self.u(self.sp):.2f}")
        self.plot.ylabel = (f"Temperature ({un})" if is_english() else f'温度 ({un})')

    # ---------- actions ----------
    def set_sp(self):
        try:
            v = float(self.v_sp.get())
        except ValueError:
            messagebox.showerror(tr('E-02 输入错误', "E-02 Input Error"), (f"'{self.v_sp.get()}' is not a number." if is_english() else f"'{self.v_sp.get()}' 不是数字。"))
            return
        c = v - 273.15 if self.v_unit.get() == "K" else v
        if not TMIN <= c <= TMAX:
            messagebox.showerror(tr('E-03 设定值超出范围', "E-03 Setpoint Out of Range"),
                                 (f"Setpoint must be between {self.u(TMIN):.1f} and {self.u(TMAX):.1f} {self.v_unit.get()}." if is_english() else f'设定值范围为 {self.u(TMIN):.1f} 至 {self.u(TMAX):.1f} {self.v_unit.get()}.'))
            self.v_sp.set(f"{self.u(self.sp):.2f}")
            return
        if c < -150 and self.ln2_low:
            messagebox.showwarning(tr('液氮不足', "LN2 Low"), tr('液氮不足，可能无法达到 -150 °C 以下的温度。', "LN2 level is low. Temperatures below -150 °C may not be reachable."))
        self.sp = c
        self.stable_since = None
        self.log(f"SP = {self.u(c):.2f} {self.v_unit.get()}")
        if self.state == "HOLD":
            self.state = "RUN"

    def run(self):
        if not self.sensor_ok:
            messagebox.showerror(tr('E-10 传感器故障', "E-10 Sensor Fault"), tr('无法运行，温度传感器开路。', "Cannot run: temperature sensor open circuit."))
            return
        if self.v_range.get() == tr('关闭', "Off"):
            messagebox.showwarning(tr('加热器已关闭', "Heater Off"), tr('加热器已关闭，仅能通过液氮浴被动降温。', "Heater range is Off. Only passive cooling to LN2 bath is possible."))
        try:
            r = float(self.v_rate.get())
            assert 0.1 <= r <= 50
        except (ValueError, AssertionError):
            messagebox.showerror(tr('E-04 速率错误', "E-04 Rate Error"), tr('变温速率必须在 0.1 到 50 °C/min 之间。', "Ramp rate must be between 0.1 and 50 °C/min."))
            return
        if self.state != "RUN":
            self.ramp_sp = self.T
        self.state = "RUN"
        self.stable_since = None
        self.log("RUN")

    def hold(self):
        self.state = "HOLD"
        self.ramp_sp = self.T
        self.log((f"HOLD at {self.u(self.T):.2f}" if is_english() else f'保持在 {self.u(self.T):.2f}'))

    def stop(self):
        self.state = "STOP"
        self.stable_since = None
        self.log(tr('停止 - 加热器已关闭', "STOP - heater off"))

    def pid_dialog(self):
        d = tk.Toplevel(self.root)
        d.title(tr('PID 参数', "PID Parameters"))
        d.configure(bg=PANEL)
        d.transient(self.root)
        d.resizable(False, False)
        vs = {k: tk.StringVar(value=f"{getattr(self, k):g}") for k in "PID"}
        for i, k in enumerate("PID"):
            self.silk(d, {"P": tr('P（比例）', "P (proportional)"), "I": tr('I（积分，秒）', "I (integral, s)"), "D": tr('D（微分，秒）', "D (derivative, s)")}[k]).grid(
                row=i, column=0, sticky="w", padx=10, pady=4)
            tk.Entry(d, textvariable=vs[k], width=8, font=("Consolas", 12)).grid(row=i, column=1, padx=10, pady=4)

        def ok():
            try:
                vals = {k: float(vs[k].get()) for k in "PID"}
            except ValueError:
                messagebox.showerror(tr('输入错误', "Input Error"), tr('PID 参数必须是数字。', "PID values must be numbers."), parent=d)
                return
            if any(v < 0 for v in vals.values()):
                messagebox.showerror(tr('输入错误', "Input Error"), tr('PID 参数不能为负数。', "PID values must be ≥ 0."), parent=d)
                return
            for k, v in vals.items():
                setattr(self, k, v)
            self.log("PID = {P:g}/{I:g}/{D:g}".format(**vals))
            d.destroy()

        bf = tk.Frame(d, bg=PANEL)
        bf.grid(row=3, column=0, columnspan=2, pady=10)
        self.pbtn(bf, tr('确定', "OK"), ok).pack(side="left", padx=4)
        self.pbtn(bf, tr('取消', "Cancel"), d.destroy).pack(side="left", padx=4)
        d.grab_set()

    def start_log(self):
        fn = filedialog.asksaveasfilename(title=tr('记录到 CSV', "Log to CSV"), defaultextension=".csv",
                                          filetypes=[("CSV", "*.csv")], initialfile="cryo_log.csv")
        if fn:
            self.stop_log()
            self.logf = open(fn, "w", encoding="utf-8")
            self.logf.write("time_s,temperature_C,setpoint_C,heater_pct\n")
            self.leds["log"].set(True)
            self.log(tr('正在记录到 ', "Logging to ") + fn)

    def stop_log(self):
        if self.logf:
            self.logf.close()
            self.logf = None
            self.log(tr('已停止记录', "Logging stopped"))
        self.leds["log"].set(False)

    def sim_ln2(self):
        self.ln2_low = not self.ln2_low
        if self.ln2_low:
            self.log(tr('W-07 液氮不足', "W-07 LN2 level low"))
            messagebox.showwarning(tr('W-07 液氮不足', "W-07 LN2 Level Low"), tr('液氮液位低。\n请补充液氮。', "Liquid nitrogen level is low.\nRefill the dewar."))
        else:
            self.log(tr('液氮已补充', "LN2 refilled"))

    def sim_sensor(self):
        self.sensor_ok = False
        self.state = "STOP"
        self.log(tr('E-10 传感器开路', "E-10 SENSOR OPEN"))
        messagebox.showerror(tr('E-10 传感器故障', "E-10 Sensor Fault"), tr('温度传感器开路！\n已关闭加热器。', "Temperature sensor open circuit!\nHeater has been switched off."))

    def clear_sensor(self):
        self.sensor_ok = True
        self.log(tr('传感器故障已清除', "Sensor fault cleared"))

    # ---------- simulation ----------
    def tick(self):
        now = time.time()
        dt = min(0.5, now - self.last)
        self.last = now
        self.blink = int(now * 2) % 2 == 0
        heater = 0.0
        rng = self.v_range.get()
        if self.state in ("RUN", "HOLD") and self.sensor_ok and rng != tr('关闭', "Off"):
            if self.state == "RUN":
                try:
                    rate = float(self.v_rate.get())
                except ValueError:
                    rate = 10.0
                if self.v_mode.get() == tr('快速', "Fast"):
                    rate = RATE_MAX[rng]
                rate = min(rate, RATE_MAX[rng]) / 60.0
                d = self.sp - self.ramp_sp
                self.ramp_sp = self.sp if abs(d) <= rate * dt else self.ramp_sp + math.copysign(rate * dt, d)
            target = self.ramp_sp
            if self.ln2_low:
                target = max(target, -150.0)
            wn, z = 2 * math.pi / 45.0, 0.45
            a = wn * wn * (target - self.T) - 2 * z * wn * self.v
            self.v += a * dt
            self.T += self.v * dt
            heater = (self.T - BATH) / (TMAX - BATH) * 75 + 900 * self.v / 60 + 25 * a
            heater = max(0.0, min(100.0, heater))
        else:
            self.v = 0.0
            # 加热关闭：RUN/HOLD 时靠液氮被动冷却；STOP 时慢慢回到室温
            amb = 22.0 if self.state == "STOP" else BATH + 5
            self.T += (amb - self.T) * dt / 600.0
        Tm = self.T + random.gauss(0, 0.015)

        ramping = self.state == "RUN" and abs(self.ramp_sp - self.sp) > 1e-6
        if self.state == "RUN" and not ramping and abs(Tm - self.sp) < 0.1:
            self.stable_since = self.stable_since or now
        elif self.state != "HOLD":
            self.stable_since = None
        stable = self.stable_since is not None and now - self.stable_since >= 10
        if stable and not getattr(self, "_was_stable", False):
            self.log((f"Stable at {self.u(self.sp):.2f} {self.v_unit.get()}" if is_english() else f'温度已稳定在 {self.u(self.sp):.2f} {self.v_unit.get()}'))
        self._was_stable = stable

        if self.sensor_ok:
            self.seg_pv.show(f"{self.u(Tm):.2f}")
        else:
            self.seg_pv.show("OPEn" if self.blink else "Err")
        self.seg_sp.show(f"{self.u(self.sp):.2f}")
        self.leds["heat"].set(heater > 0.5)
        self.leds["ramp"].set(ramping)
        self.leds["stable"].set(stable)
        self.leds["alarm"].set(not self.sensor_ok and self.blink)
        self.leds["ln2"].set(self.ln2_low and self.blink)
        self.v_state.set((f"STATE: {self.state}" if is_english() else f'状态：{dict(RUN="运行",HOLD="保持",STOP="停止")[self.state]}') + (tr(' / 稳定', " / STABLE") if stable else (tr(' / 变温', " / RAMPING") if ramping else "")))
        self.v_hp.set(f"{heater:.1f} %")
        c = self.hbar
        c.delete("all")
        for i in range(10):
            y1 = 168 - i * 16.6
            lit = heater >= (i + 0.5) * 10
            col = ("#3cff5a" if i < 6 else "#ffd400" if i < 8 else "#ff4040") if lit else "#333"
            c.create_rectangle(6, y1 - 13, 42, y1, fill=col, outline="")

        t = now - self.t0
        self.hist_t.append(t)
        self.hist_T.append(self.u(Tm) if self.sensor_ok else float("nan"))
        self.hist_S.append(self.u(self.sp))
        span = {"2 min": 120, "10 min": 600, "30 min": 1800}[self.v_span.get()]
        while self.hist_t and self.hist_t[0] < t - 1800:
            for h in (self.hist_t, self.hist_T, self.hist_S):
                h.pop(0)
        i0 = next((i for i, x in enumerate(self.hist_t) if x >= t - span), 0)
        step = max(1, (len(self.hist_t) - i0) // 600)
        xs = self.hist_t[i0::step]
        ys = self.hist_T[i0::step]
        pairs = [(x, y) for x, y in zip(xs, ys) if y == y]
        self.plot.xr = (max(0.0, t - span), max(t, 10.0))
        self.plot.set_series("PV", [p[0] for p in pairs], [p[1] for p in pairs], color="#3cff5a", width=2)
        self.plot.set_series("SP", xs, self.hist_S[i0::step], color="#ffb02e", width=1, dash=(5, 3))
        self.plot.redraw()
        if self.logf:
            self.logf.write(f"{t:.1f},{Tm:.3f},{self.sp:.3f},{heater:.1f}\n")
        self.root.after(100, self.tick)


if __name__ == "__main__":
    init_dpi()
    root = tk.Tk()
    ttk.Style(root).theme_use("clam")
    App(root)
    root.mainloop()
