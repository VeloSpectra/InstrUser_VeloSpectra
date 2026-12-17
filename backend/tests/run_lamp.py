"""指示灯测试：模拟仪器的 State 灯（空闲灰 / 采集中绿 / 完成蓝）。

1. 直接读灯：空闲时应读出「空闲」；颜色列表里去掉灰色时应读出「其他」。
2. 流程：写入 20 → 点 Start → 等待「状态灯 等于 完成」→ 分支「状态灯 不等于 运行」→ 结束。

.venv\\Scripts\\python tests\\run_lamp.py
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

HERE = os.path.dirname(os.path.abspath(__file__))
GEOM = os.path.join(tempfile.gettempdir(), "velo_clicky_geom.json")
if os.path.exists(GEOM):
    os.remove(GEOM)
proc = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--geom", GEOM])
try:
    for _ in range(50):
        if os.path.exists(GEOM):
            break
        time.sleep(0.2)
    time.sleep(0.8)
    g = json.load(open(GEOM, encoding="utf-8"))
    w = window.find({"title": "Fake Clicky", "process": "python.exe"})
    img, rect, _ = capture.grab_window(w.hwnd, True)
    ox, oy = rect[0], rect[1]

    def rel(r, pad=0):
        return {"x": r[0] - ox - pad, "y": r[1] - oy - pad, "w": r[2] + 2 * pad, "h": r[3] + 2 * pad}

    def crop(r):
        return vision.encode_image(img[r["y"]:r["y"] + r["h"], r["x"]:r["x"] + r["w"]])

    def pos(label_r, box_r, shrink=-2):
        L, B = rel(label_r, 1), rel(box_r, shrink)
        return crop(L), {"dx": B["x"] - L["x"], "dy": B["y"] - L["y"], "w": B["w"], "h": B["h"],
                         "ref": {"x": L["x"], "y": L["y"], "W": img.shape[1], "H": img.shape[0]}}

    def obj(i, name, **props):
        return {"id": i, "name": name, "props": {"名称": name, **props}}

    colors = [{"label": "空闲", "color": "#9e9e9e"}, {"label": "运行", "color": "#2ecc40"}, {"label": "完成", "color": "#1f6fd1"}]
    l_lab, l_off = pos(g["labels"]["State"], g["lamp"], -8)   # 只框灯的内部
    t_lab, t_off = pos(g["labels"]["Set temperature:"], g["entry"])
    start_r = rel(g["start"])

    # ---- 1. 直接读灯
    from velo.vision import locate, read_lamp
    res = locate(img, vision.decode_image(l_lab), l_off)
    r1 = read_lamp(img, res["box_rect"], colors)
    r2 = read_lamp(img, res["box_rect"], colors[1:])
    print("空闲时读灯：", r1["text"], "；去掉灰色后：", r2["text"])
    ok1 = r1["value"] == "空闲" and r2["value"] == "其他"

    # ---- 2. 流程
    inst = obj("o1", "模拟仪器", 窗口=window.match_rule(w))
    inst.update(page=[obj("o2", "主页", 类型="主页", 特征图=vision.encode_image(img))],
                command=[obj("o3", "开始采集", 所在页面="o2", 按钮标签图_label=crop(start_r), 按钮标签图_rects={"crop": start_r})],
                input=[{**obj("o4", "预设温度", 所在页面="o2", 标签图=t_lab, 输入框位置_offset=t_off), "values": []}],
                output=[obj("o5", "状态灯", 所在页面="o2", 形式="指示灯", 标签图=l_lab, 框位置_offset=l_off, 采样方式="自动",
                            颜色列表=colors, **{"采样间隔(ms)": "300"})],
                error=[], notify=[])

    def node(name, data, outs):
        return {"name": name, "data": data, "inputs": {} if name == "start" else {"input_1": {"connections": []}},
                "outputs": {f"output_{k + 1}": {"connections": [{"node": str(t), "output": "input_1"}] if t else []}
                            for k, t in enumerate(outs)}}
    leaf = lambda cmp, v: {"logic": "且", "items": [{"ref": "o5", "cmp": cmp, "rhs": "预设值", "value": v}]}  # noqa: E731
    nodes = {"1": node("start", {}, [2]),
             "2": node("set_input", {"ref": "o4", "value": "20"}, [3, None]),
             "3": node("command", {"ref": "o3"}, [4, None]),
             "4": node("wait", {"mode": "输出满足条件", "cond": leaf("等于", "完成"), "max": "15"}, [5, None]),
             "5": node("branch", {"cond": leaf("不等于", "运行")}, [6, 7, None]),
             "6": node("end", {}, []), "7": node("stop", {}, [])}
    cfg = {"settings": {}, "instruments": [inst], "flow": {"drawflow": {"指示灯": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}}
    eng = Engine(None)
    eng.start(cfg, "指示灯")
    while eng.running:
        time.sleep(0.2)
    s = eng.snapshot()
    for e in s["logs"]:
        print(f"{e['t']} [{e['level']}] {e['msg']}")
    ok2 = s["status"] == "finished"
    print("结果：", "通过" if ok1 and ok2 else "失败")
finally:
    proc.terminate()
