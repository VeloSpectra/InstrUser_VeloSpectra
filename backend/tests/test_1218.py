"""1.2.18 monitor timing and exact scan delivery. No physical I/O."""
import threading
import time
import unittest
from unittest.mock import patch
from test_phase1 import node, engine, link, config, instrument
from test_1216 import monitored, nodes, prepare, numeric_target
from test_1212 import reg
from test_1217 import wires
from velo import controls, objects


def sequence():
    cfg = monitored()
    ns = nodes(cfg)
    ns["1"] = node("start", 9)
    ns["9"] = node("wait", 2, mode="固定时间", sec=0, errmon="errorFlow")
    ns["2"] = node("wait", 3, mode="固定时间", sec=0, errmon="errorFlow")
    ns["5"] = node("reg_set", 7, ref="r", src="固定值", value="99", errmon="errorFlow")
    ns["7"] = node("monitor_end")
    return cfg


class MonitorStart(unittest.TestCase):
    def test_gap_and_breakpoint(self):
        for gap in (0.5, 1.3):
            with self.subTest(gap=gap):
                cfg = sequence()
                cfg["_breakpoints"] = ["2"]
                e = prepare(cfg)
                e.interval = gap
                e._init_monitors()
                th = threading.Thread(target=e._run_chain, args=("1",), daemon=True)
                th.start()
                try:
                    until = time.monotonic()+5
                    while e.status != "paused" and time.monotonic() < until:
                        time.sleep(.005)
                    self.assertEqual((e.status, e.break_at, e.regs["r"]), ("paused", "2", 0))
                    self.assertFalse(e.mons[0]["active"])
                    self.assertEqual(e.mons[0]["count"], 0)
                finally:
                    e.resume(False)
                    th.join(3)
                self.assertFalse(th.is_alive())
                self.assertEqual((e.node, e.regs["r"], e.mons[0]["count"]), ("3", 99, 1))
                self.assertFalse(e.mons[0]["active"])

    def test_already_active_during_gap(self):
        cfg = sequence()
        ns = nodes(cfg)
        ns["4"]["data"]["from"] = "9"
        e = prepare(cfg)
        e.interval = 1.3
        e._init_monitors()
        seen = []
        now = [10.]
        e.clock = lambda: now[0]
        def advance(dt):
            seen.append((e.node, e.mons[0]["active"]))
            now[0] += dt
        with patch.object(engine.time, "sleep", side_effect=advance):
            e._run_chain("1")
        self.assertTrue(seen)
        self.assertTrue(all(active for _,active in seen))
        self.assertFalse(e.mons[0]["active"])

    def test_monitor_not_open_until_inputs_ready(self):
        for b in ("0", "2"):
            cfg = sequence()
            ns = nodes(cfg)
            ns["2"] = node("reg_set", 3, 3, ref="r", errmon="errorFlow")
            ns["8"] = node("calc", op="除 A÷B", a="0", b=b)
            ns["2"]["inputs"]["input_2"] = link(8)
            e = prepare(cfg)
            e._init_monitors()
            before = e._before_node
            def inspect(k):
                if k == "8":
                    self.assertFalse(e.mons[0]["active"])
                before(k)
            with patch.object(e, "_before_node", side_effect=inspect):
                e._run_chain("1")
            # 起点首次判断和写入 0 后各触发一次。输入无效时均不触发。
            self.assertEqual(e.mons[0]["count"], 2 if b=="2" else 0)
            self.assertFalse(e.mons[0]["active"])

    def test_active_inside_timed_wait(self):
        cfg = sequence()
        nodes(cfg)["2"]["data"]["sec"] = "1.5"
        e = prepare(cfg)
        e._init_monitors()
        now = [10.]
        e.clock = lambda: now[0]
        def advance(dt):
            now[0] += dt
        with patch.object(engine.time, "sleep", side_effect=advance):
            e._run_chain("1")
        self.assertEqual(e.mons[0]["count"], 1)
        self.assertEqual(e.regs["r"],99)
        self.assertFalse(e.mons[0]["active"])

    def test_scan_delivery(self):
        ns = {"1":node("start",2), "2":node("loop",3,4,refs=["v"]),
              "3":node("set_input",2,ref="v",src="当前循环的列表值",errmon="errorFlow"),
              "4":node("end")}
        inst = instrument()
        values = ["0","0.0000001","0.0000002","0.0000003","0.0000004"]
        inst["input"][0]["values"] = values
        e = prepare(dict(config(ns), instruments=[inst]))
        with patch.object(e.ctx,"write_input") as send:
            e._run_chain("1")
        self.assertEqual([call.args[2] for call in send.call_args_list],values)


