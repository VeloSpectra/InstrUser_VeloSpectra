"""数据框连进执行顺序时的测试（不需要仪器窗口）。

开始 → 写寄存器 R=5 → 读寄存器 #10（连在执行顺序里，此刻读到 5）→ 写寄存器 R=7
     → 计算 #11（连在执行顺序里：#10 + 100）→ 写寄存器 S ← #11 → 写寄存器 T ← #12（没连执行入口的读寄存器，用到时才读：7）→ 结束
期望：S = 105（#10 记住的是执行时的 5，不是现在的 7），T = 7。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from errmon_util import add_errmon  # noqa: E402
from velo.engine import Engine  # noqa: E402


def nd(name, data, ins, outs):
    return {"name": name, "data": data,
            "inputs": {f"input_{k + 1}": {"connections": c} for k, c in enumerate(ins)},
            "outputs": {f"output_{k + 1}": {"connections": c} for k, c in enumerate(outs)}}


def C(n, p="output_1"):
    return [{"node": str(n), "input": p}]


def O(n, p="input_1"):
    return [{"node": str(n), "output": p}]


nodes = {
    "1": nd("start", {}, [], [O(2)]),
    "2": nd("reg_set", {"ref": "r1", "src": "固定值", "value": "5"}, [C(1), []], [O(10)]),
    "10": nd("reg_get", {"ref": "r1"}, [C(2)], [O(3), O(11, "input_2")]),
    "3": nd("reg_set", {"ref": "r1", "src": "固定值", "value": "7"}, [C(10), []], [O(11)]),
    "11": nd("calc", {"op": "加 A+B", "b": "100"}, [C(3), C(10, "output_2"), []], [O(4), O(4, "input_2")]),
    "4": nd("reg_set", {"ref": "r2", "src": "连入的值"}, [C(11), C(11, "output_2")], [O(5)]),
    "12": nd("reg_get", {"ref": "r1"}, [[]], [[], O(5, "input_2")]),
    "5": nd("reg_set", {"ref": "r3", "src": "连入的值"}, [C(4), C(12, "output_2")], [O(6)]),
    "6": nd("end", {}, [C(5)], []),
}
reg = lambda i, n: {"id": i, "name": n, "props": {"名称": n, "初始值": "0"}}  # noqa: E731
cfg = {"instruments": [], "registers": [reg("r1", "R"), reg("r2", "S"), reg("r3", "T")], "settings": {},
       "flow": {"drawflow": {"主流程": {"data": add_errmon(nodes), "step_interval_s": 0.5}}}}
eng = Engine(None)
eng.start(cfg, "主流程")
eng.thread.join(30)
s = eng.snapshot()
for e in s["logs"]:
    print(f"{e['t']} [{e['level']}] {e['msg']}")
regs = {r["name"]: r["value"] for r in s["registers"]}
ok = s["status"] == "finished" and regs.get("S") == 105 and regs.get("T") == 7
print("全部：", "通过" if ok else "失败", regs)
sys.exit(0 if ok else 1)
