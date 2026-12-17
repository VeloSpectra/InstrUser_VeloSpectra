"""急停测试：经本机服务开始运行示例流程（需要 fake_clicky 已打开、后台以 --token dev 运行），
3 秒后模拟按下 Ctrl+Q，确认流程停止。"""
import json
import os
import time
import urllib.request

import win32api

HERE = os.path.dirname(os.path.abspath(__file__))
BASE, H = "http://127.0.0.1:8765", {"X-Token": "dev", "Content-Type": "application/json"}


def call(path, body=None):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None, H)
    return json.load(urllib.request.urlopen(req))


cfg = json.load(open(os.path.join(HERE, "demo_config.json"), encoding="utf-8"))
print(call("/api/run/start", {"config": cfg, "flow": "示例流程"})["status"])
time.sleep(3)
for vk in (0x11, 0x51):
    win32api.keybd_event(vk, 0, 0, 0)
for vk in (0x51, 0x11):
    win32api.keybd_event(vk, 0, 2, 0)
t0 = time.time()
while time.time() - t0 < 5:
    s = call("/api/run/state")
    if s["status"] != "running":
        break
    time.sleep(0.1)
print(s["status"], f"{time.time() - t0:.2f}s", [e["msg"] for e in s["logs"]][-3:])
