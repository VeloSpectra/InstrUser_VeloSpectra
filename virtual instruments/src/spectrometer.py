"""模拟光谱仪 SpectraLab 3000 —— 经典 Windows 灰色界面风格（英文界面）。

覆盖：标准菜单栏 + 快捷键、工具栏按钮、文本输入 + Apply、Spinbox、下拉框、复选框、单选框、
模态设置对话框、进度条、状态栏、指示灯、实时光谱曲线、报错/警告/提示弹窗、文件保存对话框。
"""
import math
import random
import time
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from common import init_dpi, Plot, Led

APP = "SpectraLab 3000"
N = 1024
WL0, WL1 = 200.0, 1100.0
WLS = [WL0 + (WL1 - WL0) * i / (N - 1) for i in range(N)]


def g(x, c, w):
    return math.exp(-0.5 * ((x - c) / w) ** 2)


LAMPS = {
    "Halogen": [0.9 * g(w, 680, 170) * (1 - 0.35 * g(w, 760, 5)) + 0.02 for w in WLS],
    "Deuterium": [0.7 * g(w, 250, 40) + 0.25 * g(w, 350, 90) + 0.9 * g(w, 656.1, 1.3) + 0.45 * g(w, 486.0, 1.3)
                  for w in WLS],
    "Hg-Ar": [sum(a * g(w, c, 1.1) for c, a in ((253.7, .5), (365.0, .35), (404.7, .45), (435.8, .9), (546.1, 1.0),
                                                   (577.0, .4), (579.1, .4), (696.5, .3), (763.5, .6), (811.5, .45),
                                                   (912.3, .25))) for w in WLS],
    "Off": [0.0] * N,
}
SAMPLE_T = [1 - 0.6 * g(w, 520, 30) - 0.25 * g(w, 830, 45) for w in WLS]
DARK_LEVEL = 1000.0
FULL = 65535


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP} - Spectrometer Control")
        root.geometry("1180x720")
        root.minsize(900, 560)
        self.connected = True
        self.running = False
        self.continuous = False
        self.scan_t0 = 0.0
        self.scans = 0
        self.dark = None
        self.ref = None
        self.spec = None
        self.drift = 1.0
        self.lamp_ok = True
        self.force_sat = False
        self.det_temp = -10.0
        self.trigger = "Software"
        self.nonlin = tk.BooleanVar(value=True)

        self.v_it = tk.StringVar(value="100")
        self.it_ms = 100.0
        self.v_avg = tk.StringVar(value="1")
        self.v_box = tk.StringVar(value="0")
        self.v_mode = tk.StringVar(value="Scope (counts)")
        self.v_src = tk.StringVar(value="Halogen")
        self.v_dark = tk.BooleanVar(value=False)
        self.v_edark = tk.BooleanVar(value=True)
        self.v_wl0 = tk.StringVar(value="200")
        self.v_wl1 = tk.StringVar(value="1100")
        self.v_auto = tk.BooleanVar(value=True)
        self.v_grid = tk.BooleanVar(value=True)
        self.v_peak = tk.BooleanVar(value=True)
        self.res = {k: tk.StringVar(value="---") for k in ("peak_wl", "peak_val", "fwhm", "total")}

        self._menu()
        self._toolbar()
        self._body()
        self._statusbar()
        root.bind("<F5>", lambda e: self.start(True))
        root.bind("<F6>", lambda e: self.start(False))
        root.bind("<F7>", lambda e: self.stop())
        root.bind("<Control-s>", lambda e: self.save())
        self.root.after(50, self.tick)
        self.log("Device SL3000-USB connected.")

    # ---------- UI ----------
    def _menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="Save Spectrum...", accelerator="Ctrl+S", command=self.save)
        f.add_separator()
        f.add_command(label="Connect Device", command=self.connect)
        f.add_command(label="Disconnect Device", command=self.disconnect)
        f.add_separator()
        f.add_command(label="Exit", command=self.root.destroy)
        m.add_cascade(label="File", menu=f)
        a = tk.Menu(m, tearoff=0)
        a.add_command(label="Start Continuous", accelerator="F5", command=lambda: self.start(True))
        a.add_command(label="Single Acquisition", accelerator="F6", command=lambda: self.start(False))
        a.add_command(label="Stop", accelerator="F7", command=self.stop)
        a.add_separator()
        a.add_command(label="Store Dark Spectrum", command=self.store_dark)
        a.add_command(label="Store Reference Spectrum", command=self.store_ref)
        a.add_command(label="Clear Dark / Reference", command=self.clear_dr)
        m.add_cascade(label="Acquisition", menu=a)
        s = tk.Menu(m, tearoff=0)
        s.add_command(label="Device Settings...", command=self.settings_dialog)
        md = tk.Menu(s, tearoff=0)
        for mode in ("Scope (counts)", "Absorbance (AU)", "Transmittance (%)"):
            md.add_radiobutton(label=mode, variable=self.v_mode, value=mode, command=self.mode_changed)
        s.add_cascade(label="Measurement Mode", menu=md)
        m.add_cascade(label="Settings", menu=s)
        v = tk.Menu(m, tearoff=0)
        v.add_checkbutton(label="Autoscale Y", variable=self.v_auto, command=self.redraw)
        v.add_checkbutton(label="Show Grid", variable=self.v_grid, command=self.redraw)
        v.add_checkbutton(label="Show Peak Marker", variable=self.v_peak, command=self.redraw)
        m.add_cascade(label="View", menu=v)
        sim = tk.Menu(m, tearoff=0)
        sim.add_command(label="Lamp Failure", command=self.sim_lamp)
        sim.add_command(label="Force Saturation (toggle)", command=self.sim_sat)
        sim.add_command(label="USB Communication Error", command=self.sim_usb)
        m.add_cascade(label="Simulate", menu=sim)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label="About...", command=lambda: messagebox.showinfo(
            "About", f"{APP}\nSimulated spectrometer for GUI automation tests.\nVersion 1.0"))
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)

    def _toolbar(self):
        tb = ttk.Frame(self.root, padding=(4, 3))
        tb.pack(side="top", fill="x")
        ttk.Button(tb, text="▶ Start", command=lambda: self.start(True)).pack(side="left", padx=2)
        ttk.Button(tb, text="Single", command=lambda: self.start(False)).pack(side="left", padx=2)
        ttk.Button(tb, text="■ Stop", command=self.stop).pack(side="left", padx=2)
        ttk.Separator(tb, orient="vertical").pack(side="left", fill="y", padx=6)
        ttk.Button(tb, text="Store Dark", command=self.store_dark).pack(side="left", padx=2)
        ttk.Button(tb, text="Store Ref", command=self.store_ref).pack(side="left", padx=2)
        ttk.Button(tb, text="Save...", command=self.save).pack(side="left", padx=2)
        ttk.Separator(tb, orient="vertical").pack(side="left", fill="y", padx=6)
        ttk.Label(tb, text="Mode:").pack(side="left")
        cb = ttk.Combobox(tb, textvariable=self.v_mode, state="readonly", width=18,
                          values=("Scope (counts)", "Absorbance (AU)", "Transmittance (%)"))
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.mode_changed())
        ttk.Separator(self.root).pack(side="top", fill="x")

    def _body(self):
        body = ttk.Frame(self.root, padding=6)
        body.pack(side="top", fill="both", expand=True)
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")

        acq = ttk.LabelFrame(left, text="Acquisition", padding=8)
        acq.pack(fill="x", pady=(0, 6))
        ttk.Label(acq, text="Integration time (ms):").grid(row=0, column=0, sticky="w")
        e = ttk.Entry(acq, textvariable=self.v_it, width=9)
        e.grid(row=0, column=1, padx=4, pady=2)
        e.bind("<Return>", lambda ev: self.apply_it())
        ttk.Button(acq, text="Apply", width=6, command=self.apply_it).grid(row=0, column=2)
        ttk.Label(acq, text="Scans to average:").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(acq, from_=1, to=100, textvariable=self.v_avg, width=7).grid(row=1, column=1, padx=4, pady=2, sticky="w")
        ttk.Label(acq, text="Boxcar width:").grid(row=2, column=0, sticky="w")
        ttk.Spinbox(acq, from_=0, to=20, textvariable=self.v_box, width=7).grid(row=2, column=1, padx=4, pady=2, sticky="w")
        ttk.Checkbutton(acq, text="Subtract stored dark", variable=self.v_dark, command=self.dark_toggled).grid(
            row=3, column=0, columnspan=3, sticky="w")
        ttk.Checkbutton(acq, text="Electric dark correction", variable=self.v_edark).grid(
            row=4, column=0, columnspan=3, sticky="w")

        src = ttk.LabelFrame(left, text="Light Source", padding=8)
        src.pack(fill="x", pady=(0, 6))
        for i, s in enumerate(("Halogen", "Deuterium", "Hg-Ar", "Off")):
            ttk.Radiobutton(src, text=s, value=s, variable=self.v_src).grid(row=i // 2, column=i % 2, sticky="w", padx=4)

        rng = ttk.LabelFrame(left, text="Display Range", padding=8)
        rng.pack(fill="x", pady=(0, 6))
        ttk.Label(rng, text="Start (nm):").grid(row=0, column=0, sticky="w")
        ttk.Entry(rng, textvariable=self.v_wl0, width=8).grid(row=0, column=1, padx=4, pady=2)
        ttk.Label(rng, text="End (nm):").grid(row=1, column=0, sticky="w")
        ttk.Entry(rng, textvariable=self.v_wl1, width=8).grid(row=1, column=1, padx=4, pady=2)
        ttk.Button(rng, text="Apply", width=6, command=self.apply_range).grid(row=0, column=2, rowspan=2, padx=4)

        res = ttk.LabelFrame(left, text="Results", padding=8)
        res.pack(fill="x", pady=(0, 6))
        rows = (("Peak wavelength (nm):", "peak_wl"), ("Peak intensity:", "peak_val"),
                ("FWHM (nm):", "fwhm"), ("Integrated counts:", "total"))
        for i, (t, k) in enumerate(rows):
            ttk.Label(res, text=t).grid(row=i, column=0, sticky="w", pady=1)
            tk.Label(res, textvariable=self.res[k], width=12, anchor="e", relief="sunken", bg="white",
                     font=("Consolas", 10)).grid(row=i, column=1, padx=4, pady=1)

        st = ttk.LabelFrame(left, text="Status", padding=8)
        st.pack(fill="x")
        self.led_acq = Led(st, on="#2ecc40")
        self.led_acq.grid(row=0, column=0)
        ttk.Label(st, text="Acquiring").grid(row=0, column=1, sticky="w")
        self.led_sat = Led(st, on="#ff2a2a")
        self.led_sat.grid(row=0, column=2, padx=(12, 0))
        ttk.Label(st, text="Saturated").grid(row=0, column=3, sticky="w")
        self.led_con = Led(st, on="#2ecc40")
        self.led_con.grid(row=1, column=0)
        self.led_con.set(True)
        ttk.Label(st, text="Connected").grid(row=1, column=1, sticky="w")
        self.led_lamp = Led(st, on="#ffcc00")
        self.led_lamp.grid(row=1, column=2, padx=(12, 0))
        self.led_lamp.set(True)
        ttk.Label(st, text="Lamp").grid(row=1, column=3, sticky="w")

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.plot = Plot(right, width=760, height=560, title="Spectrum", xlabel="Wavelength (nm)",
                         ylabel="Intensity (counts)", margins=(70, 26, 18, 46))
        self.plot.pack(fill="both", expand=True)
        self.plot.xr = (200.0, 1100.0)
        lf = ttk.LabelFrame(right, text="Event Log", padding=2)
        lf.pack(fill="x", pady=(6, 0))
        self.logbox = tk.Listbox(lf, height=4, font=("Consolas", 9))
        self.logbox.pack(fill="x")

    def _statusbar(self):
        sb = ttk.Frame(self.root, relief="sunken", padding=(4, 1))
        sb.pack(side="bottom", fill="x")
        self.v_status = tk.StringVar(value="Ready")
        ttk.Label(sb, textvariable=self.v_status, width=62).pack(side="left")
        self.v_scans = tk.StringVar(value="Scans: 0")
        ttk.Label(sb, textvariable=self.v_scans, width=14).pack(side="left")
        self.v_temp = tk.StringVar(value="Detector: -10.0 °C")
        ttk.Label(sb, textvariable=self.v_temp, width=20).pack(side="left")
        self.prog = ttk.Progressbar(sb, length=180, maximum=100)
        self.prog.pack(side="right", padx=4)
        ttk.Label(sb, text="Scan progress:").pack(side="right")

    # ---------- actions ----------
    def log(self, msg):
        self.logbox.insert("end", time.strftime("%H:%M:%S  ") + msg)
        self.logbox.see("end")

    def apply_it(self):
        try:
            v = float(self.v_it.get())
        except ValueError:
            messagebox.showerror("Invalid Parameter", f"'{self.v_it.get()}' is not a valid number.")
            self.v_it.set(f"{self.it_ms:g}")
            return False
        if not 1 <= v <= 10000:
            messagebox.showerror("Invalid Parameter", "Integration time must be between 1 and 10000 ms.")
            self.v_it.set(f"{self.it_ms:g}")
            return False
        self.it_ms = v
        self.log(f"Integration time set to {v:g} ms")
        self.v_status.set(f"Integration time = {v:g} ms")
        return True

    def _int(self, var, lo, hi, default):
        try:
            return max(lo, min(hi, int(float(var.get()))))
        except ValueError:
            var.set(str(default))
            return default

    def apply_range(self):
        try:
            a, b = float(self.v_wl0.get()), float(self.v_wl1.get())
        except ValueError:
            messagebox.showerror("Invalid Parameter", "Wavelength range must be numbers.")
            return
        if not (WL0 <= a < b <= WL1):
            messagebox.showwarning("Out of Range", f"Display range must satisfy {WL0:.0f} ≤ start < end ≤ {WL1:.0f} nm.")
            return
        self.plot.xr = (a, b)
        self.redraw()

    def start(self, continuous):
        if not self.connected:
            messagebox.showerror("Device Error", "No spectrometer connected.\nUse File > Connect Device.")
            return
        if self.v_mode.get() != "Scope (counts)" and self.ref is None:
            messagebox.showerror("Reference Missing", "Store a reference spectrum before measuring "
                                                      "absorbance or transmittance.")
            return
        self.running = True
        self.continuous = continuous
        self.scan_t0 = time.time()
        self.led_acq.set(True)
        self.v_status.set("Acquiring (continuous)..." if continuous else "Acquiring (single)...")
        self.log("Acquisition started" + (" (continuous)" if continuous else " (single)"))

    def stop(self):
        if self.running:
            self.log("Acquisition stopped")
        self.running = False
        self.led_acq.set(False)
        self.prog["value"] = 0
        self.v_status.set("Stopped")

    def store_dark(self):
        if not self.connected:
            messagebox.showerror("Device Error", "No spectrometer connected.")
            return
        self.dark = self.measure(dark=True)
        self.log("Dark spectrum stored")
        messagebox.showinfo("Dark Spectrum", "Dark spectrum stored.")

    def store_ref(self):
        if not self.connected:
            messagebox.showerror("Device Error", "No spectrometer connected.")
            return
        if self.v_src.get() == "Off" or not self.lamp_ok:
            if not messagebox.askyesno("Store Reference", "The light source is off.\n"
                                                          "Store this (dark) spectrum as reference anyway?"):
                return
        self.ref = self.measure(sample=False)
        self.log("Reference spectrum stored")
        messagebox.showinfo("Reference Spectrum", "Reference spectrum stored.")

    def clear_dr(self):
        self.dark = None
        self.ref = None
        self.v_dark.set(False)
        self.log("Dark and reference cleared")

    def dark_toggled(self):
        if self.v_dark.get() and self.dark is None:
            messagebox.showwarning("No Dark Spectrum", "No dark spectrum has been stored.\n"
                                                       "Acquisition > Store Dark Spectrum first.")
            self.v_dark.set(False)

    def mode_changed(self):
        if self.v_mode.get() != "Scope (counts)" and self.ref is None:
            messagebox.showwarning("Reference Missing", "This mode needs a reference spectrum.\n"
                                                        "Switching back to Scope mode.")
            self.v_mode.set("Scope (counts)")
        self.plot.ylabel = {"Scope (counts)": "Intensity (counts)", "Absorbance (AU)": "Absorbance (AU)",
                            "Transmittance (%)": "Transmittance (%)"}[self.v_mode.get()]
        self.log("Mode: " + self.v_mode.get())
        self.redraw()

    def connect(self):
        if self.connected:
            messagebox.showinfo("Connect", "Device already connected.")
            return
        self.connected = True
        self.led_con.set(True)
        self.v_status.set("Device connected")
        self.log("Device SL3000-USB connected.")

    def disconnect(self):
        self.stop()
        self.connected = False
        self.led_con.set(False)
        self.v_status.set("Device disconnected")
        self.log("Device disconnected")

    def sim_lamp(self):
        self.lamp_ok = not self.lamp_ok
        self.led_lamp.set(self.lamp_ok)
        if not self.lamp_ok:
            self.log("WARNING: lamp failure")
            messagebox.showwarning("Lamp Warning", "Light source failure detected.\nCheck the lamp power supply.")
        else:
            self.log("Lamp restored")

    def sim_sat(self):
        self.force_sat = not self.force_sat
        self.log("Force saturation " + ("ON" if self.force_sat else "OFF"))

    def sim_usb(self):
        self.stop()
        self.connected = False
        self.led_con.set(False, color="#ff2a2a")
        self.v_status.set("ERROR: USB communication lost")
        self.log("ERROR 0x1F: USB device not responding")
        messagebox.showerror("Communication Error", "Error 0x1F: USB device not responding.\n"
                                                    "Acquisition aborted. Reconnect the device.")

    def settings_dialog(self):
        d = tk.Toplevel(self.root)
        d.title("Device Settings")
        d.transient(self.root)
        d.resizable(False, False)
        fr = ttk.Frame(d, padding=12)
        fr.pack()
        v_trig = tk.StringVar(value=self.trigger)
        v_temp = tk.StringVar(value=f"{self.det_temp:g}")
        v_nl = tk.BooleanVar(value=self.nonlin.get())
        ttk.Label(fr, text="Trigger mode:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Combobox(fr, textvariable=v_trig, state="readonly", width=18,
                     values=("Software", "External rising", "External falling")).grid(row=0, column=1, pady=3)
        ttk.Label(fr, text="Detector temperature (°C):").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(fr, textvariable=v_temp, width=10).grid(row=1, column=1, sticky="w", pady=3)
        ttk.Checkbutton(fr, text="Nonlinearity correction", variable=v_nl).grid(row=2, column=0, columnspan=2, sticky="w")

        def apply():
            try:
                t = float(v_temp.get())
            except ValueError:
                messagebox.showerror("Invalid Parameter", "Detector temperature must be a number.", parent=d)
                return False
            if not -20 <= t <= 25:
                messagebox.showerror("Invalid Parameter", "Detector temperature must be between -20 and 25 °C.",
                                     parent=d)
                return False
            self.det_temp = t
            self.trigger = v_trig.get()
            self.nonlin.set(v_nl.get())
            self.log(f"Settings: trigger={self.trigger}, detector={t:g} °C")
            return True

        bf = ttk.Frame(fr)
        bf.grid(row=3, column=0, columnspan=2, pady=(10, 0), sticky="e")
        ttk.Button(bf, text="OK", width=8, command=lambda: apply() and d.destroy()).pack(side="left", padx=3)
        ttk.Button(bf, text="Cancel", width=8, command=d.destroy).pack(side="left", padx=3)
        ttk.Button(bf, text="Apply", width=8, command=apply).pack(side="left", padx=3)
        d.grab_set()

    def save(self):
        if self.spec is None:
            messagebox.showwarning("Save Spectrum", "No spectrum to save. Acquire a spectrum first.")
            return
        fn = filedialog.asksaveasfilename(title="Save Spectrum", defaultextension=".csv",
                                          filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
                                          initialfile=time.strftime("spectrum_%Y%m%d_%H%M%S.csv"))
        if not fn:
            return
        try:
            with open(fn, "w", encoding="utf-8") as f:
                f.write(f"# {APP}, integration {self.it_ms:g} ms, mode {self.v_mode.get()}\n")
                f.write("wavelength_nm,value\n")
                for w, v in zip(WLS, self.spec):
                    f.write(f"{w:.3f},{v:.5g}\n")
        except OSError as ex:
            messagebox.showerror("Save Failed", str(ex))
            return
        self.log("Saved " + fn)
        messagebox.showinfo("Save Spectrum", "Spectrum saved:\n" + fn)

    # ---------- simulation ----------
    def measure(self, dark=False, sample=True):
        avg = self._int(self.v_avg, 1, 100, 1)
        lamp = LAMPS[self.v_src.get()] if (self.lamp_ok and not dark) else LAMPS["Off"]
        k = self.it_ms / 100 * 42000 * self.drift * (8 if self.force_sat else 1)
        base = self.base_level()
        out = []
        for i in range(N):
            sig = k * lamp[i] * (SAMPLE_T[i] if sample else 1.0)
            noise = math.sqrt(max(sig, 1) + 400) / math.sqrt(avg)
            out.append(min(FULL, max(0.0, base + sig + random.gauss(0, noise))))
        return out

    def base_level(self):
        return DARK_LEVEL + self.it_ms * 0.6 - (900 if self.v_edark.get() else 0)

    def finish_scan(self):
        raw = self.measure()
        sat = max(raw) >= FULL - 1
        self.led_sat.set(sat)
        if sat:
            self.v_status.set("WARNING: detector saturated - reduce integration time")
        b = self._int(self.v_box, 0, 20, 0)
        if b:
            c = [0.0]
            for v in raw:
                c.append(c[-1] + v)
            raw = [(c[min(N, i + b + 1)] - c[max(0, i - b)]) / (min(N, i + b + 1) - max(0, i - b)) for i in range(N)]
        mode = self.v_mode.get()
        if mode == "Scope (counts)":
            spec = [r - d for r, d in zip(raw, self.dark)] if (self.v_dark.get() and self.dark) else raw
        else:
            dk = self.dark or [self.base_level()] * N
            tr = [max(1e-4, (r - d)) / max(1.0, (rf - d)) for r, rf, d in zip(raw, self.ref, dk)]
            if mode.startswith("Absorbance"):
                spec = [max(-0.5, min(4.0, -math.log10(min(10.0, t)))) for t in tr]
            else:
                spec = [max(-10.0, min(150.0, 100 * t)) for t in tr]
        self.spec = spec
        self.scans += 1
        self.v_scans.set(f"Scans: {self.scans}")
        self.compute_results()
        self.redraw()

    def compute_results(self):
        s = self.spec
        lo, hi = self.plot.xr
        idx = [i for i in range(N) if lo <= WLS[i] <= hi]
        if not idx:
            return
        ip = max(idx, key=lambda i: s[i])
        pk = s[ip]
        base = min(s[i] for i in idx)
        half = base + (pk - base) / 2
        a = ip
        while a > idx[0] and s[a] > half:
            a -= 1
        b = ip
        while b < idx[-1] and s[b] > half:
            b += 1
        fwhm = WLS[b] - WLS[a]
        self.res["peak_wl"].set(f"{WLS[ip]:.2f}")
        self.res["peak_val"].set(f"{pk:.4g}" if not self.v_mode.get().startswith("Scope") else f"{pk:.0f}")
        self.res["fwhm"].set(f"{fwhm:.2f}")
        self.res["total"].set(f"{sum(s[i] for i in idx):.4g}")
        self.peak_i = ip

    def redraw(self):
        p = self.plot
        p.show_grid = self.v_grid.get()
        if self.spec is not None:
            p.set_series("spectrum", WLS, self.spec, color="#0050c8", width=1.2)
            if self.v_peak.get() and hasattr(self, "peak_i"):
                p.markers = [(WLS[self.peak_i], self.spec[self.peak_i], f"{WLS[self.peak_i]:.1f} nm")]
            else:
                p.markers = []
        mode = self.v_mode.get()
        if self.v_auto.get():
            p.yr = None
        else:
            p.yr = {"Scope (counts)": (0, 66000), "Absorbance (AU)": (-0.5, 4), "Transmittance (%)": (-10, 120)}[mode]
        p.redraw()

    def tick(self):
        self.drift = 1 + 0.03 * math.sin(time.time() / 23.0)
        self.det_temp_meas = self.det_temp + random.gauss(0, 0.05)
        self.v_temp.set(f"Detector: {self.det_temp_meas:.1f} °C")
        if self.running:
            dur = self.it_ms * self._int(self.v_avg, 1, 100, 1) / 1000.0
            el = time.time() - self.scan_t0
            self.prog["value"] = min(100, 100 * el / max(dur, 1e-3))
            if el >= max(dur, 0.12):
                self.finish_scan()
                if self.continuous:
                    self.scan_t0 = time.time()
                else:
                    self.running = False
                    self.led_acq.set(False)
                    self.v_status.set("Single acquisition complete")
        self.root.after(40, self.tick)


if __name__ == "__main__":
    init_dpi()
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("winnative")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
