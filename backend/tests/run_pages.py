"""页面导航测试（会动鼠标）：分页面的进入命令/退出命令、“跳转页面”框、“返回主页”框。

先分别以主页、分页面启动模拟仪器截取特征图和按钮，再从主页运行：
  跳转页面(设置页) → 返回主页 → 跳转页面(设置页) → 返回主页 → 跳转页面(设置页) → 跳转页面(设置页)
最后一次跳转时不在主页上（已在设置页），应失败并触发出错监控器（→ 停止流程）。
主页按钮“Settings”和分页面标题“SETTINGS”只差大小写，标签按文字识别区分大小写，不会把主页认成设置页。
期望页面切换记录：sub, main, sub, main, sub；流程被出错监控器停止。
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
T = tempfile.gettempdir()
geom, logf = os.path.join(T, "velo_pages_geom.json"), os.path.join(T, "velo_pages_log.txt")


def launch(page):
    for f in (geom, logf):
        if os.path.exists(f):
            os.remove(f)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_pages.py"), "--geom", geom, "--log", logf, "--page", page])
    for _ in range(50):
        if os.path.exists(geom):
            break
        time.sleep(0.2)
    time.sleep(0.6)
    w = window.find({"title": "Fake Pages", "process": "python.exe"})
    assert w, "没找到模拟仪器窗口"
    img, rect, _ = capture.grab_window(w.hwnd, True)
    return p, w, img, rect, json.load(open(geom))


def kill(p):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def cut(img, rect, r, pad=0):
    x, y = r[0] - rect[0] - pad, r[1] - rect[1] - pad
    rr = {"x": x, "y": y, "w": r[2] + 2 * pad, "h": r[3] + 2 * pad}
    return vision.encode_image(img[rr["y"]:rr["y"] + rr["h"], rr["x"]:rr["x"] + rr["w"]]), rr


p, w, img_s, rect_s, g_s = launch("sub")
sub_full = vision.encode_image(img_s)
sub_lab, sub_r = cut(img_s, rect_s, g_s["sub_title"], 1)
back_lab, back_r = cut(img_s, rect_s, g_s["back"])
kill(p)
time.sleep(0.5)
p, w, img_m, rect_m, g_m = launch("main")
try:
    main_full = vision.encode_image(img_m)
    main_lab, main_r = cut(img_m, rect_m, g_m["main_title"], 1)
    ent_lab, ent_r = cut(img_m, rect_m, g_m["enter"])

    def obj(i, name, **props):
        return {"id": i, "name": name, "props": {"名称": name, **props}}

    inst = obj("o1", "模拟仪器", 窗口=window.match_rule(w))
    inst.update(
        page=[obj("o2", "主页", 类型="主页", 特征图=main_full, 特征图_label=main_lab, 特征图_rects={"crop": main_r}),
              obj("o3", "设置页", 类型="分页面", 进入命令="o4", 退出命令="o5",
                  特征图=sub_full, 特征图_label=sub_lab, 特征图_rects={"crop": sub_r})],
        command=[obj("o4", "进入设置", 所在页面="o2", 按钮标签图_label=ent_lab, 按钮标签图_rects={"crop": ent_r}),
                 obj("o5", "返回", 所在页面="o3", 按钮标签图_label=back_lab, 按钮标签图_rects={"crop": back_r})],
        input=[], output=[], error=[])

    def nd(name, data, nxt):
        return {"name": name, "data": data, "inputs": {"input_1": {"connections": []}},
                "outputs": {"output_1": {"connections": [{"node": str(nxt), "output": "input_1"}] if nxt else []}}}
    nodes = {"1": nd("start", {}, 2), "2": nd("goto_page", {"ref": "o3"}, 3), "3": nd("go_home", {}, 4),
             "4": nd("goto_page", {"ref": "o3"}, 5), "5": nd("go_home", {"inst": "o1"}, 6), "6": nd("goto_page", {"ref": "o3"}, 7),
             "7": nd("goto_page", {"ref": "o3"}, 8), "8": nd("end", {}, None)}
    cfg = {"instruments": [inst], "settings": {}, "flow": {"drawflow": {"主流程": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}}
    eng = Engine(None)
    eng.start(cfg, "主流程")
    eng.thread.join(90)
    s = eng.snapshot()
    for e in s["logs"]:
        print(f"{e['t']} [{e['level']}] {e['msg']}")
    seq = open(logf).read().split() if os.path.exists(logf) else []
    ok = (s["status"] == "stopped" and seq == ["sub", "main", "sub", "main", "sub"]
          and any("当前不在主页" in e["msg"] for e in s["logs"]) and any("#990 触发" in e["msg"] or "触发监控器 #990" in e["msg"] for e in s["logs"]))
    print("页面切换：", seq)
    print("全部：", "通过" if ok else "失败", s["status"])
finally:
    kill(p)
sys.exit(0 if ok else 1)
