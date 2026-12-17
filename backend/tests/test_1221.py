"""1.2.21 图形数据、循环与索引。使用合成帧，不启动仪器。"""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import numpy as np

from test_phase1 import config, node, link, instrument
from test_1216 import prepare
from test_1217 import wires
from velo import data_ops, engine, graph_samples as samples
from velo.diagnostics import graph_data


def graph(ref="c", form="谱图", **props):
    return dict(id=ref, name=ref, props=dict(形式=form, 所在页面="home", 标签图="mock",
                框位置_offset={"w": 21}, 采样方式="流程", **props))


def setup_graph(qtys, o):
    ns = {"1": node("start", 2), "2": node("read_output", 3, ref=o["id"], qtys=qtys, errmon="errorFlow"),
          "3": node("end")}
    wires(ns, 2, (1, 1))
    cfg = config(ns)
    cfg["instruments"] = [dict(instrument(), output=[o])]
    return cfg, ns


def field():
    return dict(x=[0, 2, 4, 6], y=[10, 5, 0], z=np.arange(12.).reshape(3, 4),
                how="test", valid=1.)


class GraphTests(unittest.TestCase):
    def test_curve_pair_and_stats_same_frame(self):
        cfg, _ = setup_graph(["X值数组", "峰值", "Y值数组"], graph(X采样点数="3"))
        e = prepare(cfg)
        c = dict(x=[1, 1.2, 1.8, 2.6, 3], y=[0, 12, 4, 1, 2], how="test")
        with patch.object(e.ctx, "read_curve", return_value=c) as read:
            e._run_chain("1")
        read.assert_called_once()
        self.assertEqual(e.latch["2"], [[1, 1.8, 3], 12, [0, 4, 2]])
        self.assertEqual(graph_data(c, props={"X采样点数": 3})["sampled"]["y"], [0, 4, 2])

    def test_table_order_and_shape(self):
        cfg, _ = setup_graph(["强度值表格", "X轴数组", "Y轴数组", "平均值"],
                             graph("m", "康托图", X采样点数=2, Y采样点数=2))
        e = prepare(cfg)
        with patch.object(e.ctx, "read_contour", return_value=field()) as read:
            e._run_chain("1")
        read.assert_called_once()
        self.assertEqual(e.latch["2"], [[[0, 3], [8, 11]], [0, 6], [10, 0], 5.5])
        json.dumps(e.latch, allow_nan=False)

    def test_no_duplicate_or_oversampling(self):
        d = samples.samples(field(), {})
        self.assertEqual(d["z"].shape, (3, 4))
        d = samples.samples(field(), {"X采样点数":1, "Y采样点数":1})
        self.assertEqual(d["z"].tolist(), [[6]])
        self.assertEqual((d["x"], d["y"]), ([4], [5]))

    def test_invalid_pixels_and_diagnostic(self):
        c = field()
        c["z"][1, 1] = np.nan
        s = samples.samples(c, {})
        with self.assertRaisesRegex(ValueError, "第 2 行第 2 列"):
            samples.output(s, "强度值表格", {})
        self.assertEqual(samples.output(s, "有效性表格", {})[1], [1, 0, 1, 1])
        d = graph_data(c, props={})
        self.assertTrue(d["sampled"]["blocked"])
        self.assertIsNone(d["sampled"]["z"][1][1])
        json.dumps(d, allow_nan=False)
        props = {"无效像素处理":"填指定值", "无效填充值":"-1"}
        self.assertEqual(samples.output(s, "强度值表格", props)[1][1], -1)
        self.assertEqual(graph_data(c, props=props)["sampled"]["z"][1][1], -1)
        self.assertTrue(np.isnan(c["z"][1, 1]))

    def test_invalid_sample_sizes_and_types(self):
        for bad in [0, -1, 1.5, "NaN", "2.3", True, "100001"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(RuntimeError, "采样点数"):
                prepare(setup_graph(["X值数组"], graph(X采样点数=bad))[0])
        with self.assertRaisesRegex(RuntimeError, "乘积"):
            prepare(setup_graph(["强度值表格"], graph("m", "康托图", X采样点数=501, Y采样点数=200))[0])
        with self.assertRaisesRegex(RuntimeError, "不支持"):
            prepare(setup_graph(["强度值表格"], graph())[0])
        with self.assertRaisesRegex(RuntimeError, "填充值"):
            prepare(setup_graph(["强度值表格"], graph("m", "康托图", 无效像素处理="填指定值", 无效填充值="nan"))[0])

    def test_specific_source_port_drives_wire_type(self):
        cfg, ns = setup_graph(["峰值", "Y值数组"], graph())
        ns["3"] = node("array_op", 4, op="数组长度",errmon="errorFlow")
        ns["4"] = node("end")
        wires(ns, 3, (2, 1))
        ns["3"]["inputs"]["input_2"] = link(2, 3)
        e = prepare(cfg)
        with patch.object(e.ctx, "read_curve", return_value=dict(x=[1, 2, 3], y=[9, 3, 5], how="test")):
            e._run_chain("1")
        self.assertEqual(e.latch["3"], [3])
        ns["3"]["inputs"]["input_2"] = link(2, 2)
        with self.assertRaisesRegex(RuntimeError, "数值数组"):
            prepare(cfg)

    def test_bad_table_clears_partial_results(self):
        cfg, ns = setup_graph(["X轴数组","强度值表格"], graph("m","康托图"))
        ns["2"]["data"]["errmon"] = "errorFlow"
        ns["2"]["outputs"]["output_4"] = node("x", 4)["outputs"]["output_1"]
        ns["4"] = node("end")
        e = prepare(cfg)
        c = field()
        c["z"][1,1] = np.nan
        with patch.object(e.ctx, "read_contour", return_value=c):
            e._run_chain("1")
        self.assertNotIn("2", e.latch)
        self.assertNotIn("#2.0", e.values)


class LoopTests(unittest.TestCase):
    def test_array_lookup_fixed_and_while(self):
        for kind in ("loop", "while"):
            ns = {"1":node("start",2), "2":node(kind,3,4,mode="固定次数",n=3,errmon="errorFlow",
                  cond={"items":[dict(ref="r",cmp="<",value="30")]}),
                  "3":node("reg_set",2,ref="r"), "4":node("end"),
                  "5":node("array_op",op="取元素"), "6":node("const",valueType="数值数组",value=[10,20,30])}
            wires(ns,2,(1,1),(3,1))
            ns["3"]["inputs"]["input_2"] = link(5)
            ns["5"]["inputs"].update(input_2=link(6,1),input_3=link(2,3))
            e = prepare(config(ns))
            with patch.object(e, "_sleep"):
                e._run_chain("1")
            self.assertEqual(e.regs["r"],30)
            self.assertEqual(e.main_probes.points["2","output_3"]["count"],3)
            self.assertNotIn("2",e.latch)

    def test_two_loop_indices_select_table_cells(self):
        ns = {"1":node("start",2),"2":node("loop",3,5,mode="固定次数",n=2),
              "3":node("loop",4,2,mode="固定次数",n=3),"4":node("reg_set",3,ref="r"),
              "5":node("end"),"6":node("table_op",op="取元素"),
              "7":node("const",valueType="数值表格",value=[[1,2,3],[4,5,6]])}
        ns["4"]["inputs"].update(input_2=link(6))
        ns["6"]["inputs"].update(input_2=link(7,1),input_3=link(2,3),input_4=link(3,3))
        e = prepare(config(ns))
        observed = []
        with patch.object(e, "_before_node",side_effect=lambda k: observed.append(e.regs["r"]) if k=="4" else None):
            e._run_chain("1")
        self.assertEqual(observed[1:]+[e.regs["r"]],[1,2,3,4,5,6])

    def test_list_value_and_ordinal(self):
        ns={"1":node("start",2),"2":node("loop",3,4,refs=["v"]),"3":node("reg_set",2,ref="r"),"4":node("end")}
        ns["3"]["inputs"].update(input_2=link(2,4))
        cfg=config(ns)
        cfg["instruments"]=[instrument()]
        e=prepare(cfg)
        e._run_chain("1")
        self.assertEqual(e.regs["r"],30)
        self.assertEqual(e.main_probes.points["2","output_3"]["value"],3)
        self.assertEqual(e.main_probes.points["2","output_4"]["value"],30)

    def test_not_readable_after_exit_or_break(self):
        for kind in ("loop","while"):
            for body in [node("break"),node("calc",2,a=1,b=2,errmon="errorFlow")]:
                ns={"1":node("start",2),"2":node(kind,3,4,n=1,mode="固定次数",errmon="errorFlow",
                        cond={"items":[dict(ref="r",cmp="=",value="1")]}),
                    "3":body,"4":node("reg_set",5,ref="r"),"5":node("end")}
                if body["name"]=="calc":wires(ns,3,(2,1))
                ns["4"]["inputs"]["input_2"]=link(2,3)
                with self.assertRaisesRegex(RuntimeError,"数据来源尚未执行"):
                    prepare(config(ns))

    def test_legacy_while_error_route(self):
        ns={"1":node("start",2),"2":node("while",3,4,5,errmon="errorFlow",
            cond={"items":[dict(ref="r",cmp="=",value="1")]}),
            "3":node("break"),"4":node("end"),"5":node("end")}
        wires(ns,5,(2,3))
        old=deepcopy(ns)
        e=prepare(config(ns))
        self.assertEqual(ns, old)
        self.assertEqual(e.nodes["5"]["inputs"]["input_1"],link(2,4))
        self.assertEqual(e._follow("2","错误流程"),"5")

    def test_bounds(self):
        for row,col in ((0,1),(1,-1),(2,1),(1,2),(1,1.2)):
            with self.assertRaises(ValueError):
                data_ops.evaluate("table_op",{"op":"取元素"},[[[2]],row,col].__getitem__,{},None)
