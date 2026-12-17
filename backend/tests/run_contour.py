"""康托图读数测试（模拟仪器 fake_contour.py）。

几种情况各读一次，和真值比较：最大值 900 在 (62, 20)，平均值、指定点、超过 500 的面积（≈418）、质心。
1. JET + 色条，OCR 读坐标刻度和色条刻度；画灰色网格线
2. JET + 色条，色条刻度手填 0–1000，坐标轴手填
3. JET 预设色表（没有色条），手填 Z 0–1000
4. 灰度预设色表（黑低白高），手填 Z
5. 灰度 + 色条，OCR 读色条刻度
最后用流程跑一次：输出参数框（康托图：最大值处X、最大值）→ 写寄存器。

.venv\\Scripts\\python tests\\run_contour.py
"""
import json
import math
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from errmon_util import add_errmon  # noqa: E402
from velo.dpi import set_dpi_aware  # noqa: E402

set_dpi_aware()
from velo import capture, vision, window  # noqa: E402
from velo.engine import Engine  # noqa: E402
from velo.objects import Ctx  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
GEOM = os.path.join(tempfile.gettempdir(), "velo_contour_geom.json")
AREA = math.pi * 12 * 8 * 2 * math.log(2)   # Z ≥ 500 的椭圆面积
CASES = [
    ("JET + 色条，自动读刻度，有网格线", ["--cmap", "jet", "--colorbar", "--grid"],
     {"色表": "读取图中的色条", "色条刻度": "自动读取刻度", "坐标轴": "自动读取刻度"}),
    ("JET + 色条，手填范围", ["--cmap", "jet", "--colorbar"],
     {"色表": "读取图中的色条", "色条刻度": "手动填写范围", "坐标轴": "手动填写范围"}),
    ("JET 预设色表，没有色条", ["--cmap", "jet", "--grid"], {"色表": "JET", "坐标轴": "自动读取刻度"}),
    ("灰度预设色表，没有色条", ["--cmap", "gray"], {"色表": "灰度（黑低白高）", "坐标轴": "自动读取刻度"}),
    ("灰度 + 色条，自动读刻度", ["--cmap", "gray", "--colorbar"], {"色表": "读取图中的色条", "色条刻度": "自动读取刻度", "坐标轴": "自动读取刻度"}),
]
ok = True


def kill(p):   # venv 的 python.exe 会再起一个真正的 python 子进程，要连子进程一起结束
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def launch(args):
    if os.path.exists(GEOM):
        os.remove(GEOM)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_contour.py"), "--geom", GEOM, *args])
    for _ in range(50):
        if os.path.exists(GEOM):
            break
        time.sleep(0.2)
    time.sleep(0.8)
    return p, json.load(open(GEOM, encoding="utf-8"))


def setup(g, props):
    w = window.find({"title": "Fake Contour", "process": "python.exe"})
    img, rect, _ = capture.grab_window(w.hwnd, True)
    ox, oy = rect[0], rect[1]
    rel = lambda r, pad=0: {"x": r[0] - ox - pad, "y": r[1] - oy - pad, "w": r[2] + 2 * pad, "h": r[3] + 2 * pad}  # noqa: E731
    L = rel(g["label"], 1)
    off = lambda r: {"dx": r["x"] - L["x"], "dy": r["y"] - L["y"], "w": r["w"], "h": r["h"]}  # noqa: E731
    B = rel(g["plot"])
    obj = lambda i, name, **p: {"id": i, "name": name, "props": {"名称": name, **p}}  # noqa: E731
    o = obj("o6", "强度图", 所在页面="o2", 形式="康托图", 采样方式="流程",
            标签图=vision.encode_image(img[L["y"]:L["y"] + L["h"], L["x"]:L["x"] + L["w"]]),
            框位置_offset={**off(B), "ref": {"x": L["x"], "y": L["y"], "W": img.shape[1], "H": img.shape[0]}},
            框位置_ticks={k: off(rel(g[k])) for k in ("xt", "yt", "cb", "zt")},
            X最小="0", X最大="100", Y最小="0", Y最大="50", Z最小="0", Z最大="1000", 色表容差="30", **props)
    inst = obj("o1", "模拟仪器", 窗口=window.match_rule(w))
    inst.update(page=[obj("o2", "主页", 类型="主页", 特征图=vision.encode_image(img))], command=[], input=[], output=[o],
                error=[], notify=[])
    return o, inst


