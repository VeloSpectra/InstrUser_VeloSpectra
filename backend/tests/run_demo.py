"""执行引擎端到端测试：打开可点击的模拟仪器，自动生成配置（截图 + 标签 + 偏移），跑需求文档 8.5 的示例流程。

示例流程：遍历预设温度 20/25/30 → 写入温度 → 点 Start → 等光图形稳定 → 信号 ≥ 1000？
  是 → 下一个温度；否 → 通知 → 下一个温度；列表完成 → 结束
模拟仪器的信号 = 温度 × 40，所以 20 度时信号 800 应走“否”并发通知，25、30 度走“是”。

生成的配置另存为 tests/demo_config.json，可以在界面里“打开”它，在框图编辑器里点运行。

.venv\\Scripts\\python tests\\run_demo.py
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
geom_file = os.path.join(tempfile.gettempdir(), "velo_clicky_geom.json")
if os.path.exists(geom_file):
    os.remove(geom_file)
proc = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--geom", geom_file])
try:
    for _ in range(50):
        if os.path.exists(geom_file):
            break
        time.sleep(0.2)
    time.sleep(0.5)
    g = json.load(open(geom_file, encoding="utf-8"))
    w = window.find({"title": "Fake Clicky", "process": "python.exe"})
    assert w and w.title == "Fake Clicky", "没找到模拟仪器窗口"
    img, rect, _ = capture.grab_window(w.hwnd, True)
    ox, oy = rect[0], rect[1]

    def rel(r, pad=0):
        return {"x": r[0] - ox - pad, "y": r[1] - oy - pad, "w": r[2] + 2 * pad, "h": r[3] + 2 * pad}

    def crop(r):
        return vision.encode_image(img[r["y"]:r["y"] + r["h"], r["x"]:r["x"] + r["w"]])

    def pos(label_r, box_r):
        L, B = rel(label_r, 1), rel(box_r, -2)
        off = {"dx": B["x"] - L["x"], "dy": B["y"] - L["y"], "w": B["w"], "h": B["h"],
               "ref": {"x": L["x"], "y": L["y"], "W": img.shape[1], "H": img.shape[0]}}
        return crop(L), off

    full = vision.encode_image(img)
    title_r = rel(g["labels"]["Set temperature:"], 1)
    start_r = rel(g["start"], 0)
    t_lab, t_off = pos(g["labels"]["Set temperature:"], g["entry"])
    s_lab, s_off = pos(g["labels"]["Signal:"], g["signal"])
    c_lab, c_off = pos(g["labels"]["Spectrum"], g["canvas"])

    def obj(i, name, **props):
        return {"id": i, "name": name, "props": {"名称": name, **props}}

    win = window.match_rule(w)
    inst = obj("o1", "模拟仪器", 窗口=win)
    inst.update(
        page=[obj("o2", "主页", 类型="主页", 特征图=full, 特征图_label=crop(title_r), 特征图_rects={"crop": title_r})],
        command=[obj("o3", "开始采集", 所在页面="o2", 按钮标签图_label=crop(start_r), 按钮标签图_rects={"crop": start_r})],
        input=[{**obj("o4", "预设温度", 所在页面="o2", 标签图=t_lab, 输入框位置_offset=t_off, 数据类型="数字", 确认方式="回车"),
                "values": ["20", "25", "30"]}],
        output=[obj("o5", "信号强度", 所在页面="o2", 形式="输出框", 标签图=s_lab, 框位置_offset=s_off, 数据类型="数字", 采样方式="流程"),
                obj("o6", "光谱图", 所在页面="o2", 形式="谱图", 标签图=c_lab, 框位置_offset=c_off, 采样方式="自动",
                    **{"采样间隔(ms)": "300", "稳定时间(秒)": "1.5"})],
        error=[], notify=[obj("o7", "报错邮件")])

    def node(i, name, data, outs, x=0, y=0):
        return {"id": i, "name": name, "data": data, "class": name, "html": "", "typenode": False,
                "inputs": {} if name == "start" else {"input_1": {"connections": []}},
                "outputs": {f"output_{k + 1}": {"connections": [{"node": str(t), "output": "input_1"}] if t else []}
                            for k, t in enumerate(outs)}, "pos_x": x, "pos_y": y}

    nodes = {
        "1": node(1, "start", {}, [2]),
        "2": node(2, "loop", {"mode": "列表模式", "refs": ["o4"]}, [3, 8]),
        "3": node(3, "set_input", {"ref": "o4", "src": "当前循环的列表值", "verify": "--no-verify" not in sys.argv}, [4, None]),
        "4": node(4, "command", {"ref": "o3"}, [5, None]),
        "5": node(5, "wait", {"mode": "图形稳定", "ref": "o6", "max": "30"}, [6, None]),
        "6": node(6, "branch", {"cond": {"logic": "且", "items": [{"ref": "o5", "cmp": "≥", "rhs": "预设值", "value": "1000"}]}},
                  [2, 7, None]),
        "7": node(7, "notify", {"ref": "o7"}, [2]),
        "8": node(8, "end", {}, []),
    }
    for k, (x, y) in zip(nodes, [(10, 160), (190, 140), (380, 30), (570, 30), (760, 30), (760, 220), (570, 280), (380, 320)]):
        nodes[k]["pos_x"], nodes[k]["pos_y"] = x, y
    config = {"schema_version": 1, "settings": {"retries": "2", "hotkey": "Ctrl+Q"},
              "instruments": [inst], "flow": {"drawflow": {"示例流程": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}}
    json.dump(config, open(os.path.join(HERE, "demo_config.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    eng = Engine(os.path.join(HERE, "..", "logs"))
    t0 = time.time()
    eng.start(config, "示例流程")
    seen = 0
    while eng.running:
        time.sleep(0.3)
        s = eng.snapshot(seen)
        for e in s["logs"]:
            print(f"{e['t']} [{e['level']}] {e['msg']}")
        seen = s["seq"]
    for e in eng.snapshot(seen)["logs"]:
        print(f"{e['t']} [{e['level']}] {e['msg']}")
    s = eng.snapshot()
    print("状态：", s["status"], s["error"] or "", f"用时 {time.time() - t0:.1f} 秒")
    time.sleep(0.7)
    log = json.load(open(geom_file, encoding="utf-8"))["log"]
    print("仪器收到的操作：", log)
    alerts = [e["msg"] for e in s["logs"] if e["level"] == "alert"]
    sets = [v for k, v in log if k == "set"]
    starts = [k for k, v in log if k == "start"]
    ok = s["status"] == "finished" and sets == ["20", "25", "30"] and len(starts) == 3 and len(alerts) == 1
    print("结果：", "通过" if ok else "失败", f"（写入 {sets}，点击 Start {len(starts)} 次，通知 {len(alerts)} 次）")
finally:
    proc.terminate()
