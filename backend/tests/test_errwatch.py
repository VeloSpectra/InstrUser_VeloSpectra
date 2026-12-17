"""报错检测的补充测试：内置 ❌ 图标判断（离线）+ 崩溃监控（关掉模拟仪器）。

.venv\\Scripts\\python tests\\test_errwatch.py
"""
import json
import os
import subprocess
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from velo.dpi import set_dpi_aware  # noqa: E402

from velo.engine import Engine  # noqa: E402
from velo.errwatch import red_x  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    set_dpi_aware()
    # ---- ❌ 图标：画一个 Windows 风格的红底白叉，放进灰色对话框
    dlg = np.full((140, 340, 3), 240, np.uint8)
    cv2.circle(dlg, (40, 50), 16, (40, 40, 220), -1)
    cv2.line(dlg, (33, 43), (47, 57), (255, 255, 255), 3)
    cv2.line(dlg, (47, 43), (33, 57), (255, 255, 255), 3)
    cv2.putText(dlg, "Something failed", (70, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1)
    plain = np.full((140, 340, 3), 240, np.uint8)
    cv2.putText(plain, "Acquisition complete", (40, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1)
    cv2.rectangle(plain, (120, 90), (200, 120), (40, 40, 220), -1)   # 红色按钮（长方形，不应误判）
    r1, r2 = red_x(dlg), red_x(plain)
    print("❌ 图标：有图标", r1, "；无图标", r2, "→", "通过" if r1 and not r2 else "失败")

    # ---- 崩溃：运行中关掉模拟仪器，报错监控器（崩溃）应触发通知，流程停止
    cfg = json.load(open(os.path.join(HERE, "monitor_config.json"), encoding="utf-8"))
    inst = cfg["instruments"][0]
    inst["error"] = [{"id": "o11", "name": "仪器崩溃", "props": {"名称": "仪器崩溃", "触发类型": "崩溃"}}]
    nodes = cfg["flow"]["drawflow"]["监控测试"]["data"]
    nodes["20"]["data"] = {"mtype": "报错", "trig": "报错对象", "err": "o11"}
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py")])
    time.sleep(2)
    eng = Engine(None)
    eng.start(cfg, "监控测试")
    time.sleep(6)
    proc.kill()
    while eng.running:
        time.sleep(0.2)
    s = eng.snapshot()
    for e in s["logs"][-6:]:
        print(f"{e['t']} [{e['level']}] {e['msg']}")
    crash = any("崩溃" in e["msg"] or "消失" in e["msg"] for e in s["logs"] if e["level"] == "alert")
    print("崩溃：", s["status"], "→", "通过" if crash and s["status"] in ("stopped", "error") else "失败")
    return 0 if r1 and not r2 and crash and s["status"] in ("stopped", "error") else 1


if __name__ == "__main__":
    sys.exit(main())
