"""出错监控器（流程触发）测试，不需要仪器窗口。

流程：开始 → 等待（数据1 ≥ 1，最长 1 秒；数据1 = 计算框 0+0，永远不满足 → 超时）→ 结束。
等待框的出错监控器 #50（流程触发，最多 2 次）：触发 → 写寄存器 次数 = 次数 + 1 → 监控结束（回到主流程，重新执行等待框）；
达到上限 → 停止流程。期望：触发 2 次后第 3 次走“达到上限”，流程停止，寄存器 次数 = 2。
另外检查：等待框出错处理字段为空时，流程不能开始。
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from velo.engine import Engine  # noqa: E402


def nd(name, data, ins, outs):
    return {"name": name, "data": data,
            "inputs": {f"input_{k + 1}": {"connections": c} for k, c in enumerate(ins)},
            "outputs": {f"output_{k + 1}": {"connections": c} for k, c in enumerate(outs)}}


def C(n, p):
    return [{"node": str(n), "input": p}]


def O(n, p):
    return [{"node": str(n), "output": p}]


def config(errmon="50"):
    nodes = {
        "1": nd("start", {}, [], [O(2, "input_1")]),
        "2": nd("wait", {"mode": "输出满足条件", "max": "1", "errmon": errmon,
                         "cond": {"logic": "且", "items": [{"ref": "@1", "cmp": "≥", "rhs": "预设值", "value": "1"}]}},
                [C(1, "output_1"), C(3, "output_2"), []], [O(4, "input_1")]),
        "3": nd("calc", {"op": "加 A+B", "a": "0", "b": "0"}, [[], [], []], [[], O(2, "input_2")]),
        "4": nd("end", {}, [C(2, "output_1")], []),
        "50": nd("monitor", {"mtype": "报错", "trig": "流程触发", "max": "2"}, [], [O(51, "input_1"), O(54, "input_1")]),
        "51": nd("reg_set", {"ref": "r1"}, [C(50, "output_1"), C(52, "output_2")], [O(53, "input_1")]),
        "52": nd("calc", {"op": "加 A+B", "b": "1"}, [[], C(55, "output_2"), []], [[], O(51, "input_2")]),
        "55": nd("reg_get", {"ref": "r1"}, [[]], [[], O(52, "input_2")]),
        "53": nd("monitor_end", {}, [C(51, "output_1")], []),
        "54": nd("stop", {}, [C(50, "output_2")], []),
    }
    return {"instruments": [], "settings": {},
            "registers": [{"id": "r1", "name": "次数", "props": {"名称": "次数", "初始值": "0"}}],
            "flow": {"drawflow": {"F": {"data": nodes, "step_interval_s": 0.5}}}}


e = Engine()
e.start(config(), "F")
while e.running:
    time.sleep(0.1)
s = e.snapshot()
for x in s["logs"]:
    print(f"{x['t']} [{x['level']}] {x['msg']}")
ok1 = s["status"] == "stopped" and e.regs["r1"] == 2.0
print("触发与重试：", "通过" if ok1 else "失败", s["status"], e.regs)

try:
    Engine().start(config(errmon=""), "F")
    ok2 = False
    print("未配置出错监控器：失败（流程开始了）")
except RuntimeError as ex:
    ok2 = "没有选择出错处理" in str(ex)
    print("未配置出错监控器：", "通过" if ok2 else "失败", ex)
print("全部：", "通过" if ok1 and ok2 else "失败")