def cross_round():
    ns = {"1":node("start", 2), "2":node("loop", 3, 5, n=2, mode="固定次数"),
          "3":node("calc", 4, op="加 A+B", a="7", b="1", errmon="errorFlow"),
          "4":node("reg_set", 2, ref="r", value="1", src="固定值", errmon="errorFlow"),
          "5":node("end"), "6":node("monitor", 7, 8, trig="满足条件",
              cond={"items":[dict(ref="r", cmp="=", value="1")]}, **{"from":"3","to":"5"}),
          "7":node("reg_set", 8, ref="s", errmon="errorFlow"), "8":node("monitor_end")}
    wires(ns, 2, (1,1), (4,1))
    wires(ns, 3, (2,1))
    ns["7"]["inputs"]["input_2"] = link(3)
    cfg = config(ns)
    cfg["registers"] = [reg("r","数值",0),reg("s","数值",0)]
    return cfg


class CrossRound(unittest.TestCase):
    def test_no_cross_round_wire(self):
        with self.assertRaisesRegex(RuntimeError, "跨流程"):
            prepare(cross_round())

    def test_no_indirect_cross_round_wire(self):
        cfg = cross_round()
        ns = nodes(cfg)
        ns["9"] = node("calc", op="加 A+B", b="7")
        ns["9"]["inputs"]["input_2"] = link(3)
        ns["7"]["inputs"]["input_2"] = link(9)
        with self.assertRaisesRegex(RuntimeError, "跨流程"):
            prepare(cfg)

    def test_unselected_branch_is_checked(self):
        cfg = cross_round()
        ns = nodes(cfg)
        ns["6"]["outputs"]["output_1"]["connections"][0]["node"] = "9"
        ns["9"] = node("branch", 8, 7, errmon="errorFlow",
                       cond={"items":[dict(ref="r",cmp="=",value="1")]})
        with self.assertRaisesRegex(RuntimeError, "跨流程"):
            prepare(cfg)

    def test_limit_branch_is_checked(self):
        cfg = cross_round()
        ns = nodes(cfg)
        ns["6"]["outputs"]["output_1"], ns["6"]["outputs"]["output_2"] = (
            ns["6"]["outputs"]["output_2"], ns["6"]["outputs"]["output_1"])
        with self.assertRaisesRegex(RuntimeError, "跨流程"):
            prepare(cfg)


def local_chain():
    cfg = cross_round()
    ns = nodes(cfg)
    del ns["6"], ns["8"]
    ns["3"]["outputs"]["output_1"]["connections"][0]["node"] = "7"
    ns["7"]["outputs"]["output_1"]["connections"][0]["node"] = "4"
    return cfg


def scan(values, other=None):
    ns = {"1":node("start",2), "2":node("loop",3,4,refs=["v"]),
          "3":node("set_input",2,ref="v",src="当前循环的列表值",errmon="errorFlow"),
          "4":node("end")}
    inst = instrument()
    o = inst["input"][0]
    o["props"].update(最小值="0",最大值="10",步进值="1")
    o["values"] = values
    if other is not None:
        inst["input"].append(dict(o,id="b",name="B",values=other))
        ns["2"]["data"]["refs"].append("b")
        ns["3"] = node("set_input",5,ref="v",src="当前循环的列表值",errmon="errorFlow")
        ns["5"] = node("set_input",2,ref="b",src="当前循环的列表值",errmon="errorFlow")
    return dict(config(ns),instruments=[inst])


