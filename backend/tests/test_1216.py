"""Regression coverage for the 1.2.16 block interfaces. Hardware I/O is stubbed."""
from contextlib import ExitStack
from unittest.mock import patch
import unittest

from test_phase1 import config, engine, instrument, link, node
from test_1212 import reg
from test_1214 import simple
from velo import controls


def prepare(cfg):
    e = engine.Engine()
    e._prepare(cfg, "F", None, False)
    e.interval = 0
    return e


def nodes(cfg):
    return cfg["flow"]["drawflow"]["F"]["data"]


def numeric_target(kind, value):
    cfg = simple(kind, value)
    cfg["instruments"] = [instrument()]
    cfg["instruments"][0]["input"][0]["props"].update(默认值="25", 回读校验="是")
    ns = nodes(cfg)
    ns["2"] = node("set_input", 3, ref="v", src="数据输入", errmon="errorFlow")
    ns["2"]["inputs"]["input_2"] = link(4, 1)
    return cfg


class DeviceInput(unittest.TestCase):
    def capture(self, e, actual=None):
        with ExitStack() as stack:
            for name in ("goto_page", "check_target"):
                stack.enter_context(patch.object(e.ctx, name))
            stack.enter_context(patch.object(controls, "locate", return_value=(456, None, (0, 0), (0, 0, 20, 20), None)))
            iq = stack.enter_context(patch.object(controls, "inputq"))
            stack.enter_context(patch.object(controls, "read_once",
                                side_effect=lambda *a: actual if actual is not None else iq.type_text.call_args.args[1]))
            e._run_chain("1")
            return iq

    def test_numeric_send_and_readback(self):
        for text in ("1234567890.125", "0.0000001234567890123456", "42", "-123456.789012345"):
            e = prepare(numeric_target("数值", text))
            typed = self.capture(e).type_text.call_args.args[1]
            self.assertEqual(float(typed), float(text))
            self.assertEqual(typed, text)
            self.assertEqual(e.main_probes.points["2", "input_2"]["value"], float(text))

    def test_rounded_readback_fails(self):
        e = prepare(numeric_target("数值", "1234567890.125"))
        with self.assertRaisesRegex(engine.RunError, "回读"):
            self.capture(e, "1234567890")

    def test_numeric_target_rejects_blank_constant(self):
        for value in ("", "   ", "abc"):
            with self.assertRaisesRegex(RuntimeError, "不是有效数值"):
                prepare(numeric_target("文本", value))
        self.capture(prepare(numeric_target("文本", "2.75"))).type_text.assert_called_once_with(456, "2.75")

    def test_dynamic_empty_value_takes_error_exit_without_writing(self):
        cfg = numeric_target("文本", "")
        ns = nodes(cfg)
        ns["4"] = node("reg_get", ref="r", errmon="errorFlow")
        ns["2"]["inputs"]["input_2"] = link(4)
        ns["2"]["outputs"]["output_2"] = {"connections": [{"node":"5", "output":"input_1"}]}
        ns["5"] = node("end")
        e = prepare(cfg)
        with patch.object(e.ctx, "write_input") as send:
            e._run_chain("1")
            send.assert_not_called()
        self.assertEqual(e.node, "5")
        self.assertEqual(controls.numeric_text(cfg["instruments"][0]["input"][0], ""), "25")


class TableOutput(unittest.TestCase):
    def graph(self):
        cfg = simple("数值数组", [])
        ns = nodes(cfg)
        inst = instrument()
        inst["input"][0]["props"].update(数据类型="表格", 行数=2, 列数=2, 允许读取当前值="是")
        inst["output"] = [{"id":"o", "name":"回读", "props":{"回读来源":"v", "采样方式":"流程",
            "读取方式":"单次读取", "所在页面":"home", "标签图":"mock", "框位置_offset":{"w":20}}}]
        cfg["instruments"] = [inst]
        ns["4"] = node("read_output", ref="o", errmon="errorFlow")
        ns["5"] = node("table_op", op="提取行", fixed1=True, arg1="2", errmon="errorFlow")
        ns["5"]["inputs"]["input_2"] = link(4)
        ns["2"]["inputs"]["input_2"] = link(5)
        return cfg

    def test_table_readback_probe_and_row(self):
        cfg = self.graph()
        e = prepare(cfg)
        grid = [[1, 2], [3.25, -4]]
        with patch.object(controls, "read_once", return_value=grid) as read:
            e._run_chain("1")
            read.assert_called_once()
        self.assertEqual(e.regs["r"], grid[1])
        point = e.main_probes.points["4", "output_2"]
        self.assertEqual(point["shape"], [2, 2])
        self.assertEqual(point["value"], grid)

    def test_table_latched_transpose_statistics(self):
        cfg = self.graph()
        cfg["registers"] = [reg("r", "数值", 0)]
        ns = nodes(cfg)
        ns["1"] = node("start", 4)
        ns["4"] = node("read_output", 2, ref="o", errmon="errorFlow")
        ns["4"]["inputs"]["input_1"] = link(1, 1)
        ns["6"] = node("table_op", op="转置", errmon="errorFlow")
        ns["6"]["inputs"]["input_2"] = link(4)
        ns["5"]["inputs"]["input_2"] = link(6)
        ns["7"] = node("stats", op="平均值", errmon="errorFlow")
        ns["7"]["inputs"]["input_2"] = link(5)
        ns["2"]["inputs"]["input_2"] = link(7)
        e = prepare(cfg)
        with patch.object(controls, "read_once", return_value=[[1,2],[3,4]]) as read:
            e._run_chain("1")
            read.assert_called_once()
        self.assertEqual(e.regs["r"], 3)


