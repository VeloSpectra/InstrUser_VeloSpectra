"""自测：逐个启动 5 个模拟仪器，自动执行操作、检查结果、截图。弹窗被拦截记录（不会真的弹出）。

python selftest.py [输出截图目录]
"""
import importlib
import os
import sys
import time
import types
import tkinter as tk
from tkinter import messagebox

from PIL import ImageGrab

OUT = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] != "--lang" else "shots"
os.makedirs(OUT, exist_ok=True)
popups = []


def fake(kind, ret=None):
    def f(title, msg="", **kw):
        popups.append((kind, title, msg))
        return ret
    return f


for k in ("showinfo", "showwarning", "showerror"):
    setattr(messagebox, k, fake(k))
messagebox.askyesno = fake("askyesno", True)

import common  # noqa: E402
from common import tr, is_english
common.init_dpi()
results = []


def check(name, cond, info=""):
    results.append((name, bool(cond), info))
    print(("PASS " if cond else "FAIL ") + name + ("  " + str(info) if info else ""))


def speedup(mod, k):
    real = time.time
    t0 = real()
    mod.time = types.SimpleNamespace(time=lambda: t0 + (real() - t0) * k, strftime=time.strftime)


def run(modname, scenario, geometry="+20+20"):
    popups.clear()
    mod = importlib.import_module(modname)
    root = tk.Tk()
    root.geometry(geometry)
    app = mod.App(root)
    steps = list(scenario(mod, app))
    state = {"i": 0}

    def step():
        if state["i"] >= len(steps):
            root.update()
            x, y = root.winfo_rootx(), root.winfo_rooty()
            img = ImageGrab.grab(bbox=(x, y, x + root.winfo_width(), y + root.winfo_height()), all_screens=True)
            img.save(os.path.join(OUT, modname + ".png"))
            root.destroy()
            return
        delay, fn = steps[state["i"]]
        state["i"] += 1

        def do():
            try:
                fn()
            except Exception as ex:  # noqa
                check(f"{modname}: step {state['i']} raised", False, repr(ex))
            step()
        root.after(int(delay * 1000), do)

    root.after(500, step)
    root.mainloop()


def spectro(mod, a):
    yield 0.1, lambda: (a.v_it.set("99999"), a.apply_it())
    yield 0.1, lambda: check("spectro: bad integration time -> error popup", popups and popups[-1][0] == "showerror", popups[-1:])
    yield 0.1, lambda: (a.v_it.set("50"), a.apply_it())
    yield 0.1, lambda: a.store_ref()
    yield 0.1, lambda: a.start(True)
    yield 2.0, lambda: check("spectro: continuous scans", a.scans >= 5, f"scans={a.scans}")
    yield 0.1, lambda: check("spectro: peak result", a.res["peak_wl"].get() != "---", a.res["peak_wl"].get())
    yield 0.1, lambda: (a.v_mode.set(tr("吸光度 (AU)","Absorbance (AU)")), a.mode_changed())
    yield 1.0, lambda: check("spectro: absorbance peak near 520 nm", abs(float(a.res["peak_wl"].get()) - 520) < 25,
                             a.res["peak_wl"].get())
    yield 0.1, lambda: (a.v_mode.set(tr("计数模式 (counts)","Scope (counts)")), a.mode_changed(), a.v_src.set("Hg-Ar"))
    yield 1.0, lambda: check("spectro: Hg line 435.8 nm", abs(float(a.res["peak_wl"].get()) - 435.8) < 3, a.res["peak_wl"].get())
    yield 0.1, lambda: a.sim_sat()
    yield 1.0, lambda: check("spectro: saturation lamp", a.led_sat.state)
    yield 0.1, lambda: a.sim_sat()
    yield 1.0, lambda: None


def beam(mod, a):
    yield 0.1, lambda: a.start()
    yield 2.5, lambda: check("beam: frames", a.frames >= 5, f"{a.frames} frames, fps {a.rd['fps'].get()}")
    yield 0.1, lambda: check("beam: centroid", a.rd["cx"].get() != "---", (a.rd["cx"].get(), a.rd["dx"].get()))
    yield 0.1, lambda: (a.v_exp_in.set("999"), a.set_exp())
    yield 0.1, lambda: check("beam: exposure range error", popups and popups[-1][0] == "showerror")
    yield 0.1, lambda: a.sim_laser()
    yield 1.0, lambda: check("beam: spot lost", a.led_lost.state and any(p[1] == tr("光斑丢失", "Beam Lost") for p in popups))
    yield 0.1, lambda: a.sim_laser()
    yield 1.0, lambda: None