class WriteLimits(unittest.TestCase):
    def test_bounds_and_midpoints(self):
        for lo, hi, step, value, expected in [
            ("0","10","1","10.6","10"),("0","10","1","-1","0"),
            ("0","10","3","11","9"),("0","10","3","7.5","9"),
            ("-1","1","0.3","-0.85","-0.7"),(None,None,"0.1","-0.15","-0.2"),
            (None,"-0.12","0.1","1","-0.2"),("5","5","2","100","5"),
            (None,"0.3",None,"0.4","0.3"),("0",None,"1e-10","1.56e-10","0.0000000002")]:
            o = dict(props=dict(最小值=lo,最大值=hi,步进值=step))
            self.assertEqual(controls.numeric_text(o,value),expected)

    def test_actual_send_and_probe(self):
        from test_1216 import DeviceInput
        cfg = numeric_target("数值","0.3")
        cfg["instruments"][0]["input"][0]["props"].update(最小值="0",最大值="1",步进值="0.1")
        ns = nodes(cfg)
        ns["4"] = node("calc",op="加 A+B",a="0.1",b="0.2",errmon="errorFlow")
        ns["2"]["inputs"]["input_2"] = link(4,2)
        e = prepare(cfg)
        DeviceInput().capture(e,"0.3").type_text.assert_called_once_with(456,"0.3")
        self.assertEqual([x["value"] for x in e.snapshot()["parameters"] if x["id"]=="v"][-1],"0.3")
        self.assertEqual(e.main_probes.points["2","input_2"]["value"],0.1+0.2)
        with self.assertRaisesRegex(engine.RunError,"回读"):
            DeviceInput().capture(prepare(cfg),"0.4")

    def test_list_clamps_and_preserves_rows(self):
        from test_1216 import DeviceInput
        values = ["-1","11","2.1","2.5"]
        e = prepare(scan(values))
        calls = DeviceInput().capture(e).type_text.call_args_list
        self.assertEqual([c.args[1] for c in calls],["0","10","2","3"])
        self.assertEqual(values,["-1","11","2.1","2.5"])

    def test_preflight_rejects_invalid_list_and_settings(self):
        for src in ("列表下一个值","当前循环的列表值"):
            cfg = scan(["1","2","invalid"])
            if src == "列表下一个值":
                ns = nodes(cfg)
                del ns["2"]
                ns["1"] = node("start",3)
                ns["3"] = node("set_input",4,ref="v",src=src,errmon="errorFlow")
            with self.assertRaisesRegex(RuntimeError,"温度.*第 3 行"):
                prepare(cfg)
        for props in (dict(最小值=10,最大值=2),dict(步进值=0),dict(步进值=-1)):
            cfg = numeric_target("数值","1")
            cfg["instruments"][0]["input"][0]["props"].update(props)
            with self.assertRaisesRegex(RuntimeError,"最小值|步进值"):
                prepare(cfg)

    def test_pair_blank_rejected_before_writes(self):
        for gap in ("","  ",None):
            with self.assertRaisesRegex(RuntimeError,"温度.*第 2 行"):
                prepare(scan(["1",gap,"3"],["4","5","6"]))
        e = prepare(scan(["1","2","3"],["4","5"]))
        with patch.object(e.ctx,"write_input") as send:
            e._run_chain("1")
        self.assertEqual([c.args[2] for c in send.call_args_list],["1","4","2","5"])


