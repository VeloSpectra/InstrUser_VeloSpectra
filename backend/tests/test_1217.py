"""1.2.17 port activation, no instrument or mail I/O."""
import threading
import time
import unittest
from unittest.mock import patch
from test_phase1 import engine, config, link, node
from test_1216 import prepare, nodes, monitored, numeric_target
from test_1214 import simple


def wires(ns, nid, *connections):
    ns[str(nid)]["inputs"]["input_1"] = {"connections":[
        {"node":str(k), "input":f"output_{p}"} for k,p in connections]}


class Activation(unittest.TestCase):
    def test_merge_either_arrival_once(self):
        for value in (0, 1):
            ns = {"1":node("start", 2), "2":node("branch", 3, 3, errmon="errorFlow",
                  cond={"items":[dict(ref="r",cmp="=",value=str(value))]}),
                  "3":node("reg_set",4,ref="r",src="固定值",value="7"),"4":node("end")}
            wires(ns,3,(2,1),(2,2))
            e=prepare(config(ns))
            with patch.object(e.register_store,"write",wraps=e.register_store.write) as write:
                e._run_chain("1")
                write.assert_called_once()
            self.assertEqual(e.regs["r"],7)

    def test_loop_and_return_share_port(self):
        for kind in ("loop","while"):
            ns={"1":node("start",2),"2":node(kind,3,4,n=3,mode="固定次数",
                    cond={"items":[dict(ref="@1",cmp="<",value="3")]},errmon="errorFlow"),
                "3":node("reg_set",2,ref="r",errmon="errorFlow"),"4":node("end"),
                "5":node("reg_get",ref="r"),"6":node("calc",op="加 A+B",b="1")}
            wires(ns,2,(1,1),(3,1))
            if kind=="while":
                ns["2"]["inputs"]["input_2"]=link(5)
            ns["6"]["inputs"]["input_2"]=link(5)
            ns["3"]["inputs"]["input_2"]=link(6)
            e=prepare(config(ns))
            with patch.object(e,"_sleep"):
                e._run_chain("1")
            self.assertEqual(e.regs["r"],3)
            self.assertFalse(e.loops)
            self.assertEqual(e.main_probes.points["3","input_2"]["count"],3)
            if kind=="while":
                self.assertEqual(e.main_probes.points["2","input_2"]["count"],4)

    def test_no_exit_disguised_as_return(self):
        ns={"1":node("start",2),"2":node("loop",3,4,n=3,mode="固定次数"),
            "3":node("reg_set",4,ref="r",src="固定值",value="1"),"4":node("end")}
        with self.assertRaisesRegex(RuntimeError,"接回循环入口"):
            prepare(config(ns))

    def test_nested_iterations_invalidate_inside_only(self):
        ns={"1":node("start",2),"2":node("calc",3,a="2",b="3",errmon="errorFlow"),
            "3":node("loop",4,7,n=2,mode="固定次数"),"4":node("loop",5,3,n=2,mode="固定次数"),
            "5":node("calc",4,b="1",errmon="errorFlow"),"7":node("reg_set",8,ref="r"),"8":node("end")}
        wires(ns,2,(1,1))
        wires(ns,5,(4,1))
        ns["5"]["inputs"]["input_2"]=link(2)
        ns["7"]["inputs"]["input_2"]=link(5)
        e=prepare(config(ns))
        seen=[]
        before=e._before_node
        def check(k):
            if k=="5": seen.append(set(e.latch))
            before(k)
        with patch.object(e,"_before_node",side_effect=check):
            e._run_chain("1")
        self.assertEqual(seen,[{"2","3","4"}]*4)  # 上游结果和两个活动的循环序号
        self.assertTrue({"3","4"}.isdisjoint(e.latch))
        self.assertEqual(e.regs["r"],6)

    def test_all_selector_inputs_before_write(self):
        cfg=numeric_target("数值","8")
        ns=nodes(cfg)
        ns["5"]=node("select_value",resultType="数值",fixed0=True,arg0="1")
        ns["5"]["inputs"]={"input_3":link(4,1),"input_4":link(6)}
        ns["6"]=node("calc",op="除 A÷B",a="1",b="0")
        ns["2"]["inputs"]["input_2"]=link(5)
        ns["2"]["outputs"]["output_2"]={"connections":[dict(node="7",output="input_1")]}
        ns["7"]=node("end")
        e=prepare(cfg)
        with patch.object(e.ctx,"write_input") as send:
            e._run_chain("1")
            send.assert_not_called()
        self.assertEqual(e.node,"7")
        self.assertIn("假值",e.main_probes.points["2","input_2"]["error"])

    def test_shared_source_evaluated_once(self):
        cfg=simple()
        ns=nodes(cfg)
        ns["4"]=node("reg_get",ref="r")
        ns["5"]=node("calc",op="加 A+B")
        ns["5"]["inputs"]={"input_2":link(4),"input_3":link(4)}
        ns["2"]["inputs"]["input_2"]=link(5)
        e=prepare(cfg)
        e._run_chain("1")
        for port in [("4","output_2"),("5","input_2"),("5","input_3"),("2","input_2")]:
            self.assertEqual(e.main_probes.points[port]["count"],1)

    def test_monitor_rejects_external_snapshot_even_if_ready(self):
        cfg = monitored()
        ns = nodes(cfg)
        ns["2"]["outputs"]["output_1"]["connections"][0]["node"]="8"
        ns["8"]=node("reg_get",3,ref="r",errmon="errorFlow")
        wires(ns,8,(2,1))
        ns["5"]=node("reg_set",7,ref="r",errmon="errorFlow")
        ns["5"]["inputs"]["input_2"]=link(8)
        ns["7"]=node("monitor_end")
        for boundary in ("2","8"):
            ns["4"]["data"].update({"from":boundary,"to":boundary})
            with self.assertRaisesRegex(RuntimeError,"跨流程"):
                prepare(cfg)

    def test_notification_requires_every_wire(self):
        ns={"1":node("start",2),"2":node("notify",3,ref="n"),"3":node("end"),
            "4":node("const",value="1"),"5":node("calc",op="除 A÷B",a="1",b="0")}
        ns["2"]["inputs"]={"input_2":link(4,1),"input_3":link(5)}
        cfg=dict(config(ns),notifies=[dict(id="n",name="N",props={"方向":"发送"})])
        e=prepare(cfg)
        with patch.object(e,"_notify") as send:
            with self.assertRaisesRegex(engine.RunError,"数据2"):
                e._run_chain("1")
            send.assert_not_called()

    def test_poll_fresh_inputs(self):
        ns={"1":node("start",2),"2":node("time_op",3,op="启动计时器",timer="A",errmon="errorFlow"),
            "3":node("wait",4,6,mode="满足条件",max=".5",errmon="errorFlow",
                     cond={"items":[dict(ref="@1",cmp=">",value=".1")]}),
            "4":node("end"),"5":node("time_op",op="读取计时器",timer="A"),"6":node("end")}
        wires(ns,2,(1,1))
        ns["3"]["inputs"]["input_2"]=link(5)
        e=prepare(config(ns))
        now=[0.]
        e.clock=lambda:now[0]
        e._sleep=lambda sec:now.__setitem__(0,now[0]+sec)
        e._run_chain("1")
        self.assertEqual(e.node,"4")
        self.assertEqual(e.main_probes.points["3","input_2"]["count"],2)

    def test_monitor_first_action_waits_for_step(self):
        cfg=monitored()
        ns=nodes(cfg)
        ns["5"]=node("reg_set",7,ref="r",src="固定值",value="9")
        ns["7"]=node("monitor_end")
        cfg["_breakpoints"]=["2"]
        e=prepare(cfg)
        e._init_monitors()
        th=threading.Thread(target=e._run_chain,args=("1",),daemon=True)
        th.start()
        try:
            for expected in ("2","4"):
                deadline=time.monotonic()+2
                while e.status!="paused" and time.monotonic()<deadline:
                    time.sleep(.005)
                self.assertEqual((e.status,e.node,e.regs["r"]),("paused",expected,0))
                if expected=="2":
                    e.resume(True)
        finally:
            e.resume(False)
            th.join(2)
        self.assertEqual(e.regs["r"],9)

    def test_invalid_port_cannot_hide_dependency(self):
        cfg=simple()
        nodes(cfg)["2"]["inputs"]["input_99"]=link(4,1)
        with self.assertRaisesRegex(RuntimeError,"不存在的输入端口"):
            prepare(cfg)

    def test_one_data_port_accepts_two_sources(self):
        cfg=simple()
        ns=nodes(cfg)
        ns["5"]=node("const",value="2")
        ns["2"]["inputs"]["input_2"]["connections"].append(dict(node="5",input="output_1"))
        e=prepare(cfg)
        e._run_chain("1")
        self.assertEqual(e.regs["r"],0)
        self.assertNotIn(("5","output_1"),e.main_probes.points)

    def test_step_at_data_breakpoint_does_not_write(self):
        cfg=numeric_target("数值","15")
        cfg["_breakpoints"]=["4"]
        e=prepare(cfg)
        def paused():
            deadline=time.monotonic()+2
            while e.status!="paused" and time.monotonic()<deadline:
                time.sleep(.005)
            self.assertEqual(e.status,"paused")
        with patch.object(e.ctx,"write_input") as send:
            th=threading.Thread(target=e._run_chain,args=("1",),daemon=True)
            th.start()
            try:
                paused()
                self.assertEqual(e.break_at,"4")
                e.resume(True)
                paused()
                send.assert_not_called()
            finally:
                e.resume(False)
                th.join(2)
            send.assert_called_once()


if __name__=="__main__":
    unittest.main(verbosity=2)

