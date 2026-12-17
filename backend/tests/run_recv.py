"""邮件命令流程（远程控制）测试，用本地的模拟 IMAP 服务器，不需要仪器窗口、不碰本机保存的邮箱密码。

流程A：开始 → 等待 60 秒 → 结束；流程B：开始 → 等待 3 秒 → 结束。
“邮件命令”流程：
  #10 SET T（数值） → 写寄存器 R → 回复邮件
  #20 STOP → 流程启停：停止（任意流程）
  #30 START A → 流程启停：启动 流程A
  #40 PAUSE → 暂停；#45 RESUME → 继续
  #50 SWITCH B → 停止 → 启动 流程B
  出错监控器 #90（流程触发）：触发 → 回复邮件（失败原因） → 结束（放弃这条命令）
打开远程控制前收件箱里已有一封「START A」（应忽略）。之后依次到：
  SET T 7.5（没有流程：直接执行）→ START A → START A（失败：A 在运行）+ PAUSE → SET T 3（暂停中照样执行）+ RESUME
  → SWITCH B（A 停止，B 启动并跑完）→ STOP（失败：没有流程在运行）
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from errmon_util import add_errmon  # noqa: E402
from fake_imap import FakeImap  # noqa: E402
from velo import mailer  # noqa: E402
from velo.engine import Engine  # noqa: E402

mailer.load_password = lambda which="smtp": "test"   # 不读本机保存的邮箱密码
SENT = []


def fake_send(st, to, subj, body, atts, done):   # 不真发邮件，记下来检查
    SENT.append((to, subj, body))
    done(None)


mailer.send_async = fake_send


def nd(name, data, ins, outs):
    return {"name": name, "data": data,
            "inputs": {f"input_{k + 1}": {"connections": c} for k, c in enumerate(ins)},
            "outputs": {f"output_{k + 1}": {"connections": c} for k, c in enumerate(outs)}}


def C(n, p="output_1"):
    return [{"node": str(n), "input": p}]


def O(n, p="input_1"):
    return [{"node": str(n), "output": p}]


def simple(sec):
    return add_errmon({"1": nd("start", {}, [], [O(2)]),
                       "2": nd("wait", {"mode": "固定时间", "sec": str(sec), "nin": "0"}, [C(1)], [O(3)]),
                       "3": nd("end", {}, [C(2)], [])})


srv = FakeImap()
srv.add("START A", "", "boss@example.invalid")
obj = lambda i, name, **p: {"id": i, "name": name, "props": {"名称": name, **p}}  # noqa: E731
recv = lambda i, cmd, body="忽略": obj(i, cmd, 方向="接收", 命令=cmd, 邮件正文=body)  # noqa: E731
inst = obj("o1", "仪器", 窗口={})
inst.update(page=[], command=[], input=[], output=[], error=[],
            notify=[recv("n1", "SET T", "数值"), recv("n2", "STOP"), recv("n3", "START A"), recv("n4", "PAUSE"),
                    recv("n5", "RESUME"), recv("n6", "SWITCH B")])
ctl = lambda act, flow, ins, outs: nd("flow_ctl", {"act": act, "flow": flow, "errmon": "90"}, ins, outs)  # noqa: E731
mail = {
    "10": nd("mail_recv", {"recv": "n1"}, [], [O(11), O(11, "input_2")]),
    "11": nd("reg_set", {"ref": "r1", "src": "连入的值"}, [C(10), C(10, "output_2")], [O(12)]),
    "12": nd("mail_reply", {"text": "已设温度 {数值}"}, [C(11)], [[]]),
    "20": nd("mail_recv", {"recv": "n2"}, [], [O(21)]),
    "21": ctl("停止", "", [C(20)], [[]]),
    "30": nd("mail_recv", {"recv": "n3"}, [], [O(31)]),
    "31": ctl("启动", "流程A", [C(30)], [[]]),
    "40": nd("mail_recv", {"recv": "n4"}, [], [O(41)]),
    "41": ctl("暂停", "", [C(40)], [[]]),
    "45": nd("mail_recv", {"recv": "n5"}, [], [O(46)]),
    "46": ctl("继续", "", [C(45)], [[]]),
    "50": nd("mail_recv", {"recv": "n6"}, [], [O(51)]),
    "51": ctl("停止", "流程A", [C(50)], [O(52)]),
    "52": ctl("启动", "流程B", [C(51)], [[]]),
    "90": nd("monitor", {"mtype": "报错", "trig": "流程触发", "max": "1000"}, [], [O(91), O(93)]),
    "91": nd("mail_reply", {"text": "命令「{命令}」失败：{原因}"}, [C(90)], [O(92)]),
    "92": nd("end", {}, [C(91)], []),
    "93": nd("monitor_end", {}, [C(90, "output_2")], []),
}
cfg = {"instruments": [inst], "registers": [{"id": "r1", "name": "R", "props": {"名称": "R", "初始值": "0"}}],
       "settings": {"smtp_host": "fake", "imap_host": "127.0.0.1", "imap_port": str(srv.port), "imap_enc": "无", "imap_same": "否", "imap_user": "tester",
                    "imap_every": "5", "imap_from": "boss@example.invalid; me@example.invalid"},
       "flow": {"drawflow": {"流程A": {"data": simple(60), "step_interval_s": 0.5},
                             "流程B": {"data": simple(3), "step_interval_s": 0.5},
                             "邮件命令": {"data": mail, "step_interval_s": 0.5}}}}

eng = Engine(None)
code = eng.remote_on(cfg)
srv.add("SET T", "99", "boss@example.invalid")  # 缺少控制码
srv.add("SET T", code + "\n98", "other@example.invalid")  # 未授权发件人
srv.add("SET T", code + "\n97", "Boss <BOSS@example.invalid>")  # 大小写不匹配
t0 = time.time()
plan = [(1, "SET T", "温度 7.5"), (6, "START A", ""), (12, "START A", ""), (12.2, "PAUSE", ""), (18, "SET T", "3"),
        (18.2, "RESUME", ""), (24, "SWITCH B", ""), (36, "STOP", "")]
for at, subj, body in plan:
    while time.time() - t0 < at:
        time.sleep(0.1)
    srv.add(subj, code + "\n" + body, "Boss <boss@example.invalid>")
    if subj == "SET T" and at > 10:
        st = eng.snapshot()
        print("  发 SET T 3 时状态：", st["status"], st["flow"])
while time.time() - t0 < 46:
    time.sleep(0.3)
s = eng.snapshot()
eng.remote_off()
for e in s["logs"]:
    print(f"{e['t']} [{e['level']}] {e['msg']}")
L = [e["msg"] for e in s["logs"]]
has = lambda t: sum(t in m for m in L)  # noqa: E731
checks = {
    "无控制码或地址不在名单内不能执行": has("寄存器「R」= 99") == has("寄存器「R」= 98") == 0 and has("已忽略") >= 1,
    "发件地址区分大小写": has("寄存器「R」= 97") == 0 and has("BOSS@example.invalid 不在允许的发件人里") == 1,
    "运行日志不含控制码": not any(code in line for line in L),
    "旧邮件忽略、只启动一次A": has("开始运行流程「流程A」") == 1,
    "R=7.5（没有流程时执行）": has("寄存器「R」= 7.5") == 1,
    "A 运行中再启动失败": has("一次只能运行一个流程") >= 1,
    "暂停": has("已暂停") >= 1,
    "暂停中 R=3": has("寄存器「R」= 3") == 1,
    "继续": has("继续运行") >= 1,
    "SWITCH：A 停止": has("邮件命令停止了流程") == 1,
    "SWITCH：B 启动并跑完": has("开始运行流程「流程B」") == 1 and has("流程运行结束") == 1,
    "没有流程时 STOP 失败": has("当前没有流程在运行") >= 1,
    "失败后放弃命令": has("出错后放弃") == 2,
    "回复 4 封，发给发件人": len(SENT) == 4 and all(t == ["boss@example.invalid"] for t, _, _ in SENT),
    "暂停中的回复带流程状态": any("已设温度 3" in b and "流程「流程A」已暂停" in b for _, _, b in SENT),
    "没有流程时的回复": any("失败：" in b and "当前没有流程在运行" in b for _, _, b in SENT),
    "远程控制一直开着": s["remote"]["on"],
}
for t, sj, b in SENT:
    print("---", sj, "\n" + b)
for k, v in checks.items():
    print(("PASS " if v else "FAIL ") + k)
ok = all(checks.values())
print("全部：", "通过" if ok else "失败")
srv.close()
sys.exit(0 if ok else 1)
