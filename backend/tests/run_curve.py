"""谱图读曲线 + 数据连线测试（模拟仪器 --plot：X 400–700 nm 固定，Y 轴随峰高自动缩放）。

1. 直接读曲线：OCR 读刻度，算峰值、峰位、半高宽，和真值比较；再用“手动填写范围”读一次。
2. 流程：循环 预设温度 5/15/30 → 写入 → Start → 等待图形稳定 → 分支（输出参数框的峰值 ≥ 1000）
   → 是：写寄存器 计数 = 计数 + 1（计算框）；最后寄存器 计数 应为 1（只有 30 → 峰值 1200）。
   另：设置输入参数用数据输入（峰位保留 0 位小数 → 549）写回输入框；通知带上数据。

.venv\\Scripts\\python tests\\run_curve.py
"""
import json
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
GEOM = os.path.join(tempfile.gettempdir(), "velo_clicky_geom.json")
if os.path.exists(GEOM):
    os.remove(GEOM)
proc = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--geom", GEOM, "--plot"])
ok = True
try:
    for _ in range(50):
        if os.path.exists(GEOM):
            break
        time.sleep(0.2)
    time.sleep(1)
    g = json.load(open(GEOM, encoding="utf-8"))
    w = window.find({"title": "Fake Clicky", "process": "python.exe"})
    img, rect, _ = capture.grab_window(w.hwnd, True)
    ox, oy = rect[0], rect[1]

    def rel(r, pad=0):
        return {"x": r[0] - ox - pad, "y": r[1] - oy - pad, "w": r[2] + 2 * pad, "h": r[3] + 2 * pad}

    def crop(r):
        return vision.encode_image(img[r["y"]:r["y"] + r["h"], r["x"]:r["x"] + r["w"]])

    L = rel(g["labels"]["Spectrum"], 1)
    off = lambda r: {"dx": r["x"] - L["x"], "dy": r["y"] - L["y"], "w": r["w"], "h": r["h"]}  # noqa: E731
    B = rel(g["plot"])
    obj = lambda i, name, **p: {"id": i, "name": name, "props": {"名称": name, **p}}  # noqa: E731
    graph = obj("o8", "光谱图", 所在页面="o2", 形式="谱图", 采样方式="流程", 标签图=crop(L),
                框位置_offset={**off(B), "ref": {"x": L["x"], "y": L["y"], "W": img.shape[1], "H": img.shape[0]}},
                框位置_ticks={"xt": off(rel(g["xt"])), "yt": off(rel(g["yt"]))},
                坐标轴="自动读取刻度", 曲线颜色="#2a7ae2", 曲线颜色容差="40",
                **{"采样间隔(ms)": "300", "稳定时间(秒)": "1.5"})
    inst = obj("o1", "模拟仪器", 窗口=window.match_rule(w))
    inst.update(page=[obj("o2", "主页", 类型="主页", 特征图=vision.encode_image(img))], command=[], input=[], output=[graph],
                error=[], notify=[])
    # 同一个谱图再建一个自动采样的输出参数，只用来等待图形稳定（自动采样不读数值）
    gauto = {"id": "o6", "name": "光谱图（稳定）", "props": {**graph["props"], "名称": "光谱图（稳定）", "采样方式": "自动"}}
    inst["output"] = [graph, gauto]
    ctx = Ctx({"instruments": [inst]})
    t = g["truth"]
    for mode in ("自动读取刻度", "手动填写范围"):
        graph["props"]["坐标轴"] = mode
        graph["props"].update({"X最小": "400", "X最大": "700", "Y最小": "0", "Y最大": str(t["ymax"])})
        t0 = time.perf_counter()
        c = ctx.read_curve(graph, inst)
        st = {q: vision.curve_stats(c["x"], c["y"], q) for q in ("峰值", "峰位", "半高宽")}
        good = (abs(st["峰值"] - t["peak"]) < 0.03 * t["ymax"] and abs(st["峰位"] - t["pos"]) < 3
                and abs(st["半高宽"] - t["fwhm"]) < 4)
        print(f"{mode}：{c['how']}，{len(c['x'])} 点，X {c['x'][0]:.1f}~{c['x'][-1]:.1f}；"
              f"峰值 {st['峰值']:.1f}（真值 {t['peak']:g}），峰位 {st['峰位']:.1f}（{t['pos']:g}），"
              f"半高宽 {st['半高宽']:.1f}（{t['fwhm']:.1f}）；{(time.perf_counter() - t0) * 1000:.0f} ms →", "通过" if good else "失败")
        ok &= good
    graph["props"]["坐标轴"] = "自动读取刻度"

    # ---- 2. 流程
    t_L, t_B = rel(g["labels"]["Set temperature:"], 1), rel(g["entry"], -2)
    start_r = rel(g["start"])
    inst["command"] = [obj("o3", "开始采集", 所在页面="o2", 按钮标签图_label=crop(start_r), 按钮标签图_rects={"crop": start_r})]
    inst["input"] = [{**obj("o4", "预设温度", 所在页面="o2", 标签图=crop(t_L),
                            输入框位置_offset={"dx": t_B["x"] - t_L["x"], "dy": t_B["y"] - t_L["y"], "w": t_B["w"], "h": t_B["h"],
                                          "ref": {"x": t_L["x"], "y": t_L["y"], "W": img.shape[1], "H": img.shape[0]}}),
                      "values": ["5", "15", "30"]}]
    inst["notify"] = [obj("o7", "结果通知")]

    def node(name, data, ins, outs, din=None):
        """ins: 执行入口个数 + 数据入口 [(源框, 源出口号)]；outs: 执行出口 + 数据出口（目标列表）"""
        n = {"name": name, "data": data, "inputs": {}, "outputs": {}}
        for k in range(ins):
            n["inputs"][f"input_{k + 1}"] = {"connections": []}
        for k, src in enumerate(din or []):
            n["inputs"][f"input_{ins + k + 1}"] = {"connections": [{"node": str(src[0]), "input": f"output_{src[1]}"}] if src else []}
        for k, t2 in enumerate(outs):
            n["outputs"][f"output_{k + 1}"] = {"connections": [{"node": str(t2), "output": "input_1"}] if t2 else []}
        return n
    # 数据框（没有执行入口/出口）：30 = 输出参数（谱图，三个接口：峰值/半高宽/峰位）；32 = 读寄存器；33 = 计算 计数+1；34 = 计算 峰位保留 B 位小数，B 来自 36 = 常数 0
    nodes = {
        "1": node("start", {}, 0, [2]),
        "2": node("loop", {"mode": "列表模式", "refs": ["o4"]}, 1, [3, 9]),
        "3": node("set_input", {"ref": "o4", "src": "当前循环的列表值"}, 1, [4, None], din=[None]),
        "4": node("command", {"ref": "o3"}, 1, [5, None]),
        "5": node("wait", {"mode": "图形稳定", "ref": "o6", "max": "30"}, 1, [6, None], din=[None, None]),
        # 分支：数据1 = 峰值（输出参数框 30）
        "6": node("branch", {"cond": {"logic": "且", "items": [{"ref": "@1", "cmp": "≥", "rhs": "预设值", "value": "1000"}]}},
                  1, [7, 2, None], din=[(30, 2), None]),
        "7": node("reg_set", {"ref": "r1", "src": "连入的值"}, 1, [8], din=[(33, 2)]),
        "8": node("notify", {"ref": "o7"}, 1, [2], din=[(30, 2), (30, 3)]),
        "9": node("set_input", {"ref": "o4", "src": "数据输入", "verify": True}, 1, [10, None], din=[(34, 2)]),
        "10": node("end", {}, 1, []),
        "30": node("read_output", {"ref": "o8", "qtys": ["峰值", "半高宽", "峰位"]}, 1, [None]),
        "32": node("reg_get", {"ref": "r1"}, 1, [None]),
        "33": node("calc", {"op": "加 A+B", "b": "1"}, 1, [None], din=[(32, 2), None]),
        "34": node("calc", {"op": "保留小数 A保留B位"}, 1, [None], din=[(30, 4), (36, 1)]),
        "36": node("const", {"value": "0"}, 0, []),
    }
    cfg = {"settings": {}, "instruments": [inst], "registers": [{"id": "r1", "name": "计数", "props": {"名称": "计数", "初始值": "0"}}],
           "flow": {"drawflow": {"数据": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}}
    json.dump(cfg, open(os.path.join(HERE, "curve_config.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    eng = Engine(None)
    eng.start(cfg, "数据")
    while eng.running:
        time.sleep(0.3)
    s = eng.snapshot()
    for e in s["logs"]:
        print(f"{e['t']} [{e['level']}] {e['msg']}")
    log = json.load(open(GEOM, encoding="utf-8"))["log"]
    regs = {r["name"]: r["value"] for r in s.get("registers", [])}
    good = s["status"] == "finished" and regs.get("计数") == 1 and ["set", "549"] in [list(x) for x in log]
    print("流程：", "通过" if good else "失败", s["status"], regs, log)
    ok &= good
finally:
    proc.terminate()
print("全部：", "通过" if ok else "失败")
