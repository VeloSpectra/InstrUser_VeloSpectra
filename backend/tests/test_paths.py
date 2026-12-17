"""Control paths, monitor boundaries and timer guarantees, without external I/O."""
import unittest
from unittest.mock import patch
from test_phase1 import config, node, link, engine
from test_1216 import monitored, nodes, prepare
from test_1217 import wires


def cond():
    return {"items":[dict(ref="r",cmp="=",value="0")]}


def timer(target, name="A", op="启动计时器"):
    return node("time_op",target,op=op,timer=name,errmon="errorFlow")


def observe(cfg, first, last):
    ns = nodes(cfg)
    ns["90"] = node("monitor",91,91,trig="满足条件",cond=cond(),
                    **{"from":str(first),"to":str(last)})
    ns["91"] = node("monitor_end")
    return cfg


def split():
    ns = {"1":node("start",2), "2":node("branch",3,4,cond=cond(),errmon="errorFlow"),
          "3":timer(5), "4":timer(5), "5":timer(6,op="读取计时器"), "6":node("end")}
    wires(ns,3,(2,1))
    wires(ns,4,(2,2))
    wires(ns,5,(3,1),(4,1))
    return config(ns)


def loop_case(kind="loop"):
    ns = {"1":node("start",2), "2":node(kind,3,5,mode="固定次数",n=2,cond=cond(),errmon="errorFlow"),
          "3":timer(4), "4":node("reg_set",2,ref="r",src="固定值",value="1"),
          "5":node("end")}
    wires(ns,2,(1,1),(4,1))
    wires(ns,3,(2,1))
    return config(ns)


class Bounds(unittest.TestCase):
    def test_inverted_range_rejected_even_from_selected(self):
        cfg = monitored()
        nodes(cfg)["4"]["data"]["to"] = "1"
        for start in (None,"2"):
            with self.assertRaisesRegex(RuntimeError,"绕过结束监控框 #1"):
                engine.Engine().preflight(cfg,"F",start)

    def test_branches_must_rejoin(self):
        for first,last in [(1,2),(2,5),(2,2),(3,5),(3,3),(3,6)]:
            prepare(observe(split(),first,last))
        for last in (3,4):
            with self.assertRaisesRegex(RuntimeError,"绕过"):
                prepare(observe(split(),2,last))

    def test_error_bypass(self):
        cfg = observe(split(),1,2)
        ns = nodes(cfg)
        ns["2"]["outputs"]["output_3"] = {"connections":[{"node":"6","output":"input_1"}]}
        prepare(cfg)
        with self.assertRaisesRegex(RuntimeError,"绕过"):
            prepare(observe(cfg,1,5))

    def test_optional_and_mandatory_loops(self):
        prepare(observe(loop_case(),1,3))
        with self.assertRaisesRegex(RuntimeError,"绕过"):
            prepare(observe(loop_case("while"),1,3))
        for kind in ("loop","while"):
            for first,last in [(3,4),(3,5),(3,3),(1,5),(4,2)]:
                prepare(observe(loop_case(kind),first,last))
            with self.assertRaisesRegex(RuntimeError,"绕过"):
                prepare(observe(loop_case(kind),4,3))

    def test_break_exits_innermost_loop(self):
        cfg = loop_case()
        ns = nodes(cfg)
        ns["3"] = node("loop",7,4,mode="固定次数",n=2)
        ns["7"] = node("branch",8,9,cond=cond(),errmon="errorFlow")
        ns["8"] = node("break")
        ns["9"] = node("wait",3,sec=0,errmon="errorFlow")
        prepare(observe(cfg,7,4))
        with self.assertRaisesRegex(RuntimeError,"绕过"):
            prepare(observe(cfg,7,9))

    def test_handler_only_excluded(self):
        cfg = monitored()
        ns = nodes(cfg)
        ns["1"] = node("start",3)
        ns["2"] = timer(5)
        ns["4"]["outputs"]["output_1"]["connections"][0]["node"] = "2"
        wires(ns,2,(4,1))
        with self.assertRaisesRegex(RuntimeError,"主流程可达"):
            prepare(cfg)

    def test_runtime_cleanup(self):
        for error in [None,engine.Stopped(),engine.RunError("test"),engine.inputq.Aborted()]:
            e = prepare(monitored())
            def run(cur):
                e.mons[0]["active"] = True
                if error is not None:
                    raise error
            with patch.object(e.ctx,"bind_homes"), patch.object(engine.inputq,"keep_awake"), patch.object(e,"_run_chain",side_effect=run):
                e._main("1")
            self.assertFalse(e.mons[0]["active"])
            self.assertEqual(e.status, "finished" if error is None else "error" if isinstance(error,engine.RunError) else "stopped")


