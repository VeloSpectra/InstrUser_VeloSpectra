"""Deleted monitor references and nonzero numeric inputs rounded to zero."""
import unittest

from test_phase1 import engine
from test_numeric import branch, quotient
from test_1216 import prepare, nodes
from test_1212 import reg
from velo import conditions, controls, objects, registers


class FloatRange(unittest.TestCase):
    def test_nonzero_literals(self):
        for raw in ("1e-400", "-1E-400", "2e-324", "2,47e-324", "." + "0"*400 + "1"):
            with self.subTest(raw=raw):
                self.assertFalse(objects.numeric_input(raw))
                with self.assertRaises(ValueError):
                    conditions.compare(0, raw, "=")
                with self.assertRaises(ValueError):
                    conditions.absolute_tolerance(raw)
                with self.assertRaises(ValueError):
                    conditions.bounds("0~"+raw)
                with self.assertRaises(objects.ObjError):
                    controls.numeric_text({"props": {}}, raw)
                with self.assertRaises(ValueError):
                    engine.constant_value(dict(valueType="数值", value=raw))

    def test_zero_and_subnormals(self):
        for raw in ("0", "-0.0", "+0,000E-400", "-0e+400"):
            self.assertTrue(conditions.compare(0, raw, "="))
            self.assertEqual(conditions.absolute_tolerance(raw), 0)
        for raw in ("5e-324", "4.94e-324", "5,0e-324"):
            self.assertEqual(conditions.number(raw), 5e-324)
            self.assertFalse(conditions.compare(0, raw, "="))
        self.assertLess(conditions.number("-5e-324"), 0)
        with self.assertRaises(ValueError):
            conditions.absolute_tolerance("-5e-324")

    def test_constants_and_registers(self):
        for kind, value in (("数值","1e-400"), ("数值数组",["-1e-400"]), ("数值表格",[["1e-400"]])):
            with self.assertRaises(ValueError):
                registers.convert(reg("r",kind,value), value)
            with self.assertRaises(ValueError):
                engine.constant_value(dict(valueType=kind, value=value))
        with self.assertRaises(ValueError):
            registers.convert(reg("r","数值数组",[]), "[1e-400]")
        self.assertEqual(engine.constant_value(dict(valueType="文本", value="1e-400")), "1e-400")
        with self.assertRaises(ValueError):
            engine.constant_value(dict(value="1e-400"))

    def test_preflight(self):
        cfg = branch()
        nodes(cfg)["2"]["data"]["cond"]["items"][0]["value"] = "1e-400"
        for bad in (cfg, branch(tolerance="-1e-400"), quotient("1e-400", "1")):
            with self.assertRaises(RuntimeError):
                prepare(bad)
        prepare(branch(tolerance="5e-324"))


class DeletedReferences(unittest.TestCase):
    def test_missing_monitor_range(self):
        from test_1216 import monitored
        for key in ("from","to"):
            cfg = monitored()
            nodes(cfg)["4"]["data"][key] = ""
            with self.assertRaisesRegex(RuntimeError, "开始或结束监控框"):
                prepare(cfg)

    def test_missing_handler_is_not_default(self):
        cfg = branch()
        nodes(cfg)["2"]["data"]["errmon"] = "missing"
        with self.assertRaisesRegex(RuntimeError, "监控器已失效"):
            prepare(cfg)


if __name__ == "__main__":
    unittest.main()