def motion(mod, a):
    for n in "XYZ":
        a.ax[n].pos = a.ax[n].target = 0.8
    a.speed.set(20)
    yield 0.1, lambda: [a.tgt[n].set(v) for n, v in zip("XYZ", ("1", "2", "0.5"))]
    yield 0.1, lambda: a.move()
    yield 0.1, lambda: check("motion: unhomed -> yes/no popup", popups and popups[-1][0] == "askyesno")
    yield 1.0, lambda: check("motion: all homed", all(x.homed for x in a.ax.values()))
    yield 0.1, lambda: [a.tgt[n].set(v) for n, v in zip("XYZ", ("1", "2", "0.5"))]
    yield 0.1, lambda: a.move()
    yield 1.0, lambda: check("motion: absolute move", [round(a.ax[n].pos, 4) for n in "XYZ"] == [1, 2, 0.5],
                             [a.ax[n].pos for n in "XYZ"])
    yield 0.1, lambda: (a.mode.set("rel"), a.mode_changed(), a.tgt["X"].set("0.5"), a.tgt["Z"].set("-0.25"))
    yield 0.1, lambda: a.move()
    yield 1.0, lambda: check("motion: relative move", [round(a.ax[n].pos, 4) for n in "XYZ"] == [1.5, 2, 0.25],
                             [a.ax[n].pos for n in "XYZ"])
    yield 0.1, lambda: (a.tgt["X"].set("500"), a.move())
    yield 0.1, lambda: check("motion: soft limit error", popups[-1][1] == tr("超出软限位", "Soft Limit Exceeded"), popups[-1][1])
    yield 0.1, lambda: (a.mode.set("abs"), a.mode_changed(), a.tgt["X"].set("40"), a.tgt["Y"].set("60"), a.move())
    yield 1.0, lambda: None


def cryo(mod, a):
    speedup(mod, 5)
    a.last = mod.time.time()
    yield 0.1, lambda: (a.v_sp.set("999"), a.set_sp())
    yield 0.1, lambda: check("cryo: setpoint out of range", popups and "E-03" in popups[-1][1])
    yield 0.1, lambda: (a.v_sp.set("40"), a.set_sp(), a.v_range.set(tr("高","High")), a.v_rate.set("20"), a.run())
    yield 8.0, lambda: check("cryo: heating ramp", a.T > 30, f"T={a.T:.2f}")
    yield 30.0, lambda: check("cryo: stable at 40", a.leds["stable"].state and abs(a.T - 40) < 0.1, f"T={a.T:.3f}")
    yield 0.1, lambda: (a.v_sp.set("-50"), a.set_sp())
    yield 6.0, lambda: None


def magnet(mod, a):
    speedup(mod, 5)
    a.last = mod.time.time()
    yield 0.1, lambda: (a.v_target.set("2000"), a.go())
    yield 0.1, lambda: check("magnet: out of range", popups and popups[-1][1] == tr("超出范围", "Out of Range"))
    yield 0.1, lambda: (a.v_target.set("300"), a.v_rate.set("50"), a.go())
    yield 0.5, lambda: check("magnet: ramping", a.state == "ramping" and 0 < a.B < 300, f"B={a.B:.2f}")
    yield 5.0, lambda: check("magnet: stable at 300", a.state == "idle" and abs(a.B - 300) < 0.05,
                             f"state={a.state} B={a.B:.3f}")
    yield 0.1, lambda: (a.v_target.set("-150"), a.go())
    yield 2.0, lambda: None


run("spectrometer", spectro)
run("beam_profiler", beam)
run("motion_stage", motion)
run("cryo_stage", cryo)
run("magnet", magnet)
bad = [r for r in results if not r[1]]
print(f"\n{len(results) - len(bad)}/{len(results)} passed")
sys.exit(1 if bad else 0)
