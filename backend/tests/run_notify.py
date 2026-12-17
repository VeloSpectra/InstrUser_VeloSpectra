"""通知邮件测试：本机起一个假的 SMTP 服务器收信，跑监控测试的第 2 轮（第 2 次采集后弹 Error）。

期望：
  第 1 轮循环的通知框发 1 封（含输出读数、截图列表 2 张）；
  报错监控器触发后的通知再发 1 封（另含触发时的窗口截图）；流程停止。
  防刷屏设为 600 秒时第 2 封被跳过。
另测：DPAPI 加密保存密码再读回；连不上服务器时给出原因。

.venv\\Scripts\\python tests\\run_notify.py
"""
import email
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from email import policy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from velo.dpi import set_dpi_aware  # noqa: E402

set_dpi_aware()
from velo import mailer  # noqa: E402
from velo.engine import Engine  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
GEOM = os.path.join(tempfile.gettempdir(), "velo_clicky_geom.json")
mailer._PASS = os.path.join(tempfile.gettempdir(), "velo_test_pass.bin")   # 不碰真正保存的密码
mailer._FILES = {"smtp": mailer._PASS, "imap": os.path.join(tempfile.gettempdir(), "velo_test_imap_pass.bin")}
mailer.clear_password()

# ---------------------------------------------------------------- 假 SMTP 服务器
INBOX = []


def smtp_server(sock):
    while True:
        c, _ = sock.accept()
        f = c.makefile("rb")
        w = lambda s: c.sendall((s + "\r\n").encode())  # noqa: E731
        w("220 fake")
        data = None
        while True:
            line = f.readline()
            if not line:
                break
            cmd = line.decode(errors="replace").strip().upper()
            if cmd.startswith(("EHLO", "HELO")):
                w("250 ok")
            elif cmd.startswith(("MAIL", "RCPT", "RSET", "NOOP")):
                w("250 ok")
            elif cmd == "DATA":
                w("354 go")
                buf = b""
                while True:
                    l2 = f.readline()
                    if l2 in (b".\r\n", b".\n", b""):
                        break
                    buf += l2[1:] if l2.startswith(b"..") else l2
                INBOX.append(email.message_from_bytes(buf, policy=policy.default))
                w("250 queued")
            elif cmd == "QUIT":
                w("221 bye")
                break
            else:
                w("502 no")
        c.close()


srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen(5)
PORT = srv.getsockname()[1]
threading.Thread(target=smtp_server, args=(srv,), daemon=True).start()
SET = {"smtp_host": "127.0.0.1", "smtp_port": str(PORT), "smtp_enc": "无", "smtp_user": "lab@example.com", "smtp_from": "仪器电脑"}

ok = True

# ---------------------------------------------------------------- 密码 / 测试邮件 / 连不上
mailer.save_password("授权码-abc123")
r = mailer.load_password() == "授权码-abc123" and open(mailer._PASS, "rb").read().find("abc123".encode()) < 0
print("DPAPI 保存密码：", "通过" if r else "失败")
ok &= r
mailer.clear_password()
mailer.send(SET, ["me@example.com"], "测试", "你好")
r = len(INBOX) == 1 and INBOX[0]["Subject"] == "测试" and "仪器电脑" in str(INBOX[0]["From"])
print("测试邮件：", "通过" if r else "失败")
ok &= r
INBOX.clear()
try:
    mailer.send({**SET, "smtp_port": "1"}, ["me@example.com"], "x", "y", timeout=3)
    r = False
except mailer.MailError as e:
    print("连不上时：", e)
    r = "连不上" in str(e)
ok &= r

# ---------------------------------------------------------------- 流程里的通知
cfg = json.load(open(os.path.join(HERE, "monitor_config.json"), encoding="utf-8"))
cfg["settings"].update(SET)
inst = cfg["instruments"][0]
n = inst["notify"][0]
n["props"].update({"收件人": "me@example.com; boss@example.com", "邮件标题": "【{仪器名}】{触发来源}",
                   "正文模板": "时间 {触发时间}\n{循环序号}：{列表值}", "防刷屏间隔(秒)": "0"})
n["outList"], n["shotList"] = ["o5"], ["o2", "o6"]
nodes = cfg["flow"]["drawflow"]["监控测试"]["data"]
nodes["10"]["data"]["max"] = "100"


def run(throttle):
    n["props"]["防刷屏间隔(秒)"] = throttle
    INBOX.clear()
    if os.path.exists(GEOM):
        os.remove(GEOM)
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_clicky.py"), "--geom", GEOM, "--notice", "--error", "2"])
    time.sleep(2.5)
    try:
        eng = Engine(None)
        eng.start(cfg, "监控测试")
        while eng.running:
            time.sleep(0.3)
        time.sleep(2)   # 等后台发信
        s = eng.snapshot()
        for e in s["logs"]:
            if "通知" in e["msg"] or "邮件" in e["msg"] or e["level"] in ("error", "warn"):
                print(f"  {e['t']} [{e['level']}] {e['msg']}")
        return s
    finally:
        p.terminate()
        time.sleep(0.5)


print("====== 防刷屏 0 秒 ======")
s = run("0")
for m in INBOX:
    atts = [a.get_filename() for a in m.iter_attachments()]
    body = m.get_body(("plain",)).get_content()
    print("--- 邮件：", m["Subject"], "→", m["To"], "附件", atts)
    print("   " + body.replace("\n", "\n   "))
r = (s["status"] == "stopped" and len(INBOX) == 2
     and "流程框 #7" in INBOX[0]["Subject"] and "信号强度" in INBOX[0].get_body(("plain",)).get_content()
     and len(list(INBOX[0].iter_attachments())) == 2
     and "监控器 #20" in INBOX[1]["Subject"] and any("触发时" in a.get_filename() for a in INBOX[1].iter_attachments()))
print("流程通知：", "通过" if r else "失败")
ok &= r

print("====== 防刷屏 600 秒 ======")
s = run("600")
r = len(INBOX) == 1 and any("防刷屏" in e["msg"] for e in s["logs"])
print("防刷屏：", "通过" if r else "失败", len(INBOX))
ok &= r
print("全部：", "通过" if ok else "失败")
