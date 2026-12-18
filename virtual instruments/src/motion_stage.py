"""模拟三轴位移台控制器 MotionPro —— 工业浅色面板风格（中文界面）。

覆盖：菜单、单选（绝对/相对）、多个数值输入框、大按钮、点动按钮、下拉框（步长）、滑块（速度）、
表格（位置列表 Treeview）、XY 位置示意图、Z 轴进度条、指示灯（回零/运动/限位/报警）、
是/否确认弹窗、报错弹窗、急停与复位。
"""
from common import tr, is_english
import random
import time
import tkinter as tk
from tkinter import ttk, messagebox

from common import init_dpi, Led

BG = "#e9eef3"
CARD = "#ffffff"
HEAD = "#1f4e79"
BLUE = "#2b6cb0"
TXT = "#1d2733"
LIM = {"X": (0.0, 100.0), "Y": (0.0, 100.0), "Z": (0.0, 25.0)}
FONT = (tr("Microsoft YaHei UI", "Segoe UI"), 10)


class Axis:
    def __init__(self, name):
        self.name = name
        lo, hi = LIM[name]
        self.pos = round(random.uniform(lo + 2, hi - 2), 3)
        self.target = self.pos
        self.homed = False
        self.homing = False
        self.alarm = False
        self.limit = False

    @property
    def moving(self):
        return abs(self.target - self.pos) > 1e-9


