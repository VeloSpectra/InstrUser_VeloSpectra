"""说明书截图（数据连线、谱图读曲线、寄存器）：用 run_curve.py 写出的 curve_config.json 和带坐标轴的模拟仪器。

先启动：.venv\\Scripts\\python main.py --token dev --no-browser，并跑过一次 tests\\run_curve.py
.venv\\Scripts\\python tests\\shots_data.py
输出：docs/img/06_谱图.png、16_～20_*.png
"""
import base64
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from velo.dpi import set_dpi_aware  # noqa: E402

set_dpi_aware()
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import webview  # noqa: E402
import win32gui  # noqa: E402

from velo import capture  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "..", "docs", "img"))
TITLE = "InstrUser_VeloSpectra 截图"
cfg = json.load(open(os.path.join(HERE, "curve_config.json"), encoding="utf-8"))
inst = cfg["instruments"][0]
g = inst["output"][0]
p = g["props"]


def size(durl):
    a = np.frombuffer(base64.b64decode(durl.split(",", 1)[1]), np.uint8)
    im = cv2.imdecode(a, cv2.IMREAD_COLOR)
    return im.shape[1], im.shape[0]


# 框选的位置（界面上画框用）：由偏移换算
off, ref = p["框位置_offset"], p["框位置_offset"]["ref"]
lw, lh = size(p["标签图"])
rects = {"label": {"x": ref["x"], "y": ref["y"], "w": lw, "h": lh},
         "box": {"x": ref["x"] + off["dx"], "y": ref["y"] + off["dy"], "w": off["w"], "h": off["h"]}}
for k, t in p["框位置_ticks"].items():
    rects[k] = {"x": ref["x"] + t["dx"], "y": ref["y"] + t["dy"], "w": t["w"], "h": t["h"]}
page = cv2.imdecode(np.frombuffer(base64.b64decode(inst["page"][0]["props"]["特征图"].split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
for k, name in (("box", "值框图"), ("xt", "X刻度图"), ("yt", "Y刻度图")):
    r = rects[k]
    p[name] = "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", page[r["y"]:r["y"] + r["h"], r["x"]:r["x"] + r["w"]])[1]).decode()
p.update({"框位置_rects": rects, "框位置_mode": "yt", "X轴类型": "线性", "Y轴类型": "线性", "采样方式": "流程", "形式": "谱图"})
inst["notify"][0]["props"].update({"收件人": "lab@example.com", "邮件标题": "【{仪器名}】峰值超过 1000", "界面弹出提醒": "否"})
POS = {"1": (0, 200), "2": (170, 200), "3": (340, 30), "4": (540, 30), "5": (740, 30), "6": (740, 230), "7": (740, 440),
       "8": (520, 440), "9": (340, 290), "10": (340, 470), "30": (960, 30), "32": (1160, 560),
       "33": (960, 560), "34": (130, 400), "36": (130, 480), "990": (130, 560), "991": (340, 600)}
for k, nd in cfg["flow"]["drawflow"]["数据"]["data"].items():
    nd.update({"id": int(k), "class": nd["name"], "typenode": False, "pos_x": POS[k][0], "pos_y": POS[k][1]})


def shot(name, crop=None):
    time.sleep(0.8)
    h = win32gui.FindWindow(None, TITLE)
    img, _, _ = capture.grab_window(h, True)
    img = img[8:-8, 8:-8] if img.shape[0] > 100 else img
    if crop:
        img = img[crop[1]:crop[3], crop[0]:crop[2]]
    cv2.imencode(".png", img)[1].tofile(os.path.join(OUT, name + ".png"))
    print("saved", name, img.shape)


def steps(win):
    js = win.evaluate_js
    time.sleep(3)
    js("window.confirm = () => true; window.alert = m => console.log(m);")
    js(f"""
      const d = {json.dumps(cfg, ensure_ascii=False)};
      state.instruments = d.instruments;
      const ns = d.flow.drawflow["数据"].data;
      for (const n of Object.values(ns)) {{ const T = NODE_TYPES[n.name];
        for (let k = 1; k <= T.ins + dinOf(n).length; k++) n.inputs["input_" + k] ??= {{ connections: [] }};
        for (let k = 1; k <= T.outs.length + doutOf(n).length; k++) n.outputs["output_" + k] ??= {{ connections: [] }}; }}
      for (const n of Object.values(ns)) {{
        for (const [oc, o] of Object.entries(n.outputs)) for (const c of o.connections) {{
          const t = ns[c.node].inputs[c.output]; if (!t.connections.some(x => x.node == n.id && x.input === oc)) t.connections.push({{ node: String(n.id), input: oc }}); }}
        for (const [ic, i] of Object.entries(n.inputs)) for (const c of i.connections) {{
          const s2 = ns[c.node].outputs[c.input]; if (!s2.connections.some(x => x.node == n.id && x.output === ic)) s2.connections.push({{ node: String(n.id), output: ic }}); }}
      }}
      state.instruments = d.instruments; state.registers = d.registers; state.settings = {{...SETTINGS_DEFAULT, ...d.settings}};
      pendingFlow = d.flow; setFileName("示例配置_数据.json"); state.sel = {{}}; render();
    """)
    js("BACKEND.windows || loadWindows()")
    time.sleep(1)
    js("""state.sel.inst = "o1"; state.sel["lv2:o1"] = "output"; state.sel["output:o1"] = "o8"; render(); window.scrollTo(0, 0);""")
    shot("06_谱图")
    js("[...document.querySelectorAll('form.props label')].find(l => l.textContent === '框选结果').scrollIntoView()")
    shot("16_谱图读曲线设置")
    js("testObj('output', findObj('o8').o, state.instruments[0])")
    time.sleep(8)
    shot("17_曲线测试")
    js("[...document.body.children].at(-1).remove(); state.sel.inst = '__reg'; render(); window.scrollTo(0, 0);")
    shot("18_寄存器")
    js("showView(document.querySelector('[data-view=flowView]'))")
    time.sleep(1.5)
    js("editor.zoom = 0.68; editor.zoom_refresh(); editor.canvas_x = -85; editor.canvas_y = -70; editor.precanvas.style.transform = `translate(-85px, -70px) scale(0.68)`; propsIdle();")
    js("document.querySelector('#node-6').classList.add('selected'); showNodeProps(6)")
    shot("19_数据连线")
    js("document.querySelector('#node-6').classList.remove('selected'); document.querySelector('#node-30').classList.add('selected'); showNodeProps(30)")
    shot("20_输出参数框")
    js("document.querySelector('#node-30').classList.remove('selected'); RUN.sel = null; runStart(false)")
    t0 = time.time()
    while time.time() - t0 < 120:
        time.sleep(2)
        if js("RUN.status") in ("finished", "stopped", "error"):
            break
    time.sleep(1.5)
    shot("21_数据运行结果")
    win.destroy()


fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--plot"])
time.sleep(2)
try:
    w = webview.create_window(TITLE, "http://127.0.0.1:8765/?token=dev", width=1400, height=900, x=40, y=20)
    webview.start(steps, w, private_mode=True)
finally:
    fake.terminate()