last = None
for title, args, props in CASES:
    p, g = launch(args)
    try:
        o, inst = setup(g, props)
        ctx = Ctx({"instruments": [inst]})
        t0 = time.perf_counter()
        c = ctx.read_contour(o, inst)
        ms = (time.perf_counter() - t0) * 1000
        st = lambda q, **k: vision.contour_stats(c["x"], c["y"], c["z"], q, **k)  # noqa: E731
        r = {"最大值": st("最大值"), "X": st("最大值处X"), "Y": st("最大值处Y"), "平均": st("平均值"),
             "点(62,20)": st("指定点的值", at=(62, 20)), "面积>500": st("超过阈值的面积", thr=500),
             "质心X": st("质心X"), "质心Y": st("质心Y")}
        t = g["truth"]
        good = (abs(r["最大值"] - 900) < 30 and abs(r["X"] - 62) < 2 and abs(r["Y"] - 20) < 2
                and abs(r["平均"] - t["mean"]) < 25 and abs(r["点(62,20)"] - 900) < 35
                and abs(r["面积>500"] - AREA) < 0.08 * AREA and abs(r["质心X"] - 62) < 2 and abs(r["质心Y"] - 20) < 2.5)
        print(f"{title}：{c['how']}；" + "，".join(f"{k} {v:.1f}" for k, v in r.items())
              + f"（真值 900 / 62 / 20，平均 {t['mean']:.1f}，面积 {AREA:.0f}）；{ms:.0f} ms →", "通过" if good else "失败")
        ok &= good
        last = (args, props)
    finally:
        kill(p)

# ---- 流程：输出参数框（康托图，两个接口）→ 写寄存器
p, g = launch(CASES[0][1])
try:
    o, inst = setup(g, CASES[0][2])
    cfg = {"settings": {}, "instruments": [inst], "registers": [{"id": "r1", "name": "峰X", "props": {"名称": "峰X", "初始值": "0"}},
                                                {"id": "r2", "name": "峰高", "props": {"名称": "峰高", "初始值": "0"}}]}

    def node(name, data, ins, outs, din=None):
        n = {"name": name, "data": data, "inputs": {}, "outputs": {}}
        for k in range(ins):
            n["inputs"][f"input_{k + 1}"] = {"connections": []}
        for k, src in enumerate(din or []):
            n["inputs"][f"input_{ins + k + 1}"] = {"connections": [{"node": str(src[0]), "input": f"output_{src[1]}"}]}
        for k, t2 in enumerate(outs):
            n["outputs"][f"output_{k + 1}"] = {"connections": [{"node": str(t2), "output": "input_1"}] if t2 else []}
        return n
    nodes = {"1": node("start", {}, 0, [2]),
             "2": node("reg_set", {"ref": "r1", "src": "连入的值"}, 1, [3], din=[(10, 2)]),
             "3": node("reg_set", {"ref": "r2", "src": "连入的值"}, 1, [4], din=[(10, 3)]),
             "4": node("end", {}, 1, []),
             "10": node("read_output", {"ref": "o6", "qtys": ["最大值处X", "最大值"]}, 1, [None])}
    cfg["flow"] = {"drawflow": {"康托": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}
    json.dump(cfg, open(os.path.join(HERE, "contour_config.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    eng = Engine(None)
    eng.start(cfg, "康托")
    while eng.running:
        time.sleep(0.3)
    sn = eng.snapshot()
    for e in sn["logs"]:
        print(f"  {e['t']} [{e['level']}] {e['msg']}")
    regs = {r["name"]: r["value"] for r in sn.get("registers", [])}
    good = sn["status"] == "finished" and abs(float(regs.get("峰X", 0)) - 62) < 2 and abs(float(regs.get("峰高", 0)) - 900) < 30
    print("流程：", "通过" if good else "失败", sn["status"], regs)
    ok &= good
finally:
    kill(p)

print("全部：", "通过" if ok else "失败")
sys.exit(0 if ok else 1)
