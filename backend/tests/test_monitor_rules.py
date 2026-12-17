"""Monitor ownership, local timers, port grouping and per-run input lists. No device I/O."""
import threading
import time
import unittest
from unittest.mock import patch

from test_phase1 import node, link, config, engine, instrument
from test_1212 import reg
from test_1216 import nodes, prepare
from test_1217 import wires
from test_1218 import sequence
from test_paths import cond
from velo import objects, inputq


def mixed(loop=True, alt=False):
    """Build a monitor with data coming from mutually exclusive branches."""
    ns={"1":node("start",2 if loop else 3),
    "3":node("branch",4,5,cond=cond(),errmon="errorFlow"),
    "4":node("calc",6,op="加 A+B",a="7",b="1",errmon="errorFlow"),
    "5":node("calc",2 if loop else 7,op="加 A+B",a="20",b="2",errmon="errorFlow"),
    "6":node("reg_set",2 if loop else 7,ref="r",src="固定值",value="1",errmon="errorFlow"),
    "7":node("end"),
    "8":node("monitor",9,11,trig="满足条件",cond=cond(),**{"from":"1","to":"7"}),
    "9":node("reg_set",11,ref="s",errmon="errorFlow"),
    "10":node("calc",op="加 A+B"),"11":node("monitor_end")}
    if loop:
        ns["2"]=node("loop",3,7,mode="固定次数",n=2)
        wires(ns,2,(1,1),(6,1),(5,1))
        wires(ns,3,(2,1))
        wires(ns,7,(2,2))
    else:
        wires(ns,3,(1,1))
        wires(ns,7,(6,1),(5,1))
    wires(ns,4,(3,1))
    wires(ns,5,(3,2))
    wires(ns,6,(4,1))
    wires(ns,9,(8,1))
    wires(ns,11,(9,1),(8,2))
    ns["9"]["inputs"]["input_2"]=link(10)
    ns["10"]["inputs"]["input_2"]=link(4)
    if alt:
        ns["10"]["inputs"]["input_2"]["connections"].extend(link(5)["connections"])
        ns["10"]["data"]["b"]="1"
    else:ns["10"]["inputs"]["input_3"]=link(5)
    for k,n in ns.items():
        for port,d in n["inputs"].items():
            if port=="input_1":continue
            for c in d["connections"]:ns[c["node"]]["outputs"].setdefault(c["input"],{"connections":[]})["connections"].append({"node":k,"output":port})
    cfg=config(ns)
    cfg["registers"]=[reg("r","数值",0),reg("s","数值",0)]
    return cfg


def example():
    ns = {"1":node("start", 2), "2":node("wait", 3, sec=0, errmon="errorFlow"),
          "3":node("reg_set", 4, ref="s", errmon="errorFlow"), "4":node("end"),
          "5":node("monitor", 6, 8, trig="满足条件", cond=cond(), **{"from":"2","to":"2"}),
          "6":node("reg_set", 8, ref="r", src="固定值", value="37", errmon="errorFlow"),
          "8":node("monitor_end"), "9":node("reg_get", ref="r")}
    ns["3"]["inputs"]["input_2"] = link(9)
    return dict(config(ns), registers=[reg("r","数值",0),reg("s","数值",0)])


def started(cfg):
    e = prepare(cfg)
    e._init_monitors()
    return e


