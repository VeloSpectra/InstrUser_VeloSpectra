"""监控器端到端测试（在可点击的模拟仪器上）。

流程：与 run_demo 相同的温度循环（20/25/30），另加两个监控器：
  监控器 A（普通监控，从“命令”框到“结束”框）：Notice 弹窗出现 → 点 OK → 监控结束；最大触发 2 次，
           第 3 次走“达到上限” → 通知 → 监控结束
  监控器 B（报错，整个流程）：弹窗含 Error → 通知 → 停止流程
第 1 轮：模拟仪器每次采集后弹 Notice。期望：点 OK 2 次，第 3 次走上限分支，流程正常结束。
第 2 轮：第 2 次采集后弹 Error。期望：第 1 次 Notice 点 OK，Error 触发报错监控，发通知后停止流程。

.venv\\Scripts\\python tests\\run_monitor.py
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


def launch(*args):
    if os.path.exists(GEOM):
        os.remove(GEOM)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--geom", GEOM, *args])
    for _ in range(50):
        if os.path.exists(GEOM):
            break
        time.sleep(0.2)
    time.sleep(0.8)
    return p


def geom():
    for _ in range(5):
        try:
            return json.load(open(GEOM, encoding="utf-8"))
        except (OSError, ValueError):
            time.sleep(0.1)


# ---------------------------------------------------------------- 标定：截主窗口和 Notice 弹窗
proc = launch("--show-notice")
try:
    g = geom()
    w = window.find({"title": "Fake Clicky", "process": "python.exe"})
    pops = window.popups(w)
    pop = next(p for p in pops if p["title"] == "Notice")
    pimg, prect, _ = capture.grab_window(pop["hwnd"], True)
    ok_r = {"x": g["pop"]["ok"][0] - prect[0], "y": g["pop"]["ok"][1] - prect[1], "w": g["pop"]["ok"][2], "h": g["pop"]["ok"][3]}
    win32 = __import__("win32gui")
    win32.PostMessage(pop["hwnd"], 0x10, 0, 0)   # 关掉标定用的弹窗
    time.sleep(0.5)
    img, rect, _ = capture.grab_window(w.hwnd, True)
    ox, oy = rect[0], rect[1]
finally:
    proc.terminate()
    time.sleep(0.5)


def rel(r, pad=0):
    return {"x": r[0] - ox - pad, "y": r[1] - oy - pad, "w": r[2] + 2 * pad, "h": r[3] + 2 * pad}


def crop(im, r):
    return vision.encode_image(im[r["y"]:r["y"] + r["h"], r["x"]:r["x"] + r["w"]])


def pos(label_r, box_r):
    L, B = rel(label_r, 1), rel(box_r, -2)
    return crop(img, L), {"dx": B["x"] - L["x"], "dy": B["y"] - L["y"], "w": B["w"], "h": B["h"],
                          "ref": {"x": L["x"], "y": L["y"], "W": img.shape[1], "H": img.shape[0]}}


def obj(i, name, **props):
    return {"id": i, "name": name, "props": {"名称": name, **props}}


title_r, start_r = rel(g["labels"]["Set temperature:"], 1), rel(g["start"])
t_lab, t_off = pos(g["labels"]["Set temperature:"], g["entry"])
s_lab, s_off = pos(g["labels"]["Signal:"], g["signal"])
c_lab, c_off = pos(g["labels"]["Spectrum"], g["canvas"])
inst = obj("o1", "模拟仪器", 窗口=window.match_rule(w))
inst.update(
    page=[obj("o2", "主页", 类型="主页", 特征图=vision.encode_image(img), 特征图_label=crop(img, title_r), 特征图_rects={"crop": title_r}),
          obj("o8", "完成提示", 类型="弹窗", 父页面="o2", 特征图=vision.encode_image(pimg))],
    command=[obj("o3", "开始采集", 所在页面="o2", 按钮标签图_label=crop(img, start_r), 按钮标签图_rects={"crop": start_r}),
             obj("o9", "确定", 所在页面="o8", 按钮标签图_label=crop(pimg, ok_r), 按钮标签图_rects={"crop": ok_r})],
    input=[{**obj("o4", "预设温度", 所在页面="o2", 标签图=t_lab, 输入框位置_offset=t_off), "values": ["20", "25", "30"]}],
    output=[obj("o5", "信号强度", 所在页面="o2", 形式="输出框", 标签图=s_lab, 框位置_offset=s_off, 采样方式="流程"),
            obj("o6", "光谱图", 所在页面="o2", 形式="谱图", 标签图=c_lab, 框位置_offset=c_off,
                **{"采样间隔(ms)": "300", "稳定时间(秒)": "1.5"})],
    error=[obj("o10", "报错弹窗", 触发类型="弹窗关键字", 关键字="Error, Failure")],
    notify=[obj("o7", "报错邮件")])


def node(name, data, outs):
    return {"name": name, "data": data, "html": "", "class": name, "typenode": False, "pos_x": 0, "pos_y": 0,
            "inputs": {} if name in ("start", "monitor") else {"input_1": {"connections": []}},
            "outputs": {f"output_{k + 1}": {"connections": [{"node": str(t), "output": "input_1"}] if t else []}
                        for k, t in enumerate(outs)}}


nodes = {
    "1": node("start", {}, [2]),
    "2": node("loop", {"mode": "列表模式", "refs": ["o4"]}, [3, 8]),
    "3": node("set_input", {"ref": "o4", "src": "当前循环的列表值"}, [4, None]),
    "4": node("command", {"ref": "o3"}, [5, None]),
    "5": node("wait", {"mode": "图形稳定", "ref": "o6", "max": "30"}, [6, None]),
    "6": node("branch", {"cond": {"logic": "且", "items": [{"ref": "o5", "cmp": "≥", "rhs": "预设值", "value": "1000"}]}}, [2, 7, None]),
    "7": node("notify", {"ref": "o7"}, [2]),
    "8": node("end", {}, []),
    # 监控器 A：Notice 出现 → 点 OK
    "10": node("monitor", {"mtype": "普通监控", "from": "4", "to": "8", "trig": "页面出现", "page": "o8", "max": "2"}, [11, 13]),
    "11": node("command", {"ref": "o9", "errmon": "errorFlow"}, [12, None]),
    "12": node("monitor_end", {}, []),
    "13": node("notify", {"ref": "o7"}, [12]),
    # 监控器 B：报错 → 通知 → 停止
    "20": node("monitor", {"mtype": "报错", "trig": "报错对象", "err": "o10"}, [21, 23]),
    "23": node("monitor_end", {}, []),
    "21": node("notify", {"ref": "o7"}, [22]),
    "22": node("stop", {}, []),
}
for k, n in nodes.items():
    n["id"] = int(k)
config = {"settings": {"retries": "2"}, "instruments": [inst],
          "flow": {"drawflow": {"监控测试": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}}
json.dump(config, open(os.path.join(HERE, "monitor_config.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def run(*args):
    proc = launch(*args)
    try:
        eng = Engine(os.path.join(HERE, "..", "logs"))
        eng.start(config, "监控测试")
        seen = 0
        while eng.running:
            time.sleep(0.3)
            s = eng.snapshot(seen)
            for e in s["logs"]:
                print(f"{e['t']} [{e['level']}] {e['msg']}")
            seen = s["seq"]
        for e in eng.snapshot(seen)["logs"]:
            print(f"{e['t']} [{e['level']}] {e['msg']}")
        time.sleep(0.5)
        return eng.snapshot(), geom()["log"]
    finally:
        proc.terminate()
        time.sleep(0.5)


print("====== 第 1 轮：每次采集后弹 Notice ======")
s, log = run("--notice")
oks = [v for k, v in log if k == "ok"]
r1 = s["status"] == "finished" and oks == ["notice", "notice"] and [m["count"] for m in s["monitors"]] == [3, 0, 0]
print("第 1 轮：", "通过" if r1 else "失败", s["status"], log, s["monitors"])

print("====== 第 2 轮：第 2 次采集后弹 Error ======")
s, log = run("--notice", "--error", "2")
starts = [k for k, v in log if k == "start"]
r2 = s["status"] == "stopped" and len(starts) == 2 and [m["count"] for m in s["monitors"]][1] == 1
print("第 2 轮：", "通过" if r2 else "失败", s["status"], log, s["monitors"])