class AllPorts(unittest.TestCase):
    def test_all_block_layouts(self):
        from velo.validation import FlowCheck, InputPlan
        from velo.registers import AXES
        from unittest.mock import Mock
        # 逐类枚举，包括所有计算方式、处理方式、寄存器索引和稀疏条件入口。
        covered = set()
        for t in engine.OUTS:
            cases = [{}]
            if t in engine.data_ops.OPS:
                cases = [dict(op=op) for op in engine.data_ops.OPS[t]]
            elif t == "calc":
                cases = [dict(op=op) for op in engine.CALC]
            elif t in engine.COND_DIN:
                cases += [dict(mode="满足条件",nin=8,cond={"items":[dict(ref="@1",rhs="输出参数",ref2="@8")]})]
            elif t in ("reg_get","reg_set"):
                cases += [dict(access=a,**{axis+"Src":"数据输入" for axis in keys}) for a,keys in AXES.items()]
            elif t == "set_input":
                cases += [dict(src="数据输入")]
            elif t in ("notify","mail_reply"):
                cases += [dict(nin=8)]
            for d in cases:
                with self.subTest(t=t,d=d):
                    target = node(t,**d)
                    ns = {"0":target}
                    check = FlowCheck(objects.Ctx(config(ns)),ns,"F")
                    check.check_wire = Mock()  # 单独检验端口布局，不限定样本值的类型。
                    active = []
                    self.assertEqual(engine.EXEC_IN[t],int(t not in ("start","monitor","const","mail_recv")))
                    if engine.EXEC_IN[t]:
                        ns["a"],ns["b"] = node("start","0"),node("start","0")
                        wires(ns,0,("a",1),("b",1))
                    for i,label in enumerate(engine.din_names(target)):
                        if not label:
                            continue
                        group = [str(2*i+1),str(2*i+2)]
                        active.append(group)
                        for src in group:
                            ns[src] = node("calc",a=1,b=2)
                            wires(ns,src,("a",1))
                        target["inputs"]["input_"+str(i+1+engine.EXEC_IN[t])] = {
                            "connections":[dict(node=src,input="output_2") for src in group]}
                    check.ports("0",target)
                    self.assertFalse(check.issues,check.issues)
                    plan = InputPlan(ns,check.sources)
                    self.assertEqual(list(check.sources["0"].values()),active)
                    for order in (0,1):
                        ready = {group[order] for group in active}
                        self.assertFalse(plan.missing("0",ready))
                        for group in active:
                            self.assertEqual(plan.missing("0",ready-{group[order]}),set(group))
                    covered.add(t)
        self.assertEqual(covered,set(engine.TITLE))

    def test_mutually_exclusive_routes_feed_one_port(self):
        for r, expected in ((0,11),(1,22)):
            ns = {"1":node("start",2),"2":node("branch",3,4,errmon="errorFlow",
                    cond={"items":[dict(ref="r",cmp="=",value="0")]}),
                  "3":node("calc",5,a="10",b="1",errmon="errorFlow"),
                  "4":node("calc",5,a="20",b="2",errmon="errorFlow"),
                  "5":node("reg_set",6,ref="r",errmon="errorFlow"),"6":node("end")}
            wires(ns,3,(2,1))
            wires(ns,4,(2,2))
            wires(ns,5,(3,1),(4,1))
            ns["5"]["inputs"]["input_2"] = {"connections":[dict(node=s,input="output_2") for s in ("3","4")]}
            cfg = dict(config(ns),registers=[reg("r","数值",r)])
            e = prepare(cfg)
            e._run_chain("1")
            self.assertEqual(e.regs["r"],expected)
            self.assertEqual(list(e.main_probes.wires),[("3" if r==0 else "4","output_2","5","input_2")])

    def test_or_inside_and_and_indirect(self):
        cfg = local_chain()
        ns = nodes(cfg)
        ns["9"] = node("calc",op="加 A+B")
        ns["10"] = node("const",value="1",valueType="数值")
        ns["9"]["inputs"] = {"input_2":link(3),"input_3":link(3)}
        ns["9"]["inputs"]["input_2"]["connections"].append(dict(node="10",input="output_1"))
        ns["7"]["inputs"]["input_2"] = link(9)
        e = prepare(cfg)
        self.assertEqual(e.ctx.input_plan.missing("7",{}),{"3"})
        e._init_monitors()
        e._run_chain("1")
        self.assertEqual(e.regs["s"],16)
        self.assertFalse(e.ctx.input_plan.missing("7",e.latch))

    def test_ready_when_last_required_port_arrives(self):
        cfg = local_chain()
        ns = nodes(cfg)
        ns["3"] = node("calc",9,a="7",b="1",errmon="errorFlow")
        wires(ns,3,(2,1))
        ns["9"] = node("calc",7,a="3",b="1",errmon="errorFlow")
        wires(ns,9,(3,1))
        ns["10"] = node("calc",op="加 A+B")
        ns["10"]["inputs"] = {"input_2":link(3),"input_3":link(9)}
        ns["7"]["inputs"]["input_2"] = link(10)
        e = prepare(cfg)
        plan=e.ctx.input_plan
        self.assertEqual(plan.missing("7",{}),{"3","9"})
        self.assertEqual(plan.missing("7",{"3"}),{"9"})
        self.assertFalse(plan.missing("7",{"3","9"}))
        e._run_chain("1")
        self.assertEqual(e.regs["s"],12)

    def test_unreadable_source_falls_back(self):
        cfg = local_chain()
        ns = nodes(cfg)
        ns["9"] = node("calc", op="除 A÷B",a="1",b="0")
        ns["7"]["inputs"]["input_2"]["connections"].insert(0,dict(node="9",input="output_2"))
        e = prepare(cfg)
        e._run_chain("1")
        self.assertEqual(e.regs["s"],8)
        self.assertIn("error",e.main_probes.wires["9","output_2","7","input_2"])
        self.assertEqual(e.main_probes.wires["3","output_2","7","input_2"]["value"],8)

    def test_wait_retry_first_input(self):
        cfg = monitored()
        ns = nodes(cfg)
        del ns["6"]
        ns["2"] = node("wait",3,4,mode="满足条件",max="2",errmon="errorFlow",
                       cond={"items":[dict(ref="@1",cmp=">",value="0")]})
        ns["2"]["inputs"]["input_2"] = link(5)
        ns["4"], ns["5"] = node("end"), node("read_output",ref="y")
        i = instrument()
        i["output"] = [dict(id="y",name="读数",props={"所在页面":"home","标签图":"mock",
                      "框位置_offset":{"w":20},"采样方式":"自动","采样间隔(ms)":"200"})]
        cfg["instruments"] = [i]
        e = prepare(cfg)
        now = [0.]
        e.clock = lambda: now[0]
        e._sleep = lambda dt: now.__setitem__(0,now[0]+dt)
        with patch.object(e.ctx,"read_output",side_effect=[objects.ObjError("临时失败"),1]) as sample:
            e._run_chain("1")
        self.assertEqual((e.node,sample.call_count,now[0]),("3",2,.2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
