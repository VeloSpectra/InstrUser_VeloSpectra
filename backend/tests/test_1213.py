"""离线寄存器框图回归。运行 python -B tests/test_1213.py。"""
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from test_phase1 import config, engine, link, node
from test_1212 import reg
from velo import registers


def project(nodes):
    result = config(nodes)
    result["project_id"] = "test"
    result["registers"] = [reg("a", "数值数组", [10, 20]), reg("t", "数值表格", [[1, 2], [3, 4]]),
                           reg("v", "数值", "0"), reg("i", "数值", "2")]
    return result


def write(ref, access, value, **kwargs):
    return node("reg_set", 3, 4, ref=ref, access=access, src="固定值", value=value,
                errmon="errorFlow", **kwargs)


def single(n):
    n["inputs"]["input_1"] = link(1, 1)
    return project({"1": node("start", 2), "2": n, "3": node("end"), "4": node("end")})


def read(ref, access, **kwargs):
    return node("reg_get", 3, None, 4, ref=ref, access=access, errmon="errorFlow", **kwargs)


class IndexedRegisters(unittest.TestCase):
    def setUp(self):
        self.e = engine.Engine()

    def execute(self, cfg, end="3"):
        e = self.e
        e._prepare(cfg, "F", None, False)
        self.assertEqual(e._run_chain("1"), "end")
        self.assertEqual(e.node, end)
        return e.regs

    def test_reads(self):
        for ref, op, args, expect in [
                ("a", "元素", dict(index="2"), 20), ("a", "长度", {}, 2),
                ("t", "整行", dict(row="2"), [3, 4]), ("t", "整列", dict(column=1), [1, 3]),
                ("t", "单元格", dict(row=1, column=2), 2), ("t", "行数", {}, 2), ("t", "列数", {}, 2)]:
            with self.subTest(op=op):
                self.execute(single(read(ref, op, **args)))
                self.assertEqual(self.e.latch["2"][0], expect)

    def test_writes(self):
        for ref, op, val, args, result in [
                ("a", "元素", "-1.2e3", dict(index="1"), [-1200, 20]),
                ("a", "追加元素", 0, {}, [10, 20, 0]),
                ("t", "整行", "5\t6", dict(row=2), [[1, 2], [5, 6]]),
                ("t", "追加行", "[5,6]", {}, [[1, 2], [3, 4], [5, 6]]),
                ("t", "单元格", 9, dict(row=1, column=2), [[1, 9], [3, 4]])]:
            with self.subTest(op=op):
                cfg = single(write(ref, op, val, **args))
                self.assertEqual(self.execute(cfg)[ref], result)
                spec = next(r for r in cfg["registers"] if r["id"] == ref)
                self.assertEqual(self.e.register_store.current("test", ref, spec)["value"], result)

    def test_conditional_read(self):
        n = node("branch", 3, 4, 4, errmon="errorFlow", nin=1,
                 cond={"items": [dict(ref="@1", cmp="=", value="20")]})
        n["inputs"]["input_2"] = link(5)
        src = node("reg_get", ref="a", access="元素", indexSrc="数据输入")
        src["inputs"]["input_2"] = link(6)
        cfg = single(n)
        cfg["flow"]["drawflow"]["F"]["data"].update({"5": src, "6": node("reg_get", ref="i")})
        self.execute(cfg)
        self.assertNotIn("5", self.e.latch)

    def test_mixed_input_ports(self):
        n = write("t", "单元格", 50, row=1, columnSrc="数据输入")
        self.assertEqual(engine.din_names(n), ["", "", "列号"])
        n["inputs"]["input_4"] = link(5)
        cfg = single(n)
        ns = cfg["flow"]["drawflow"]["F"]["data"]
        ns["5"] = node("reg_get", ref="i")
        self.assertEqual(self.execute(cfg)["t"], [[1, 50], [3, 4]])
        n["data"].update(src="连入的值", rowSrc="数据输入")
        n["inputs"].update(input_2=link(6), input_3=link(5))
        ns["6"] = node("reg_get", ref="a", access="元素", index=1)
        self.assertEqual(self.execute(cfg)["t"], [[1, 2], [3, 10]])

    def test_wrong_input_type(self):
        for ref in ("a", "t"):
            n = read("a", "元素", indexSrc="数据输入")
            n["inputs"]["input_2"] = link(5)
            cfg = single(n)
            cfg["flow"]["drawflow"]["F"]["data"]["5"] = node("reg_get", ref=ref)
            with self.assertRaisesRegex(RuntimeError, "需要数值"):
                self.e.preflight(cfg, "F")

    def test_row_from_array(self):
        n = node("reg_set", 3, 4, ref="t", access="追加行", errmon="errorFlow")
        n["inputs"]["input_2"] = link(5)
        cfg = single(n)
        cfg["flow"]["drawflow"]["F"]["data"]["5"] = node("reg_get", ref="a")
        self.assertEqual(self.execute(cfg)["t"][-1], [10, 20])

    def test_bounds_and_rollback(self):
        for n in [read("a", "元素", index=3), write("a", "元素", 99, index=3),
                  write("t", "单元格", 99, row=2, column=3), write("t", "追加行", "[1]")]:
            cfg = single(n)
            vals = self.execute(cfg, "4")
            self.assertEqual(vals["a"], [10, 20])
            self.assertEqual(vals["t"], [[1, 2], [3, 4]])
            self.assertNotIn("2", self.e.latch)
            self.assertNotIn("#2.0", self.e.values)

    def test_fixed_shape(self):
        for n in [write("a", "追加元素", 5), write("t", "追加行", "[3,4]"), read("a", "元素", index=3),
                  write("t", "整行", "[3]", row=2), read("t", "单元格", row=1, column=3)]:
            cfg = single(n)
            for r in cfg["registers"][:2]:
                r["props"]["尺寸模式"] = "固定尺寸"
            with self.assertRaisesRegex(RuntimeError, "固定尺寸|越界|列"):
                self.e.preflight(cfg, "F")

    def test_bad_configuration(self):
        for n in [read("a", "元素", index=x) for x in (0, -1, 1.5, "", "inf", "1x", 100001)] + [
                read("t", "整行", rowSrc="数据输入"), read("v", "元素", index=1), read("a", "整列", column=1),
                write("a", "追加元素", "1e999"), write("t", "追加行", "[]"), write("t", "追加行", "[[1]]")]:
            with self.assertRaises(RuntimeError):
                self.e.preflight(single(n), "F")

    def test_empty_table(self):
        cfg = single(write("t", "追加行", "[7,8]"))
        cfg["registers"][1]["props"].update({"初始值": [], "列数": 2})
        self.assertEqual(self.execute(cfg)["t"], [[7, 8]])
        cfg["registers"][1]["props"]["列数"] = 3
        with self.assertRaisesRegex(RuntimeError, "3 列"):
            self.e.preflight(cfg, "F")

    def test_snapshot_and_storage(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "db")
            cfg = project({})
            spec = cfg["registers"][1]
            spec["props"]["初始化方式"] = registers.MODES[3]
            store = registers.RegisterStore(path)
            original = store.start(cfg)["t"]
            after = store.write("t", 55, "单元格", dict(row=1, column=1))
            self.assertEqual(original[0], [1, 2])
            self.assertEqual(after[0], [55, 2])
            with self.assertRaises(ValueError):
                store.write("t", [3], "追加行")
            self.assertEqual(registers.RegisterStore(path).start(cfg)["t"], after)

    def test_limit(self):
        store = registers.RegisterStore()
        cfg = project({})
        cfg["registers"][0]["props"]["初始值"] = [0] * registers.LIMIT
        store.start(cfg)
        with self.assertRaisesRegex(ValueError, "100000"):
            store.write("a", 0, "追加元素")

    def test_legacy_signature(self):
        mod = {"data": {"1": node("reg_set", ref="a", src="固定值", value="[1]")}}
        updated = deepcopy(mod)
        updated["data"]["1"]["data"]["errmon"] = "errorFlow"
        self.assertEqual(registers.flow_signature(mod), registers.flow_signature(updated))
        updated["data"]["1"]["data"]["access"] = "追加元素"
        self.assertNotEqual(registers.flow_signature(mod), registers.flow_signature(updated))


if __name__ == "__main__":
    unittest.main(verbosity=2)