class Ownership(unittest.TestCase):
    def test_register_exchange(self):
        e = started(example())
        self.assertEqual(e.ctx.monitor_ends, {"5":"8"})
        e._run_chain("1")
        self.assertEqual(e.regs, {"r":37,"s":37})

    def test_crossing_in_both_directions(self):
        for src, dest in (("6","3"), ("2","6")):
            cfg = example()
            ns = nodes(cfg)
            ns[src] = node("calc", 8 if src=="6" else 3, a="2", b="3", errmon="errorFlow")
            wires(ns,src,(5 if src=="6" else 1,1))
            ns[dest]["data"]["src"] = "连入的值"
            ns[dest]["inputs"]["input_2"] = link(src)
            with self.assertRaisesRegex(RuntimeError, "禁止跨流程"):
                prepare(cfg)

    def test_indirect_and_alternative_sources(self):
        for cfg in (mixed(), mixed(False), mixed(False,True)):
            with self.assertRaisesRegex(RuntimeError,"禁止跨流程"):
                prepare(cfg)

    def test_shared_constant_or_execution_merge(self):
        cfg = example()
        ns = nodes(cfg)
        ns["9"] = node("const", value="2")
        ns["3"]["inputs"]["input_2"] = link(9,1)
        ns["6"]["inputs"]["input_2"] = link(9,1)
        ns["6"]["data"]["src"] = "连入的值"
        with self.assertRaisesRegex(RuntimeError,"禁止跨流程"):
            prepare(cfg)
        cfg = example()
        nodes(cfg)["6"]["outputs"]["output_1"]["connections"][0]["node"] = "3"
        for start in (None,"3"):
            with self.assertRaisesRegex(RuntimeError,"禁止跨流程"):
                engine.Engine().preflight(cfg,"F",start)

    def test_separate_monitor_end_required(self):
        for case in ("none","two","shared"):
            cfg=example()
            ns=nodes(cfg)
            if case=="none":
                ns["8"]=node("stop")
            elif case=="two":
                ns["10"]=node("monitor_end")
                ns["5"]["outputs"]["output_2"]["connections"][0]["node"]="10"
            else:
                ns["10"]=node("monitor",8,8,trig="满足条件",cond=cond(),**{"from":"1","to":"2"})
            with self.assertRaisesRegex(RuntimeError,"监控结束框"):
                prepare(cfg)

    def test_handler_cannot_be_main_start(self):
        with self.assertRaisesRegex(RuntimeError,"主流程起点"):
            engine.Engine().preflight(example(),"F","6")

    def test_local_handler_or_and(self):
        for initial in (0,1):
            cfg=example()
            ns=nodes(cfg)
            ns["6"]=node("branch",10,11,cond=cond(),errmon="errorFlow")
            for i,a in ((10,8),(11,22)):
                ns[str(i)]=node("calc",12,a=str(a),b="0",errmon="errorFlow")
                wires(ns,i,(6,i-9))
            ns["12"]=node("reg_set",8,ref="r",errmon="errorFlow")
            wires(ns,12,(10,1),(11,1))
            ns["13"]=node("calc",b="1")
            ns["13"]["inputs"]["input_2"]=link(10)
            ns["13"]["inputs"]["input_2"]["connections"].extend(link(11)["connections"])
            ns["12"]["inputs"]["input_2"]=link(13)
            ns["5"]["data"]["cond"]["items"][0]["value"]=str(initial)
            cfg["registers"][0]=reg("r","数值",initial)
            e=started(cfg)
            e._run_chain("1")
            self.assertEqual(e.regs["s"],9 if not initial else 23)
            self.assertFalse(e.latch)
            ns["13"]["inputs"]["input_2"]=link(10)
            ns["13"]["inputs"]["input_3"]=link(11)
            with self.assertRaisesRegex(RuntimeError,"无法满足输入"):
                prepare(cfg)


