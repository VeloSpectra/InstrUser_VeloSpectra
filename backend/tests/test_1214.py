"""Offline constant, loop and endpoint probe regressions."""
import json
import unittest
from test_phase1 import config, engine, link, node
from test_1212 import reg
from velo.probes import ProbeTrace


def simple(kind="数值", value="0"):
    nodes = {"1": node("start", 2), "2": node("reg_set", 3, ref="r", errmon="errorFlow"),
             "3": node("end"), "4": node("const", valueType=kind, value=value)}
    nodes["2"]["inputs"]["input_2"] = link(4, 1)
    cfg = config(nodes)
    cfg.update(project_id="proj", _probe_session="test")
    cfg["registers"] = [reg("r", kind, {"数值": "0", "文本": "", "布尔": False}.get(kind, []))]
    return cfg


class TestProbes(unittest.TestCase):
    def setUp(self):
        self.e = engine.Engine()

    def prepare(self, cfg):
        self.e._prepare(cfg, "F", None, False)
        self.e.interval = 0

    def points(self):
        trace = self.e.snapshot()["probes"][0]
        self.assertEqual((trace["project"], trace["flow"], trace["session"]), ("proj", "F", "test"))
        json.dumps(trace, allow_nan=False)
        return {(p["node"], p["port"]): p for p in trace["points"]}

    def test_types_and_zero(self):
        for kind, raw, expected in [("数值", "0", 0.), ("文本", "001", "001"), ("文本", "", ""),
                                    ("布尔", "关闭", False), ("数值数组", ["-1.2e1", 0], [-12., 0.]),
                                    ("数值表格", [["1", "2"], ["3", "4"]], [[1., 2.], [3., 4.]]),
                                    ("数值数组", [], [])]:
            with self.subTest(kind=kind):
                self.prepare(simple(kind, raw))
                self.assertEqual(self.points(), {})
                self.e._run_chain("1")
                self.assertEqual(self.e.regs["r"], expected)
                pts = self.points()
                self.assertEqual(set(pts), {("4", "output_1"), ("2", "input_2")})
                for p in pts.values():
                    self.assertIs(type(p["value"]), type(expected))
                    self.assertEqual(p["value"], expected)
                    self.assertEqual(p["count"], 1)
                    self.assertGreater(p["time"], 0)

    def test_invalid_grids(self):
        for kind, v in [("数值表格", [[1], [1, 2]]), ("数值数组", [[1]]),
                        ("数值数组", ["1e999"]), ("数值表格", [["a"]]), ("数值数组", [0]*100001)]:
            with self.assertRaises(RuntimeError):
                self.e.preflight(simple(kind, v), "F")

    def test_constant_frozen_and_restarted(self):
        cfg = simple("数值表格", [[1, 2]])
        self.prepare(cfg)
        self.e.pause()
        cfg["flow"]["drawflow"]["F"]["data"]["4"]["data"]["value"][0][1] = 19
        self.e.resume()
        self.e._run_chain("1")
        self.assertEqual(self.e.regs["r"], [[1, 2]])
        self.prepare(cfg)
        self.assertEqual(self.points(), {})
        self.e._run_chain("1")
        self.assertEqual(self.e.regs["r"], [[1, 19]])

    def test_array_to_scalar_rejected(self):
        cfg = simple("数值数组", [2, 4])
        cfg["registers"] = [reg("r", "数值", 0)]
        with self.assertRaisesRegex(RuntimeError, "数值数组"):
            self.e.preflight(cfg, "F")

    def test_disabled_branch_not_sampled(self):
        cfg = simple()
        ns = cfg["flow"]["drawflow"]["F"]["data"]
        ns["1"] = node("start", 5)
        ns["5"] = node("branch", 2, 6, errmon="errorFlow", cond={"items": [dict(ref="r", cmp="=", value="0")]})
        ns["6"] = node("reg_set", 3, ref="r", errmon="errorFlow")
        ns["6"]["inputs"]["input_2"] = link(4, 1)
        self.prepare(cfg)
        self.e._run_chain("1")
        self.assertNotIn(("6", "input_2"), self.points())

    def test_latched_fanout_and_repeat(self):
        cfg = simple()
        ns = cfg["flow"]["drawflow"]["F"]["data"]
        ns["1"] = node("start", 4)
        ns["4"] = node("calc", 2, None, op="加 A+B", a="1", b="2", errmon="errorFlow")
        ns["4"]["inputs"]["input_1"] = link(1, 1)
        ns["2"]["inputs"]["input_2"] = link(4)
        self.prepare(cfg)
        self.e._run_chain("1")
        self.assertEqual(self.e._din("2", 0, {}), 3)
        self.assertEqual(self.points()["4", "output_2"]["count"], 1)
        self.assertEqual(self.points()["2", "input_2"]["count"], 2)

    def test_failed_sample_replaces_old_value(self):
        cfg = simple()
        ns = cfg["flow"]["drawflow"]["F"]["data"]
        ns["4"] = node("reg_get", ref="a", access="元素", index=1)
        ns["2"]["inputs"]["input_2"] = link(4)
        cfg["registers"].append(reg("a", "数值数组", [8]))
        self.prepare(cfg)
        self.assertEqual(self.e._din("2", 0, {}), 8)
        self.e.regs["a"] = []
        with self.assertRaises(engine.ReadFail):
            self.e._din("2", 0, {})
        for point in self.points().values():
            self.assertIn("越界", point["error"])
            self.assertNotIn("value", point)
            self.assertEqual(point["count"], 2)

    def test_mail_trace_isolation(self):
        self.prepare(simple("数值", 17))
        self.e._run_chain("1")
        ns = simple("数值", 25)["flow"]["drawflow"]["F"]["data"]
        ns["1"] = node("mail_recv", 2)
        self.e._mail_one("1", {"subject":"local", "from":"test"}, None,
                         dict(nodes=ns, mons=[], interval=0, ctx=self.e.ctx, cfg={"project_id":"proj"}))
        self.assertEqual(self.points()["2", "input_2"]["value"], 17)
        mail = self.e.snapshot()["probes"][1]
        self.assertEqual(mail["flow"], engine.MAIL_FLOW)
        self.assertEqual(mail["points"][0]["value"], 25)

    def test_bounded_preview(self):
        trace = ProbeTrace({}, "F")
        data = [[i]*100 for i in range(1000)]
        trace.record(1, "output_2", data)
        data[0][0] = 99
        p = trace.snapshot()["points"][0]
        self.assertEqual(p["shape"], [1000,100])
        self.assertTrue(p["truncated"])
        self.assertEqual(p["value"][0][0], 0)
        self.assertLess(len(json.dumps(p)), 1000)

    def test_loop_labels(self):
        self.assertEqual(engine.TITLE["loop"], "次数循环")
        self.assertEqual(engine.TITLE["while"], "条件循环")


if __name__ == "__main__":
    unittest.main(verbosity=2)
