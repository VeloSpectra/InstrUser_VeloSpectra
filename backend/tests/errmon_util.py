"""测试用：给流程加一个“流程触发”的出错监控器（→ 停止流程），会出错的框都用它。"""
from velo.engine import FAILABLE  # noqa: E402


def add_errmon(nodes: dict) -> dict:
    nodes["990"] = {"name": "monitor", "data": {"mtype": "报错", "trig": "流程触发", "max": "1000"}, "inputs": {},
                    "outputs": {"output_1": {"connections": [{"node": "991", "output": "input_1"}]},
                                "output_2": {"connections": [{"node": "992", "output": "input_1"}]}}}
    nodes["992"] = {"name":"monitor_end", "data":{}, "outputs":{},
                    "inputs":{"input_1":{"connections":[{"node":"990","input":"output_2"}]}}}
    nodes["991"] = {"name": "stop", "data": {}, "inputs": {"input_1": {"connections": [{"node": "990", "input": "output_1"}]}},
                    "outputs": {}}
    for n in nodes.values():
        if n.get("name") in FAILABLE:
            n.setdefault("data", {}).setdefault("errmon", "990")
    return nodes