class MonitorControl(unittest.TestCase):
    def waiting(self, seconds):
        cfg=example()
        ns=nodes(cfg)
        ns["5"]["outputs"]["output_1"]["connections"][0]["node"]="7"
        ns["7"]=node("wait",6,sec=seconds,errmon="errorFlow")
        return started(cfg)

    def test_no_handler_deadline(self):
        e=self.waiting(901)
        now=[0.]
        e.clock=lambda:now[0]
        def advance(sec):
            now[0]+=sec
        with patch.object(engine.time,"sleep",side_effect=advance):
            e._run_chain("1")
        self.assertAlmostEqual(now[0],901)
        self.assertEqual(e.regs["s"],37)
        self.assertNotIn("monitor_run",e.snapshot())

    def test_stop_and_emergency_interrupt_active_handler(self):
        for emergency in (False,True):
            e=self.waiting(5)
            entered=threading.Event()
            original=e._sleep
            def waiting(seconds):
                if e.in_handler:
                    entered.set()
                original(seconds)
            with patch.object(e,"_sleep",side_effect=waiting), patch.object(inputq,"keep_awake"):
                e.start(e.ctx.cfg,"F")
                thread=e.thread
                try:
                    self.assertTrue(entered.wait(2))
                    if emergency:
                        e.emergency_stop()
                    else:
                        e.stop()
                    thread.join(1)
                    self.assertFalse(thread.is_alive())
                    self.assertEqual(e.status,"stopped")
                    self.assertFalse(e.in_handler)
                    self.assertNotIn("monitor_run",e.snapshot())
                    self.assertEqual(e._halted.is_set(),emergency)
                finally:
                    if emergency:
                        e.reset_emergency()
                    inputq.reset()

    def test_breakpoint_in_handler(self):
        cfg=example()
        cfg["_breakpoints"]=["6"]
        e=started(cfg)
        th=threading.Thread(target=e._run_chain,args=("1",),daemon=True)
        th.start()
        try:
            until=time.monotonic()+2
            while e.status!="paused" and time.monotonic()<until:
                time.sleep(.005)
            self.assertEqual(e.status,"paused")
            self.assertTrue(e.in_handler)
            self.assertEqual(e.regs["r"],0)
        finally:
            e.resume(False)
            th.join(2)
        self.assertFalse(th.is_alive())
        self.assertEqual(e.regs["s"],37)


class Cursor(unittest.TestCase):
    @staticmethod
    def four_events(interleave=False):
        cfg = sequence()
        ns = nodes(cfg)
        # #1 初次触发，主流程再置位三次。每次写入后由 #5 清除条件。
        ns["4"]["data"].update({"from":"1","to":"3","max":10})
        ns["4"]["outputs"]["output_1"]["connections"][0]["node"] = "10"
        ns["10"] = node("set_input",5,5,ref="v",src="列表下一个值",errmon="errorFlow")
        for key, target in ((9,2),(2,3),(3,11)):
            ns[str(key)] = node("reg_set",target,ref="r",src="固定值",value="0",errmon="errorFlow")
        ns["11"] = node("end")
        if interleave:
            ns["1"] = node("start",12)
            ns["12"] = node("set_input",9,ref="v",src="列表下一个值",errmon="errorFlow")
        cfg["instruments"] = [instrument()]
        return cfg

    def test_repeated_and_interleaved(self):
        for interleave in (False, True):
            cfg = self.four_events(interleave)
            e=started(cfg)
            with patch.object(e.ctx,"write_input",return_value=None) as send:
                e._run_chain("1")
            self.assertEqual([call.args[2] for call in send.call_args_list],
                             ["20","25","30","20"]+(["25"] if interleave else []))
            e._prepare(cfg,"F",None,False)
            self.assertEqual(e._next,{})

    def test_failure_reuses_item(self):
        cfg = self.four_events()
        e=started(cfg)
        with patch.object(e.ctx,"write_input",side_effect=[objects.ObjError("failed"),None,None,None]) as send:
            e._run_chain("1")
        self.assertEqual([call.args[2] for call in send.call_args_list],["20","20","25","30"])


