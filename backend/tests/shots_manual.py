"""为使用说明书截图：在独立窗口里打开界面（开发后台 8765/dev），载入监控测试配置，逐个界面截图。

先启动：.venv\\Scripts\\python main.py --token dev --no-browser
.venv\\Scripts\\python tests\\shots_manual.py
输出：docs/img/*.png
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from velo.dpi import set_dpi_aware  # noqa: E402

set_dpi_aware()
import cv2  # noqa: E402
import webview  # noqa: E402
import win32gui  # noqa: E402

from velo import capture  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "..", "docs", "img"))
os.makedirs(OUT, exist_ok=True)
TITLE = "InstrUser_VeloSpectra 截图"
cfg = json.load(open(os.path.join(HERE, "monitor_config.json"), encoding="utf-8"))
inst = cfg["instruments"][0]
inst["output"].append({"id": "o12", "name": "状态灯", "props": {
    "名称": "状态灯", "所在页面": "o2", "形式": "指示灯", "采样方式": "自动", "采样间隔(ms)": "300", "颜色容差": "25",
    "颜色列表": [{"label": "空闲", "color": "#9e9e9e"}, {"label": "运行", "color": "#2ecc40"}, {"label": "完成", "color": "#1f6fd1"}]}})
n = inst["notify"][0]
n["props"].update({"收件人": "lab@example.com", "邮件标题": "【{仪器名}】{触发来源}",
                   "正文模板": "时间 {触发时间}\n{循环序号}：{列表值}", "界面弹出提醒": "是", "防刷屏间隔(秒)": "60"})
n["outList"], n["shotList"] = ["o5"], ["o2", "o6"]
cfg["settings"].update({"smtp_host": "smtp.qq.com", "smtp_port": "465", "smtp_enc": "SSL", "smtp_user": "lab@example.com",
                        "smtp_from": "仪器电脑", "hotkey": "Ctrl+Q", "keywords": "Error, Failure", "retries": "3",
                        "threshold": "0.9", "hang_s": "30"})
POS = {1: [20, 170], 2: [220, 150], 3: [430, 30], 4: [640, 30], 5: [430, 210], 6: [640, 210], 7: [640, 350],
       8: [220, 350], 10: [20, 480], 11: [230, 480], 12: [440, 480], 13: [230, 590], 20: [20, 700], 21: [230, 700], 22: [440, 700],
       990: [440, 590], 991: [650, 590]}
for k, (x, y) in POS.items():
    nd = cfg["flow"]["drawflow"]["监控测试"]["data"][str(k)]
    nd["pos_x"], nd["pos_y"] = x, y


def shot(name, crop=None):
    time.sleep(0.8)
    h = win32gui.FindWindow(None, TITLE)
    img, _, _ = capture.grab_window(h, True)
    img = img[8:-8, 8:-8] if img.shape[0] > 100 else img   # 去掉窗口阴影边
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
      state.instruments = d.instruments; state.settings = {{...SETTINGS_DEFAULT, ...d.settings}}; pendingFlow = d.flow;
      setFileName("示例配置.json"); state.sel = {{}}; render();
    """)
    js("BACKEND.windows || loadWindows()")
    time.sleep(1)
    sel = lambda cat, oid=None: js(f"""state.sel.inst = "o1"; state.sel["lv2:o1"] = "{cat}";""" +  # noqa: E731
                                   (f"""state.sel["{cat}:o1"] = "{oid}";""" if oid else "") + "render(); window.scrollTo(0,0);")
    sel("info"); shot("01_仪器信息")
    sel("page", "o2"); shot("02_页面")
    sel("command", "o3"); shot("03_按钮命令")
    sel("input", "o4"); shot("04_输入参数")
    sel("output", "o5"); shot("05_输出参数")
    sel("output", "o6"); shot("06_谱图")
    sel("output", "o12"); shot("07_指示灯")
    sel("error", "o10"); shot("08_报错")
    sel("notify", "o7"); shot("09_通知")
    js("showView(document.querySelector('[data-view=setView]'))"); shot("10_全局设置")
    js("showView(document.querySelector('[data-view=flowView]'))")
    time.sleep(1.5)
    js("editor.zoom = 0.85; editor.zoom_refresh(); propsIdle && propsIdle();")
    shot("11_框图编辑器")
    js("showNodeProps(10)"); shot("12_监控器")
    js("showNodeProps(6)"); shot("13_分支条件")
    js("showNodeProps(3)"); shot("14_设置输入参数")
    # 运行一次（模拟仪器），完成后截运行面板
    js("RUN.sel = null; runStart(false)")
    t0 = time.time()
    while time.time() - t0 < 120:
        time.sleep(2)
        if js("RUN.status") in ("finished", "stopped", "error"):
            break
    time.sleep(1.5)
    shot("15_运行结果")
    win.destroy()


fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--notice"])
time.sleep(2)
try:
    w = webview.create_window(TITLE, "http://127.0.0.1:8765/?token=dev", width=1400, height=900, x=40, y=20)
    webview.start(steps, w, private_mode=True)
finally:
    fake.terminate()
