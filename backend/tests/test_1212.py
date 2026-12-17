"""1.2.12 离线回归，只有合成流程、模拟时钟和内存邮件队列。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from test_phase1 import config, engine, link, node, sample
from velo import conditions, registers


def reg(key, kind, value):
    return {"id": key, "name": key, "props": {"数据类型": kind, "初始值": value}}


def branch(leaf):
    cfg = config({"1": node("start", 2), "2": node("branch", 3, 4, 6, errmon="errorFlow", cond={"items": [leaf]}),
                  "3": node("end"), "4": node("end"), "6": node("end")})
    cfg["registers"] = [reg("r", "数值", "2"), reg("b", "布尔", "关闭"), reg("s", "文本", "通道2")]
    return cfg


class Regression(unittest.TestCase):
    def setUp(self):
        self.e = engine.Engine()

    def test_invalid_operands(self):
        for left, op, right in [("r", "=", "s"), ("s", "等于", "r"), ("r", "在范围内", "r"), ("b", "=", "r")]:
            leaf = dict(ref=left, cmp=op, rhs="输出参数", ref2=right)
            with self.subTest(leaf=leaf), self.assertRaisesRegex(RuntimeError, "类型不一致|范围比较"):
                self.e.preflight(branch(leaf), "F")

    def test_invalid_presets(self):
        for left, op, val in [("r", "=", "通道2"), ("r", "=", "1e999"), ("s", ">", "1"),
                              ("b", "=", "5"), ("b", "=", ""), ("b", "≥", 0),
                              ("r", "在范围内", "5~1"), ("r", "在范围内", "1~2~3")]:
            leaf = dict(ref=left, cmp=op, value=val)
            with self.subTest(leaf=leaf), self.assertRaises(RuntimeError):
                self.e.preflight(branch(leaf), "F")

    def test_connected_text(self):
        cfg = branch(dict(ref="@1", cmp="=", rhs="输出参数", ref2="r"))
        ns = cfg["flow"]["drawflow"]["F"]["data"]
        ns["5"] = node("const", valueType="文本", value="002")
        ns["2"]["inputs"]["input_2"] = link(5, 1)
        with self.assertRaisesRegex(RuntimeError, "类型|文本"):
            self.e.preflight(cfg, "F")

    def test_valid_conditions(self):
        for ref, op, val in [("b", "=", 0), ("r", "在范围内", "-1e-2~2e0"),
                             ("r", "=", "+2.0e0"), ("s", "包含", "道2")]:
            leaf = dict(ref=ref, cmp=op, value=val)
            self.e._prepare(branch(leaf), "F", None, False)
            self.assertTrue(self.e._leaf(leaf, {}, "2"))
        self.assertTrue(conditions.compare(-2., "-2E+0", "="))
        with self.assertRaises(ValueError):
            conditions.compare(2., "通道2", "=")

    def test_monitor_inclusive(self):
        for first in ("1", "2"):
            ns = {"1": node("start", 2), "2": node("reg_set", 3, ref="r", src="固定值", value="1"),
                  "3": node("end"), "4": node("monitor", 5, trig="满足条件", **{"from": first, "to": "2"},
                                              cond={"items": [dict(ref="r", cmp="=", value="1")]}),
                  "5": node("reg_set", 6, ref="r", src="固定值", value="2"), "6": node("monitor_end")}
            e = self.e
            e._prepare(config(ns), "F", None, False)
            e.interval = 0
            e.mons = e._make_mons(e.nodes)
            self.assertEqual(e._run_chain("1"), "end")
            self.assertEqual(e.regs["r"], 2)
            self.assertEqual(e.mons[0]["count"], 1)
            self.assertFalse(e.mons[0]["active"])

    def test_deleted_target(self):
        e = self.e
        e._prepare(config(sample()), "F", None, False)
        e._main_active = True
        for action in ("暂停", "停止", "继续", "启动"):
            self.assertIn("失效", e._flow_ctl(dict(act=action, missingFlow="F", flow="")))
        self.assertFalse(e._stop_after or e._pause_after or e._next_flow)

    def test_wait_deadline(self):
        e = self.e
        e._prepare(config(sample()), "F", None, False)
        now = [0.]
        e.clock = lambda: now[0]

        def advance(t):
            now[0] += t
            return True

        e._sleep = advance
        e._cond = lambda *args: False
        d = dict(mode="满足条件", max=".2")
        self.assertEqual(e._wait(d, "2"), "超时")
        self.assertAlmostEqual(now[0], .2)
        e.ctx = Mock(objs={})
        e.ctx.get.return_value = ({"name": "test", "props": {"稳定时间(秒)": "0"}}, {})
        e._cond = e.ctx.find_page = e.ctx.graph_frame = lambda *a, **kw: advance(.25)
        with patch.object(engine, "frames_differ", return_value=False):
            for mode in ("满足条件", "页面出现", "图形稳定"):
                self.assertEqual(e._wait(dict(d, mode=mode), "2"), "超时")

    def test_paused_mail_timer(self):
        e = self.e
        e._prepare(config(sample()), "F", None, False)
        e.remote = dict(ctx=e.ctx, nodes={"1": node("mail_recv", 2), "2": node("wait", 3, sec="0.1"),
                                         "3": node("end")}, interval=0, mons=[])
        now = [10.]

        def advance(t):
            now[0] += t
            self.assertLess(now[0], 11., "邮件命令等待卡住")

        with patch.object(engine.time, "monotonic", lambda: now[0]), patch.object(engine.time, "sleep", advance):
            e._main_active = True
            e.pause()
            before = e.clock()
            for i in range(2):
                e.mailq.append(("1", {"subject": str(i), "from": "local"}, None))
            e._run_mail()
            self.assertAlmostEqual(now[0], 10.2)
            self.assertEqual(e.status, "paused")
            self.assertEqual(e.clock(), before)
            self.assertFalse(e.in_mail or e.mailq)
            e.resume()
            self.assertAlmostEqual(e.clock(), before)
            for stop in (e._stop, e._halted):
                stop.set()
                with self.assertRaises(engine.Stopped):
                    e._mail_one("1", {"subject": "stop", "from": "local"}, None, e.remote)
                stop.clear()
                self.assertFalse(e.in_mail)

    def test_calc_overflow(self):
        for op, a, b in [("乘 A×B", "1e200", "1e200"), ("取余数 A÷B", "1e300", "1e-100"),
                         ("除 A÷B", "1e300", "1e-100"), ("乘方 A^B", "1e300", "2")]:
            calc = node("calc", 3, None, *([None] if "余数" in op else []), 4,
                        op=op, a=a, b=b, errmon="errorFlow")
            calc["inputs"]["input_1"] = link(1, 1)
            cfg = config({"1": node("start", 2), "2": calc, "3": node("end"), "4": node("end")})
            e = self.e
            e._prepare(cfg, "F", None, False)
            e._run_chain("1")
            self.assertEqual(e.node, "4")
            self.assertNotIn("2", e.latch)
            self.assertFalse(any(k.startswith("#2.") for k in e.values))

    def test_current_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "registers.sqlite3")
            spec = reg("r", "数值", "0")
            spec["props"]["初始化方式"] = registers.MODES[3]
            store = registers.RegisterStore(path)
            store.start(dict(project_id="p", registers=[spec]))
            store.write("r", 123)
            reopened = registers.RegisterStore(path)
            self.assertEqual(reopened.current("p", "r", spec)["value"], 123)
            self.assertFalse(reopened.current("q", "r", spec)["available"])
            self.assertFalse(reopened.memory)
            self.assertIsNone(reopened.project)

    def test_read_current(self):
        store = registers.RegisterStore()
        for kind, value in [("布尔", False), ("数值", 0), ("文本", ""), ("数值数组", [1, 0]), ("数值表格", [[1, 2]])]:
            spec = reg("r", kind, value)
            cfg = dict(project_id="p", registers=[spec])
            store.start(cfg)
            view = store.current("p", "r", spec)
            self.assertTrue(view["available"])
            self.assertEqual(view["value"], value)
            self.assertFalse(store.current("other", "r", spec)["available"])
            self.assertFalse(store.current("p", "r", dict(spec, revision="new"))["available"])
            self.assertEqual(store.project, "p")
        store.write("r", [[3, 4]])
        self.assertEqual(store.current("p", "r", revision=view["revision"])["value"], [[3, 4]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