class Timers(unittest.TestCase):
    def test_both_arm_starts_are_valid(self):
        prepare(split())
        cfg = split()
        nodes(cfg)["4"]["data"]["timer"] = "B"
        with self.assertRaisesRegex(RuntimeError,"计时器「A」.*尚未启动"):
            prepare(cfg)

    def test_start_from_reading_node(self):
        with self.assertRaisesRegex(RuntimeError,"计时器「A」"):
            engine.Engine().preflight(split(),"F","5")

    def test_error_route_does_not_start_timer(self):
        ns = {"1":node("start",2),"2":timer(3),"3":timer(4,op="读取计时器"),"4":node("end")}
        wires(ns,2,(1,1))
        wires(ns,3,(2,1))
        prepare(config(ns))
        ns["2"]["outputs"]["output_3"] = {"connections":[dict(node="3",output="input_1")]}
        with self.assertRaisesRegex(RuntimeError,"尚未启动"):
            prepare(config(ns))

    def test_loop_may_execute_zero_times(self):
        for kind in ("loop","while"):
            cfg = loop_case(kind)
            ns = nodes(cfg)
            ns["5"] = timer(6,op="读取计时器")
            wires(ns,5,(2,2))
            ns["6"] = node("end")
            if kind=="loop":
                prepare(cfg)
            else:
                with self.assertRaisesRegex(RuntimeError,"尚未启动"):
                    prepare(cfg)

    def test_lazy_nested_timer_at_actual_consumer(self):
        ns = {"1":node("start",2),"2":node("reg_set",3,ref="r",errmon="errorFlow"),
              "3":node("end"),"4":node("calc",b="1"),"5":timer(None,op="读取计时器")}
        ns["2"]["inputs"]["input_2"] = link(4)
        ns["4"]["inputs"]["input_2"] = link(5)
        with self.assertRaisesRegex(RuntimeError,"尚未启动.*#2"):
            prepare(config(ns))
        ns["1"] = node("start",6)
        ns["6"] = timer(2," A ")
        wires(ns,6,(1,1))
        prepare(config(ns))

    def test_unstarted_alternative_does_not_block_valid_port(self):
        ns = {"1":node("start",2),"2":node("reg_set",3,ref="r",errmon="errorFlow"),
              "3":node("end"),"4":node("const",value="7"),"5":timer(None,op="读取计时器")}
        ns["2"]["inputs"]["input_2"] = link(5)
        ns["2"]["inputs"]["input_2"]["connections"].append(dict(node="4",input="output_1"))
        e = prepare(config(ns))
        e._run_chain("1")
        self.assertEqual(e.regs["r"],7)

    def test_handler_does_not_inherit_main_timer(self):
        cfg = monitored()
        ns = nodes(cfg)
        ns["5"] = timer(7,op="读取计时器")
        wires(ns,5,(4,1))
        ns["7"] = node("monitor_end")
        with self.assertRaisesRegex(RuntimeError,"尚未启动"):
            prepare(cfg)
        ns["4"]["data"]["from"] = "1"
        with self.assertRaisesRegex(RuntimeError,"尚未启动"):
            prepare(cfg)


if __name__=="__main__":
    unittest.main(verbosity=2)
