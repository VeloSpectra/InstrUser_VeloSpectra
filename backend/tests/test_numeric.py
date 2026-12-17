"""Regression tests for numeric comparisons and signed decimal divmod. No device I/O."""
import math
import unittest
from unittest.mock import patch

from test_phase1 import config, node, engine, link
from test_1212 import reg
from test_1216 import prepare, monitored, nodes
from velo import conditions


def branch(value="5e-10", op="=", **extra):
    leaf = dict(ref="r", cmp=op, value="0", **extra)
    ns = {"1": node("start", 2), "2": node("branch", 3, 4, errmon="errorFlow",
          cond={"items": [leaf]}), "3": node("end"), "4": node("end")}
    return dict(config(ns), registers=[reg("r", "数值", value)])


def quotient(a, b):
    ns = {"1":node("start", 2),
          "2":node("calc", 3, None, None, 4, op="取余数 A÷B", a=a, b=b, errmon="errorFlow"),
          "3":node("end"), "4":node("end")}
    ns["2"]["inputs"]["input_1"] = link(1,1)
    return config(ns)


class Comparison(unittest.TestCase):
    def assert_order(self, a, b, expected, tolerance=None):
        actual = {op for op in conditions.NUM_OPS[:-1]
                  if conditions.compare(a, b, op, tolerance=tolerance)}
        self.assertEqual(actual, {-1:{"<","≤","≠"}, 0:{"=","≤","≥"}, 1:{">","≥","≠"}}[expected])

    def test_strict_all_operators(self):
        for x in [5e-10, 5e-324, 1e-9, 1.0, 1e300]:
            self.assert_order(x, 0, 1)
            self.assert_order(-x, 0, -1)
            self.assert_order(x, x, 0)
        self.assert_order(-0., 0., 0)
        self.assert_order(0.1+0.2, .3, 1)
        self.assert_order(math.nextafter(1.,0.), 1., -1)

    def test_inclusive_absolute_tolerance(self):
        for x in [-5e-10, 0, 5e-10]:
            self.assert_order(x, 0, 0, "5e-10")
        self.assert_order(math.nextafter(5e-10,math.inf), 0, 1, "5e-10")
        self.assert_order(.4, ".3", 0, "0,1")
        self.assert_order(.1+.2, .3, 0, "1e-15")
        self.assert_order(5e-10, 0, 1, "0")
        self.assert_order(5e-10, 0, 1, "")

    def test_other_types_and_ranges(self):
        self.assertTrue(conditions.compare(.3, "0.1~0.3", "在范围内"))
        self.assertFalse(conditions.compare(.31, "0.1~0.3", "在范围内", tolerance=1))
        self.assertFalse(conditions.compare(False, 1, "=", tolerance=1))
        self.assertFalse(conditions.compare("TeSt", "test", "等于"))
        self.assertTrue(conditions.compare("TeSt", "test", "不等于"))
        self.assertTrue(conditions.compare("TeSt", "TeSt", "等于"))
        self.assertTrue(conditions.compare("TeSt", "tes", "包含"))
        self.assertFalse(conditions.compare("TeSt", "test", "等于", lamp=True))

    def test_invalid_tolerance_fails_preflight(self):
        for raw in ("-1", "nan", "inf", "1e999", "2V"):
            with self.assertRaisesRegex(RuntimeError, "比较容差"):
                prepare(branch(tolerance=raw))
            with self.assertRaisesRegex(ValueError,"比较容差"):
                conditions.compare(1, 1, "=", tolerance=raw)

    def test_branch_with_register_and_wire(self):
        for tol, dest in [("0","4"),("1e-9","3")]:
            cfg = branch(tolerance=tol,rhs="输出参数",ref2="@1")
            ns = nodes(cfg)
            ns["5"] = node("const",value="0",valueType="数值")
            ns["2"]["inputs"]["input_2"] = link(5,1)
            e = prepare(cfg)
            e._run_chain("1")
            self.assertEqual(e.node,dest)

    def test_polling_and_monitor(self):
        for tol, count in [("0",0),("1e-9",1)]:
            cfg = monitored()
            cfg["registers"] = [reg("r","数值","5e-10")]
            ns = nodes(cfg)
            ns["4"]["data"]["cond"]["items"][0]["tolerance"] = tol
            ns["5"] = node("reg_set", 7, ref="r", src="固定值", value="1", errmon="errorFlow")
            ns["7"] = node("monitor_end")
            e = prepare(cfg)
            e._init_monitors()
            e._run_chain("1")
            self.assertEqual(e.mons[0]["count"], count)
            # 恢复原始测量值，独立验证等待和条件循环使用相同的容差。
            e = prepare(cfg)
            cond = ns["4"]["data"]["cond"]
            now = [0.]
            e.clock = lambda: now[0]
            e._sleep = lambda dt: now.__setitem__(0, now[0]+dt)
            e.nodes["9"] = node("wait",mode="满足条件",max=".5",cond=cond)
            self.assertEqual(e._wait(e.nodes["9"]["data"],"9"),"满足" if count else "超时")
            e.nodes["10"] = node("while",cond=cond)
            self.assertEqual(e._while("10",e.nodes["10"]["data"]),"循环体" if count else "完成")


class Divmod(unittest.TestCase):
    def test_decimal_and_signed(self):
        for a,b,q,r in [("0.3","0.1",3,0),("0,3","-0,1",-3,0),("-0.3","0.1",-3,0),
                        ("-0.3","-0.1",3,0),("0.35","0.1",3,.05),
                        ("-0.31","0.1",-4,.09),("0.31","-0.1",-4,-.09),
                        ("-0.31","-0.1",3,-.01),("3e-18","1e-18",3,0),
                        ("1e-300","3e-301",3,1e-301),("0","-1",0,0)]:
            with self.subTest(a=a,b=b):
                e = prepare(quotient(a,b))
                with patch.object(engine,"decimal_divmod",wraps=engine.decimal_divmod) as fn:
                    e._run_chain("1")
                    fn.assert_called_once()
                self.assertEqual(e.latch["2"],[q,r])
                self.assertEqual(e.main_probes.points["2","output_3"]["value"],r)

    def test_no_rounding_across_integer(self):
        for a,q in [(math.nextafter(.3,0.),2),(math.nextafter(.3,1.),3)]:
            actual,rem = engine.decimal_divmod(a,.1)
            self.assertEqual(actual,q)
            self.assertGreater(rem,0)
            self.assertLess(rem,.1)

    def test_data_wire_with_remainder_first(self):
        cfg = config({"1":node("start",3),"2":node("calc",op="取余数 A÷B"),"3":node("end")})
        ns = nodes(cfg)
        ns["5"] = node("const",value=".3",valueType="数值")
        ns["6"] = node("const",value=".1",valueType="数值")
        ns["2"]["inputs"] = {"input_2":link(5,1),"input_3":link(6,1)}
        e = prepare(cfg)
        cache = {}
        self.assertEqual(e._dout("2",1,cache),0)
        self.assertEqual(e._dout("2",0,cache),3)

    def test_zero_and_overflow_do_not_publish_results(self):
        for a,b in [("1","0"),("1","-0.0"),("1e300","1e-100")]:
            e = prepare(quotient(a,b))
            e._run_chain("1")
            self.assertEqual(e.node,"4")
            self.assertNotIn("2",e.latch)


if __name__ == "__main__":
    unittest.main(verbosity=2)