class BooleanRegister(unittest.TestCase):
    def test_boolean_constant_compatibility(self):
        for kind, raw, expected in [("数值","0",False), ("数值","1",True), ("文本","关闭",False),
                                    ("布尔","开启",True), ("数值","2",None), ("文本","12",None)]:
            cfg = simple("布尔", "关闭")
            nodes(cfg)["4"]["data"].update(valueType=kind, value=raw)
            if expected is None:
                with self.assertRaisesRegex(RuntimeError, "布尔寄存器"):
                    prepare(cfg)
            else:
                e = prepare(cfg)
                e._run_chain("1")
                self.assertIs(e.regs["r"], expected)

    def test_dynamic_numeric_needs_converter(self):
        cfg = simple("布尔", "关闭")
        ns = nodes(cfg)
        ns["4"] = node("calc", op="加 A+B", a="1", b="1", errmon="errorFlow")
        ns["2"]["inputs"]["input_2"] = link(4)
        with self.assertRaisesRegex(RuntimeError, "请先转换"):
            prepare(cfg)
        ns["5"] = node("convert", op="数值转布尔", errmon="errorFlow")
        ns["5"]["inputs"]["input_2"] = link(4)
        ns["2"]["inputs"]["input_2"] = link(5)
        e = prepare(cfg)
        e._run_chain("1")
        self.assertIs(e.regs["r"], True)


def monitored():
    ns = {"1": node("start", 2), "2": node("time_op", 3, op="启动计时器", timer="A", errmon="errorFlow"),
          "3": node("end"), "4": node("monitor", 5, 6, trig="满足条件",
              cond={"items":[{"ref":"r", "cmp":"=", "value":"0"}]}, **{"from":"2", "to":"2"}),
          "5": node("monitor_end"), "6": node("stop")}
    ns["2"]["inputs"]["input_1"] = link(1, 1)
    cfg = config(ns)
    cfg["registers"] = [reg("r", "数值", 0)]
    return cfg


class Sampling(unittest.TestCase):
    def target(self, t, side):
        cfg = monitored()
        inst = instrument()
        inst["output"] = [{"id":"o", "name":"X", "props":{"采样方式":"流程", "数据类型":"数字",
                            "所在页面":"home", "标签图":"mock", "框位置_offset":{"w":20}}}]
        cfg["instruments"] = [inst]
        ns = nodes(cfg)
        leaf = dict(ref="r", cmp="=", rhs="输出参数", ref2="r")
        leaf[side] = "o"
        cond = {"items":[leaf]}
        if t == "monitor":
            ns["4"]["data"]["cond"] = cond
        else:
            del ns["4"], ns["5"], ns["6"]
            ns["2"] = node(t, 3, mode="满足条件", cond=cond, max=5, errmon="errorFlow")
            if t == "while":
                ns["2"]["outputs"]["output_1"]["connections"][0]["node"] = "7"
                ns["7"] = node("break")
            if t in ("branch", "while"):
                ns["2"]["outputs"]["output_2"] = {"connections":[{"node":"3","output":"input_1"}]}
        return cfg

    def test_direct_conditions_on_both_sides(self):
        for side in ("ref", "ref2"):
            for t in ("wait", "monitor", "while", "branch"):
                cfg = self.target(t, side)
                if t == "branch":
                    prepare(cfg)
                else:
                    with self.assertRaisesRegex(RuntimeError, "自动采样"):
                        prepare(cfg)
                cfg["instruments"][0]["output"][0]["props"]["采样方式"] = "自动"
                prepare(cfg)

    def test_wire_and_register_remain_valid(self):
        cfg = self.target("wait", "ref")
        ns = nodes(cfg)
        ns["2"]["data"].update(nin="1", cond={"items":[dict(ref="@1", cmp="=", rhs="输出参数", ref2="r")]})
        ns["8"] = node("read_output", ref="o", errmon="errorFlow")
        ns["2"]["inputs"]["input_2"] = link(8)
        prepare(cfg)

    def test_linked_boundary_is_active_for_one_step(self):
        cfg = monitored()
        # 处理后清除条件，让同一边界只触发一次。
        nodes(cfg)["5"] = node("reg_set", 7, ref="r", src="固定值", value="1", errmon="errorFlow")
        nodes(cfg)["7"] = node("monitor_end")
        e = prepare(cfg)
        e._init_monitors()
        e._run_chain("1")
        self.assertEqual(e.mons[0]["count"], 1)
        self.assertFalse(e.mons[0]["active"])
        nodes(cfg)["2"]["inputs"].clear()
        with self.assertRaisesRegex(RuntimeError, "开始或结束监控框"):
            prepare(cfg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