class ReviewAndQueue(unittest.TestCase):
    @staticmethod
    def output(cfg, form="输出框"):
        inst = instrument()
        inst["output"] = [{"id":"o", "name":"温度", "props":{"采样方式":"自动","形式":form,
            "所在页面":"home","标签图":"mock","框位置_offset":{"w":20},"稳定时间(秒)":5}}]
        cfg["instruments"] = [inst]

    @staticmethod
    def queued():
        cfg = example()
        ns = nodes(cfg)
        # 同批 #5 和 #10 先入队。#5 改写 r 后，#10 的条件已经不再成立，#20 新成立。
        for mid, value, match in ((10, 42, 0), (20, 53, 37)):
            condition = cond()
            condition["items"][0]["value"] = str(match)
            ns[str(mid)] = node("monitor",mid+1,mid+2,trig="满足条件",cond=condition,**{"from":"2","to":"2"})
            ns[str(mid+1)] = node("reg_set",mid+2,ref="r",src="固定值",value=str(value),errmon="errorFlow")
            ns[str(mid+2)] = node("monitor_end")
        return cfg

    def test_repeat_to_limit_before_main_advances(self):
        cfg = example()
        ns = nodes(cfg)
        ns["5"]["data"]["max"] = 3
        ns["6"]["data"]["ref"] = "s"  # R 不变，连续触发
        ns["5"]["outputs"]["output_2"]["connections"][0]["node"] = "7"
        ns["7"] = node("reg_set",8,ref="r",src="固定值",value="99",errmon="errorFlow")
        e = started(cfg)
        with patch.object(e, "_exec", wraps=e._exec) as run:
            e._run_chain("1")
        self.assertEqual([c.args[0] for c in run.call_args_list],
                         ["1"] + ["6","8"]*3 + ["7","8","2","3","4"])
        self.assertTrue(e.mons[0]["done"])
        self.assertEqual(e.regs["s"], 99)

    def test_repeated_events_join_fifo_tail(self):
        cfg = self.queued()
        ns = nodes(cfg)
        for mid in ("5", "10"):
            ns[mid]["data"]["max"] = 2
        for k in ("6", "11"):
            ns[k]["data"]["ref"] = "s"
        e = started(cfg)
        with patch.object(e, "_run_handler", wraps=e._run_handler) as run:
            e._run_chain("1")
        self.assertEqual([c.args for c in run.call_args_list],
                         [("5","触发"), ("10","触发")]*2 + [("5","达到上限"), ("10","达到上限")])
        self.assertFalse(e._monitor_queue or e._monitor_seen)

    def test_error_then_repeat_before_retry(self):
        cfg = example()
        self.output(cfg)
        ns = nodes(cfg)
        ns["2"] = node("reg_set",3,ref="r",errmon="10")
        ns["7"] = node("read_output",ref="o")
        ns["2"]["inputs"]["input_2"] = link(7)
        ns["5"]["data"].update({"from":"1","max":2})
        ns["5"]["data"]["cond"]["items"][0]["value"] = "1"
        ns["6"]["data"]["ref"] = "s"
        ns["10"] = node("monitor",11,12,mtype="报错",trig="流程触发")
        ns["11"] = node("reg_set",12,ref="r",src="固定值",value="1",errmon="errorFlow")
        ns["12"] = node("monitor_end")
        e = started(cfg)
        order = []
        def read(*args):
            order.append("读取")
            if len(order) == 1:
                raise objects.ObjError("第一次失败")
            return 0.0
        handler = e._run_handler
        def record(mid, port):
            order.append((mid,port))
            handler(mid,port)
        with patch.object(e.ctx,"read_output",read), patch.object(e,"_run_handler",record):
            e._run_chain("1")
        self.assertEqual(order, ["读取",("10","触发"),("5","触发"),("5","触发"),("5","达到上限"),"读取"])

    def test_monitor_before_queued_mail(self):
        e = started(example())
        e._main_active = True
        e.mailq.append(object())
        e.remote = {"active": True}
        e._mon_activate("2")
        order = []
        with patch.object(e,"_run_mail",lambda: order.append(e.regs["r"])):
            e._check_monitors()
        self.assertEqual(order, [37])

    def test_fifo_latches_event_and_runs_one_at_a_time(self):
        e = started(self.queued())
        order = []
        run = e._exec
        def log(k, *args):
            state=e.snapshot()
            order.append((k,state["monitor_id"],state["monitor_queue"]))
            return run(k,*args)
        with patch.object(e,"_exec",side_effect=log):
            e._run_chain("1")
        self.assertEqual(order, [("1",None,[]),("6","5",["10"]),("8","5",["10","20"]),
                                 ("11","10",["20"]),("12","10",["20"]),("21","20",[]),("22","20",[]),
                                 ("2",None,[]),("3",None,[]),("4",None,[])])
        self.assertEqual(e.regs,{"r":53,"s":53})
        self.assertEqual([m["count"] for m in e.mons],[1,1,1])

    def test_later_trigger_does_not_jump_ahead_of_pending_handler(self):
        cfg = self.queued()
        ns = nodes(cfg)
        ns["10"]["data"]["cond"],ns["20"]["data"]["cond"] = ns["20"]["data"]["cond"],ns["10"]["data"]["cond"]
        e = started(cfg)
        with patch.object(e,"_run_handler",wraps=e._run_handler) as run:
            e._run_chain("1")
        self.assertEqual([call.args[0] for call in run.call_args_list],["5","20","10"])
        self.assertEqual(e.regs["s"],42)

    def test_queue_cleanup_on_stop_and_failure(self):
        for interrupt in (engine.Stopped(),engine.RunError("失败"),inputq.Aborted()):
            e = started(self.queued())
            run = e._exec
            def interrupt_first(k,*args):
                if k=="6":
                    self.assertEqual(e.snapshot()["monitor_queue"],["10"])
                    raise interrupt
                return run(k,*args)
            with patch.object(e,"_exec",side_effect=interrupt_first), self.assertRaises(type(interrupt)):
                e._run_chain("1")
            self.assertFalse(e.in_handler or e._monitor_queue or e._monitor_seen or e._monitor_id)
            self.assertEqual(e.regs,{"r":0,"s":0})

    def test_main_wait_frozen_and_new_hits_during_handler_wait(self):
        cfg = example()
        self.output(cfg)
        ns = nodes(cfg)
        ns["2"]["data"]["sec"] = .35
        cfg["instruments"][0]["output"][0]["props"].update({"读取方式":"单次读取","采样间隔(ms)":200})
        ns["5"]["data"]["cond"]["items"][0].update(ref="o",value="1")
        ns["6"]=node("wait",8,sec=.5,errmon="errorFlow")
        ns["10"]=node("monitor",11,12,trig="满足条件",cond=cond(),**{"from":"2","to":"2"})
        ns["10"]["data"]["cond"]["items"][0].update(ref="o",value="2")
        ns["11"]=node("reg_set",12,ref="r",src="固定值",value="67",errmon="errorFlow")
        ns["12"]=node("monitor_end")
        e=started(cfg)
        def read(*_):
            return 2 if e._monitor_id == "5" else (1 if not e.mons[0]["count"] else 0)
        with patch("velo.controls.read_once",side_effect=read):
            start = time.monotonic()
            e._run_chain("1")
            self.assertAlmostEqual(e.clock()-start, .35, delta=.15)
            self.assertGreaterEqual(time.monotonic()-start, .85)
        self.assertEqual([m["count"] for m in e.mons],[1,1])
        self.assertEqual(e.regs["s"],67)

    def test_monitor_first_write_has_priority(self):
        cfg=example()
        cfg["instruments"]=[instrument()]
        ns=nodes(cfg)
        del ns["9"]
        ns["10"] = node("reg_set",8,ref="r",src="固定值",value="1",errmon="errorFlow")
        for k,target in (("2",3),("3",4),("6",7),("7",10)):
            ns[k]=node("set_input",target,ref="v",src="列表下一个值",errmon="errorFlow")
        e=started(cfg)
        e.interval=2
        now=[100.]
        calls=[]
        def advance(t):
            now[0]+=max(t,1e-12)
        def send(*args,**kw):
            calls.append((e.node,round(now[0],2)))
        with patch.object(engine.time,"monotonic",lambda:now[0]),patch.object(engine.time,"sleep",advance), \
             patch.object(e.ctx,"write_input",side_effect=send):
            e._run_chain("1")
        self.assertEqual(calls,[("6",100),("7",102),("2",102),("3",104)])

    def test_no_nested_failure_monitor(self):
        cfg=example()
        ns=nodes(cfg)
        ns["10"]=node("monitor",11,11,mtype="报错",trig="流程触发")
        ns["11"]=node("monitor_end")
        ns["2"]["data"]["errmon"]="10"
        prepare(cfg)
        ns["6"]["data"]["errmon"]="10"
        with self.assertRaisesRegex(RuntimeError,"不能调用出错监控器"):
            prepare(cfg)
        ns["6"]=node("calc",8,None,7,a="1",b="0",op="除 A÷B",errmon="errorFlow")
        wires(ns,6,(5,1))
        ns["7"]=node("reg_set",8,ref="r",src="固定值",value="66",errmon="10")
        with self.assertRaisesRegex(RuntimeError,"不能调用出错监控器"):
            prepare(cfg)
        ns["7"]["data"]["errmon"]="errorFlow"
        e=started(cfg)
        e._run_chain("1")
        self.assertEqual(e.regs["s"],66)

    def test_graph_interruption(self):
        cfg=example()
        self.output(cfg,"谱图")
        nodes(cfg)["5"]["data"].update(trig="图形稳定",ref="o")
        e=started(cfg)
        m=e.mons[0]
        for failure in (objects.ObjError("图形丢失"),None):
            m["graph"].clear()
            with patch.object(e.ctx,"graph_frame",side_effect=[1,failure,1,1,1]):
                for sec in (0,4,6,10,11):
                    with patch.object(e,"clock",return_value=sec):
                        self.assertEqual(bool(e._mon_hit(m,False)),sec==11)

    def test_limit(self):
        cfg=example()
        d=nodes(cfg)["5"]["data"]
        for value in ("-1",0,"0","0.5","2.5","1e309",True,"NaN","1.00000000000000001"):
            d["max"]=value
            with self.assertRaisesRegex(RuntimeError,"正整数"):
                prepare(cfg)
        for value,limit in (("",1000),(None,1000),("3",3),(7,7)):
            d["max"]=value
            self.assertEqual(started(cfg).mons[0]["max"],limit)

    def test_mixed_sampling_warning_only(self):
        from velo import server
        cfg=example()
        self.output(cfg)
        ns=nodes(cfg)
        compare=dict(ref="@1",cmp="=",rhs="输出参数",ref2="o")
        ns["2"]=node("branch",3,4,cond={"items":[{"items":[compare]}]},errmon="errorFlow")
        ns["10"]=node("read_output",ref="o")
        ns["11"]=node("calc",b="0")
        ns["11"]["inputs"]["input_2"]=link(10)
        ns["2"]["inputs"]["input_2"]=link(11)
        e=started(cfg)
        self.assertEqual(len(e.ctx.flow_warnings),1)
        self.assertIn("温度",e.ctx.flow_warnings[0])
        with patch.object(inputq.Hotkey,"set"):
            app=server.create_app("local-test",None)
            check=next(route.endpoint for route in app.routes if route.path=="/api/run/check")
            self.assertEqual(check(server.RunReq(config=cfg,flow="F")),{"ok":True,"warnings":e.ctx.flow_warnings})
        # 起点处理后重取数据线输入，再独立读条件的比较端。
        with patch.object(e.ctx,"read_output",side_effect=[20.,20.,21.]) as read:
            e._run_chain("1")
            self.assertEqual(read.call_count,3)
        compare["ref2"]="@1"
        self.assertFalse(prepare(cfg).ctx.flow_warnings)
        compare["ref2"]="o"
        ns["2"]["inputs"]["input_2"]=link(9)
        ns["2"]["inputs"]["input_2"]["connections"].extend(link(11)["connections"])
        self.assertEqual(len(prepare(cfg).ctx.flow_warnings),1)
        ns["2"]["inputs"]["input_2"]=link(9)
        self.assertFalse(prepare(cfg).ctx.flow_warnings)


if __name__=="__main__":
    unittest.main()