class App:
    def __init__(self, root):
        self.root = root
        root.title(tr("MotionPro 三轴位移台控制器 - [控制器 MP-300, COM3]", "MotionPro Three-Axis Stage Controller - [Controller MP-300, COM3]"))
        root.geometry(tr("1180x760", "1240x775"))
        root.configure(bg=BG)
        self.ax = {n: Axis(n) for n in "XYZ"}
        self.mode = tk.StringVar(value="abs")
        self.speed = tk.DoubleVar(value=5.0)
        self.step = tk.StringVar(value="1")
        self.unit = tk.StringVar(value="mm")
        self.estop = False
        self.pending = None
        self.tgt = {n: tk.StringVar(value="0") for n in "XYZ"}
        self.pos_txt = {n: tk.StringVar() for n in "XYZ"}
        self.last = time.time()
        self._menu()
        self._build()
        self.root.after(30, self.tick)
        self.log(tr("控制器 MP-300 已连接（COM3, 115200）", "Controller MP-300 Connected (COM3, 115200) "))
        self.log(tr("提示：上电后各轴需先回零", "Info: Home all axes before moving"))

    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label=tr("清空日志", "Clear Log"), command=lambda: self.logbox.delete(0, "end"))
        f.add_separator()
        f.add_command(label=tr("退出", "Exit"), command=self.root.destroy)
        m.add_cascade(label=tr("文件", "File"), menu=f)
        mv = tk.Menu(m, tearoff=0)
        mv.add_command(label=tr("执行移动", "Move"), accelerator="Ctrl+M", command=self.move)
        mv.add_command(label=tr("全部回零", "Home All"), command=lambda: self.home("XYZ"))
        mv.add_command(label=tr("停止", "Stop"), command=self.stop)
        mv.add_separator()
        mv.add_command(label=tr("急停", "Emergency Stop"), accelerator="Esc", command=self.emergency)
        mv.add_command(label=tr("报警复位", "Reset Alarm"), command=self.reset)
        m.add_cascade(label=tr("运动", "Motion"), menu=mv)
        st = tk.Menu(m, tearoff=0)
        um = tk.Menu(st, tearoff=0)
        um.add_radiobutton(label=tr("毫米 (mm)", "Millimeters (mm)"), value="mm", variable=self.unit, command=self.refresh)
        um.add_radiobutton(label=tr("微米 (µm)", "Micrometers (µm)"), value="um", variable=self.unit, command=self.refresh)
        st.add_cascade(label=tr("显示单位", "Display Units"), menu=um)
        st.add_command(label=tr("软限位信息", "Soft Limits"), command=lambda: messagebox.showinfo(
            tr("软限位", "Soft Limit"), "X: 0 ~ 100 mm\nY: 0 ~ 100 mm\nZ: 0 ~ 25 mm"))
        m.add_cascade(label=tr("设置", "Settings"), menu=st)
        sm = tk.Menu(m, tearoff=0)
        sm.add_command(label=tr("X 轴驱动器报警", "X axis drive alarm"), command=lambda: self.sim_alarm("X"))
        sm.add_command(label=tr("Z 轴触发限位开关", "Z axis limit switch tripped"), command=lambda: self.sim_limit("Z"))
        m.add_cascade(label=tr("模拟故障", "Simulate Fault"), menu=sm)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label=tr("关于", "About"), command=lambda: messagebox.showinfo(tr("关于", "About"), tr("MotionPro 3.1\n模拟三轴位移台控制软件", "MotionPro 3.1\nSimulated three-axis motion controller")))
        m.add_cascade(label=tr("帮助", "Help"), menu=h)
        self.root.config(menu=m)
        self.root.bind("<Escape>", lambda e: self.emergency())
        self.root.bind("<Control-m>", lambda e: self.move())

    def card(self, parent, title):
        outer = tk.Frame(parent, bg="#c9d3dd", padx=1, pady=1)
        tk.Label(outer, text="  " + title, bg=HEAD, fg="white", anchor="w", font=(tr("Microsoft YaHei UI", "Segoe UI"), 10, "bold"),
                 pady=4).pack(fill="x")
        inner = tk.Frame(outer, bg=CARD, padx=10, pady=8)
        inner.pack(fill="both", expand=True)
        return outer, inner

    def bigbtn(self, parent, text, cmd, bg=BLUE, fg="white", w=10):
        return tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=bg, activeforeground=fg,
                         font=(tr("Microsoft YaHei UI", "Segoe UI"), 11, "bold"), relief="raised", bd=2, width=w, pady=4)

    def _build(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="both", expand=True, padx=10, pady=10)
        left = tk.Frame(top, bg=BG)
        left.pack(side="left", fill="both", expand=True)

        o, c = self.card(left, tr("当前位置", "Current position"))
        o.pack(fill="x")
        self.leds = {}
        for r, n in enumerate("XYZ"):
            tk.Label(c, text=n, bg=CARD, fg=HEAD, font=("Arial Black", 22)).grid(row=r, column=0, padx=(4, 12))
            tk.Label(c, textvariable=self.pos_txt[n], bg="#0b1a2a", fg="#7CFC9A", width=12, anchor="e",
                     font=("Consolas", 22, "bold"), padx=8).grid(row=r, column=1, pady=4)
            lf = tk.Frame(c, bg=CARD)
            lf.grid(row=r, column=2, padx=10)
            d = {}
            for i, (k, t, col) in enumerate((("homed", tr("已回零", "Homed"), "#2ecc40"), ("moving", tr("运动中", "Moving"), "#ffcc00"),
                                              ("limit", tr("限位", "Limit"), "#ff8800"), ("alarm", tr("报警", "Call the police"), "#ff2a2a"))):
                d[k] = Led(lf, bg=CARD, on=col, off="#c4ccd4", outline="#8895a2")
                d[k].grid(row=0, column=2 * i)
                tk.Label(lf, text=t, bg=CARD, fg=TXT, font=FONT).grid(row=0, column=2 * i + 1, padx=(0, 8))
            self.leds[n] = d
            bf = tk.Frame(c, bg=CARD)
            bf.grid(row=r, column=3)
            tk.Button(bf, text="◀ −", width=5, font=FONT, command=lambda n=n: self.jog(n, -1)).pack(side="left", padx=2)
            tk.Button(bf, text="+ ▶", width=5, font=FONT, command=lambda n=n: self.jog(n, +1)).pack(side="left", padx=2)
            tk.Button(bf, text=tr("回零", "Home"), width=5, font=FONT, command=lambda n=n: self.home(n)).pack(side="left", padx=2)

        mid = tk.Frame(left, bg=BG)
        mid.pack(fill="x", pady=10)
        o, c = self.card(mid, tr("移动到目标", "Move to Target"))
        o.pack(side="left", fill="both", expand=True)
        rf = tk.Frame(c, bg=CARD)
        rf.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        tk.Label(rf, text=tr("移动方式：", "Mode: "), bg=CARD, fg=TXT, font=FONT).pack(side="left")
        tk.Radiobutton(rf, text=tr("绝对位置", "Absolute"), value="abs", variable=self.mode, bg=CARD, font=FONT,
                       command=self.mode_changed).pack(side="left")
        tk.Radiobutton(rf, text=tr("相对位置（增量）", "Relative position (Offset) "), value="rel", variable=self.mode, bg=CARD, font=FONT,
                       command=self.mode_changed).pack(side="left", padx=8)
        self.ent = {}
        for i, n in enumerate("XYZ"):
            tk.Label(c, text=(f"{n} Target (mm)" if is_english() else f"{n} 目标 (mm)"), bg=CARD, fg=TXT, font=FONT).grid(row=1, column=i, sticky="w", padx=4)
            e = tk.Entry(c, textvariable=self.tgt[n], width=11, font=("Consolas", 13), relief="solid", bd=1, justify="right")
            e.grid(row=2, column=i, padx=4, pady=2, ipady=2)
            e.bind("<Return>", lambda ev: self.move())
            self.ent[n] = e
        self.bigbtn(c, tr("移 动", "Move"), self.move, w=8).grid(row=2, column=3, padx=(12, 4))
        self.v_hint = tk.StringVar(value=tr("输入各轴目标的绝对坐标", "Enter absolute coordinates"))
        tk.Label(c, textvariable=self.v_hint, bg=CARD, fg="#6b7785", font=(tr("Microsoft YaHei UI", "Segoe UI"), 9)).grid(
            row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))

        o, c = self.card(mid, tr("参数", "Parameters"))
        o.pack(side="left", fill="both", padx=(10, 0))
        tk.Label(c, text=tr("速度 (mm/s)", "Speed (mm/s)"), bg=CARD, fg=TXT, font=FONT).grid(row=0, column=0, sticky="w")
        tk.Scale(c, from_=0.1, to=20, resolution=0.1, orient="horizontal", variable=self.speed, length=200,
                 bg=CARD, highlightthickness=0, font=("Consolas", 9)).grid(row=1, column=0, columnspan=2)
        tk.Label(c, text=tr("点动步长 (mm)", "Jog Step (mm)"), bg=CARD, fg=TXT, font=FONT).grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Combobox(c, textvariable=self.step, width=8, state="readonly",
                     values=("0.001", "0.01", "0.1", "1", "5", "10")).grid(row=2, column=1, pady=(6, 0))

        low = tk.Frame(left, bg=BG)
        low.pack(fill="both", expand=True)
        o, c = self.card(low, tr("位置列表", "Positions"))
        o.pack(side="left", fill="both", expand=True)
        self.tree = ttk.Treeview(c, columns=("name", "x", "y", "z"), show="headings", height=7)
        for col, t, w in (("name", tr("名称", "Name"), 110), ("x", "X (mm)", 90), ("y", "Y (mm)", 90), ("z", "Z (mm)", 90)):
            self.tree.heading(col, text=t)
            self.tree.column(col, width=w, anchor="center")
        self.tree.pack(side="left", fill="both", expand=True)
        for i, p in enumerate(((10, 10, 5), (50, 50, 12.5), (90, 20, 3))):
            self.tree.insert("", "end", values=((f"Sample {i + 1}" if is_english() else f"样品 {i + 1}"), *[f"{v:.3f}" for v in p]))
        bf = tk.Frame(c, bg=CARD)
        bf.pack(side="left", fill="y", padx=(8, 0))
        for t, cmd in ((tr("保存当前位置", "Save Position"), self.save_pos), (tr("前往选中位置", "Go to Position"), self.goto_sel), (tr("删除选中", "Delete"), self.del_sel)):
            tk.Button(bf, text=t, font=FONT, width=tr(12, 15), command=cmd).pack(pady=3)

        right = tk.Frame(top, bg=BG)
        right.pack(side="left", fill="y", padx=(10, 0))
        o, c = self.card(right, tr("XY 平面示意 / Z 高度", "XY Plane View / Z Height"))
        o.pack(fill="x")
        self.map = tk.Canvas(c, width=300, height=300, bg="#f6f9fc", highlightthickness=1, highlightbackground="#c9d3dd")
        self.map.grid(row=0, column=0)
        self.zbar = tk.Canvas(c, width=40, height=300, bg="#f6f9fc", highlightthickness=1, highlightbackground="#c9d3dd")
        self.zbar.grid(row=0, column=1, padx=(8, 0))
        bf = tk.Frame(right, bg=BG)
        bf.pack(fill="x", pady=10)
        self.bigbtn(bf, tr("全部回零", "Home All"), lambda: self.home("XYZ"), w=9).pack(side="left", padx=(0, 6))
        self.bigbtn(bf, tr("停 止", "Stop"), self.stop, bg="#f0a020", w=7).pack(side="left", padx=6)
        self.bigbtn(bf, tr("复 位", "Reset"), self.reset, bg="#6b7785", w=7).pack(side="left", padx=6)
        es = tk.Button(right, text=tr("急  停", "E-STOP"), command=self.emergency, bg="#d81e1e", fg="white", activebackground="#a00",
                       font=(tr("Microsoft YaHei UI", "Segoe UI"), 18, "bold"), relief="raised", bd=4, height=1)
        es.pack(fill="x", pady=(0, 10))
        o, c = self.card(right, tr("运行日志", "Run Log"))
        o.pack(fill="both", expand=True)
        self.logbox = tk.Listbox(c, font=(tr("Microsoft YaHei UI", "Segoe UI"), 9), height=8, relief="flat", bg="#fbfcfd")
        self.logbox.pack(fill="both", expand=True)

        sb = tk.Frame(self.root, bg=HEAD)
        sb.pack(side="bottom", fill="x")
        self.v_sb = tk.StringVar(value=tr("就绪", "Ready"))
        tk.Label(sb, textvariable=self.v_sb, bg=HEAD, fg="white", font=FONT, anchor="w").pack(side="left", padx=8, pady=2)
        tk.Label(sb, text="COM3  115200bps", bg=HEAD, fg="#bcd", font=FONT).pack(side="right", padx=8)
        self.refresh()
        self.mode_changed()

    # ---------- helpers ----------
    def log(self, msg):
        self.logbox.insert("end", time.strftime("%H:%M:%S  ") + msg)
        self.logbox.see("end")

    def fmt(self, v):
        return f"{v * 1000:.1f} µm" if self.unit.get() == "um" else f"{v:.4f} mm"

    def mode_changed(self):
        if self.mode.get() == "abs":
            self.v_hint.set(tr("输入各轴目标的绝对坐标", "Enter absolute coordinates"))
            for n in "XYZ":
                self.tgt[n].set(f"{self.ax[n].pos:.3f}")
        else:
            self.v_hint.set(tr("输入各轴相对当前位置的增量（可为负），0 表示该轴不动", "Enter an offset from each current position (negative values allowed), 0 leaves the axis in place"))
            for n in "XYZ":
                self.tgt[n].set("0")

    def blocked(self):
        if self.estop:
            messagebox.showerror(tr("急停中", "Emergency stop active"), tr("系统处于急停状态，请先点击“复位”。", "Emergency stop is active. Click “Reset”. "))
            return True
        bad = [n for n in "XYZ" if self.ax[n].alarm]
        if bad:
            messagebox.showerror(tr("驱动器报警", "Drive Alarm"), (f"{', '.join(bad)} axis drive alarm. Reset the drive first. " if is_english() else f"{'、'.join(bad)} 轴驱动器报警，请先复位。"))
            return True
        return False

    def check_homed(self, axes):
        un = [n for n in axes if not self.ax[n].homed]
        if not un:
            return True
        if messagebox.askyesno(tr("轴未回零", "Axis Not Homed"), (f"{', '.join(un)} axis has not been homed. Position is uncertain. \n\nHome first?\n"
                                         " (Choose “No”cancels this move) " if is_english() else f"{'、'.join(un)} 轴尚未回零，位置不可信。\n\n是否先执行回零？\n"
                                         "（选“否”将取消本次移动）")):
            self.home("".join(un))
        return False

    def start_move(self, targets):
        for n, t in targets.items():
            lo, hi = LIM[n]
            if not lo <= t <= hi:
                messagebox.showerror(tr("超出软限位", "Soft Limit Exceeded"), (f"{n} target {t:.4f} mm is outside the soft limits {lo:g} ~ {hi:g} mm. \nMove canceled. " if is_english() else f"{n} 轴目标 {t:.4f} mm 超出软限位范围 {lo:g} ~ {hi:g} mm。\n移动已取消。"))
                return False
        for n, t in targets.items():
            self.ax[n].target = t
        self.log(tr("移动到 ", "Moving to ") + ", ".join(f"{n}={t:.4f}" for n, t in targets.items()))
        self.v_sb.set(tr("运动中...", "Moving..."))
        return True

    # ---------- actions ----------
    def move(self):
        if self.blocked():
            return
        vals = {}
        for n in "XYZ":
            s = self.tgt[n].get().strip()
            try:
                vals[n] = float(s)
            except ValueError:
                messagebox.showerror(tr("输入错误", "Invalid Input"), (f"{n} target “{s}” is not a valid number. " if is_english() else f"{n} 轴目标“{s}”不是有效数字。"))
                self.ent[n].focus_set()
                return
        if self.mode.get() == "abs":
            targets = vals
        else:
            targets = {n: round(self.ax[n].pos + v, 6) for n, v in vals.items() if v != 0}
            if not targets:
                messagebox.showinfo(tr("提示", "Info"), tr("所有增量均为 0，无需移动。", "All offsets are 0. No move required. "))
                return
        if not self.check_homed(targets):
            return
        self.start_move(targets)

    def jog(self, n, sign):
        if self.blocked() or not self.check_homed(n):
            return
        st = float(self.step.get())
        self.start_move({n: round(self.ax[n].target + sign * st, 6)})

    def home(self, axes):
        if self.blocked():
            return
        for n in axes:
            a = self.ax[n]
            a.homing = True
            a.homed = False
            a.target = 0.0
            a.limit = False
        self.log((f"{', '.join(axes)} axis homing started" if is_english() else f"{'、'.join(axes)} 轴开始回零"))
        self.v_sb.set(tr("回零中...", "Homing..."))

    def stop(self):
        for a in self.ax.values():
            a.target = a.pos
            a.homing = False
        self.log(tr("停止", "Stop"))
        self.v_sb.set(tr("已停止", "Stopped"))

    def emergency(self):
        self.stop()
        self.estop = True
        self.log(tr("！！急停！！", "!!Emergency Stop!!"))
        self.v_sb.set(tr("急停 —— 请检查后点击复位", "Emergency Stop —— Check the stage and click Reset"))
        messagebox.showwarning(tr("急停", "Emergency Stop"), tr("已触发急停，所有轴立即停止。\n确认安全后点击“复位”。", "Emergency stop activated. All axes stopped. \nWhen safe, click “Reset”. "))

    def reset(self):
        self.estop = False
        for a in self.ax.values():
            a.alarm = False
            a.limit = False
        self.log(tr("报警复位", "Reset Alarm"))
        self.v_sb.set(tr("就绪", "Ready"))

    def sim_alarm(self, n):
        a = self.ax[n]
        a.target = a.pos
        a.alarm = True
        a.homed = False
        self.log((f"Error E-21: {n} axis overcurrent alarm" if is_english() else f"错误 E-21：{n} 轴驱动器过流报警"))
        self.v_sb.set((f"{n} axis alarm" if is_english() else f"{n} 轴报警"))
        messagebox.showerror(tr("驱动器报警", "Drive Alarm"), (f"Error E-21: {n} axis overcurrent alarm. \nAxis stopped. Home the axis again. " if is_english() else f"错误 E-21：{n} 轴驱动器过流报警。\n该轴已停止并失去回零状态。"))

    def sim_limit(self, n):
        a = self.ax[n]
        a.target = a.pos
        a.limit = True
        self.log((f"Warning: {n} axis hard limit reached" if is_english() else f"警告：{n} 轴触发硬限位"))
        messagebox.showwarning(tr("限位", "Limit"), (f"{n} axis hard limit tripped. Motion stopped. \nReset and move in the reverse direction. " if is_english() else f"{n} 轴触发硬限位开关，运动已停止。\n请复位后反向移动。"))

    def save_pos(self):
        k = len(self.tree.get_children()) + 1
        self.tree.insert("", "end", values=((f"Position {k}" if is_english() else f"位置 {k}"), *[f"{self.ax[n].pos:.3f}" for n in "XYZ"]))
        self.log((f"Position saved {k}" if is_english() else f"已保存位置 {k}"))

    def goto_sel(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(tr("提示", "Info"), tr("请先在列表中选中一个位置。", "Select a position first. "))
            return
        v = self.tree.item(sel[0], "values")
        if self.blocked() or not self.check_homed("XYZ"):
            return
        self.start_move({"X": float(v[1]), "Y": float(v[2]), "Z": float(v[3])})

    def del_sel(self):
        for s in self.tree.selection():
            self.tree.delete(s)

    # ---------- simulation ----------
    def tick(self):
        now = time.time()
        dt = min(0.2, now - self.last)
        self.last = now
        was_moving = any(a.moving for a in self.ax.values())
        for a in self.ax.values():
            if a.moving:
                v = 10.0 if a.homing else self.speed.get()
                d = a.target - a.pos
                stepv = v * dt
                a.pos = a.target if abs(d) <= stepv else a.pos + stepv * (1 if d > 0 else -1)
            if not a.moving and a.homing:
                a.homing = False
                a.homed = True
                a.pos = a.target = 0.0
                self.log((f"{a.name} axis homed" if is_english() else f"{a.name} 轴回零完成"))
        if was_moving and not any(a.moving for a in self.ax.values()) and not self.estop:
            self.v_sb.set(tr("到位", "In Position"))
            self.log(tr("到位：", "In Position: ") + ", ".join(f"{a.name}={a.pos:.4f}" for a in self.ax.values()))
        self.refresh()
        self.root.after(30, self.tick)

    def refresh(self):
        for n, a in self.ax.items():
            self.pos_txt[n].set(self.fmt(a.pos))
            d = self.leds[n]
            d["homed"].set(a.homed)
            d["moving"].set(a.moving)
            d["limit"].set(a.limit)
            d["alarm"].set(a.alarm or self.estop)
        m = self.map
        m.delete("all")
        S = 300
        for i in range(0, 101, 10):
            p = 10 + i * 2.8
            m.create_line(p, 10, p, 290, fill="#e1e7ee")
            m.create_line(10, p, 290, p, fill="#e1e7ee")
            if i % 50 == 0:
                m.create_text(p, 296, text=str(i), font=("Consolas", 7), fill="#6b7785", anchor="s")
        m.create_rectangle(10, 10, 290, 290, outline="#8895a2")
        X, Y = self.ax["X"], self.ax["Y"]
        tx, ty = 10 + X.target * 2.8, 290 - Y.target * 2.8
        m.create_line(tx - 7, ty, tx + 7, ty, fill="#d81e1e", width=2)
        m.create_line(tx, ty - 7, tx, ty + 7, fill="#d81e1e", width=2)
        px, py = 10 + X.pos * 2.8, 290 - Y.pos * 2.8
        m.create_oval(px - 7, py - 7, px + 7, py + 7, fill=BLUE, outline="white", width=2)
        m.create_text(14, 14, text=f"X {X.pos:.2f}  Y {Y.pos:.2f}", anchor="nw", font=("Consolas", 9), fill=TXT)
        z = self.zbar
        z.delete("all")
        h = self.ax["Z"].pos / 25.0 * 280
        z.create_rectangle(10, 290 - h, 30, 290, fill="#4fa3e0", outline="")
        z.create_rectangle(10, 10, 30, 290, outline="#8895a2")
        z.create_text(20, 8, text="Z", anchor="n", font=("Consolas", 8))


if __name__ == "__main__":
    init_dpi()
    root = tk.Tk()
    ttk.Style(root).theme_use("vista" if "vista" in ttk.Style(root).theme_names() else "default")
    App(root)
    root.mainloop()
