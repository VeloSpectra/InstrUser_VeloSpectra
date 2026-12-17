"""离线回归。python -B tests/test_phase1.py，不移动鼠标、不读真实邮箱。"""
import json
import numpy as np
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from velo import engine, inputq, objects, window
from velo.errwatch import ErrWatch


def node(t, *targets, **data):
    return {"name": t, "data": data, "inputs": {}, "outputs": {
        f"output_{i}": {"connections": [{"node": str(z), "output": "input_1"}] if z else []}
        for i, z in enumerate(targets, 1)}}


def link(src, port=2):
    return {"connections": [{"node": str(src), "input": f"output_{port}"}]}


def config(nodes):
    return {"flow": {"drawflow": {"F": {"data": nodes, "step_interval_s": 0.5}}},
            "registers": [{"id": "r", "name": "值"}]}


def sample():
    return {"1": node("start", 2), "2": node("end")}


def instrument():
    return {"name": "A", "id": "a", "props": {"窗口": {"title": "A", "process": "p", "cls": "c"}},
            "page": [{"id": "home", "name": "主页","props":{"类型":"主页","特征图":"mock"}}],
            "input": [{"id": "v", "name": "温度", "values": ["20", "25", "30"],
                       "props": {"所在页面": "home", "标签图": "mock", "输入框位置_offset": {"w": 20}}}]}


class Phase1(unittest.TestCase):
    def setUp(self):
        self.e = engine.Engine()
        self.addCleanup(inputq.reset)
        self.addCleanup(inputq.emergency.clear)
        # 任何意外的键鼠或截图调用都是失败
        for module, name in [(inputq,"click"), (inputq,"keys"), (inputq,"type_text"),
                             (objects.capture,"grab_window"), (engine.mailer,"send_async")]:
            p = patch.object(module, name, side_effect=AssertionError("测试禁止外部操作"))
            p.start()
            self.addCleanup(p.stop)

    def test_saved_samples(self):
        for f in HERE.glob("*_config.json"):
            with self.subTest(f=f.name):
                cfg = json.loads(f.read_bytes())
                self.e.preflight(cfg, next(iter(cfg["flow"]["drawflow"])))

    def test_missing_edge_duplicate_edge_start(self):
        for start in [node("start"), node("start",99)]:
            with self.assertRaises(RuntimeError):
                self.e.start(config({"1":start}), "F")
        ns = sample()
        ns["1"]["outputs"]["output_1"]["connections"] *= 2
        with self.assertRaisesRegex(RuntimeError, "只能连接"):
            self.e.start(config(ns), "F")
        with self.assertRaisesRegex(RuntimeError, "只有一个"):
            self.e.start(config({**sample(),"3":node("start",2)}), "F")
        self.assertIsNone(self.e.thread)

    def test_empty_nested_condition(self):
        ns = {**sample(), "3":node("branch",cond={"logic":"或","items":[{"items":[]}]})}
        with self.assertRaisesRegex(RuntimeError, "条件组不能为空"):
            self.e.preflight(config(ns), "F")

    def test_no_exit(self):
        ns = {"1":node("start",2),"2":node("reg_set",2,ref="r",src="固定值",value="1")}
        with self.assertRaisesRegex(RuntimeError,"没有出口"):
            self.e.preflight(config(ns), "F")

    def test_invalid_break(self):
        with self.assertRaisesRegex(RuntimeError,"不在循环"):
            self.e.preflight(config({**sample(),"2":node("break")}),"F")

    def test_direct_register_conditions(self):
        compare = {"ref":"r", "cmp":"<", "rhs":"输出参数", "ref2":"limit"}
        group = {"items":[compare, {"items":[{"ref":"text","cmp":"等于","value":"001"},
                                             {"ref":"ready","cmp":"=","value":"1"}]}]}
        ns = {"1":node("start",2), "2":node("while",3,4,cond=group,errmon="errorFlow"),
              "3":node("reg_set",2,ref="r",src="固定值",value="3"),
              "4":node("branch",5,6,cond=group,errmon="errorFlow"),
              "5":node("end"),"6":node("end"),
              "7":node("monitor",8,trig="满足条件",mtype="报错",cond=group),
              "8":node("monitor_end")}
        cfg = config(ns)
        cfg["registers"] = [dict(id=rid,name=rid,props={"数据类型":kind,"初始值":v})
                            for rid,kind,v in [("r","数值",0),("limit","数值",3),
                                               ("text","文本","001"),("ready","布尔",True)]]
        self.e._prepare(cfg,"F",None,False)
        e = self.e
        self.assertEqual(e._mon_hit({"d":ns["7"]["data"]},False),"满足条件")
        self.assertFalse(e._cond(dict(ref="text",cmp="等于",value="1"),{}))
        self.assertTrue(e._cond(dict(ref="ready",cmp="≠",value="0"),{}))
        with patch.object(e, "_sleep"):
            self.assertEqual(e._while("2",ns["2"]["data"]),"循环体")
            e._exec("3",ns["3"])
            self.assertEqual(e._while("2",ns["2"]["data"]),"完成")
        self.assertEqual(e._branch(ns["4"]["data"],"4"),"否")
        self.assertIsNone(e._mon_hit({"d":ns["7"]["data"]},False))
        for typ in ("数值数组","数值表格"):
            cfg["registers"][1]["props"]={"数据类型":typ,"初始值":[]}
            with self.assertRaisesRegex(RuntimeError,"条件需要单个值"):
                e.preflight(cfg,"F")
        cfg["registers"].pop(1)
        with self.assertRaisesRegex(RuntimeError,"不存在"):
            e.preflight(cfg,"F")

    def test_register_wait_refresh_and_legacy(self):
        for mode in ("输出满足条件","满足条件"):
            cond = {"items":[{"ref":"r","cmp":"=","value":"1"}]}
            ns = {"1":node("start",2), "2":node("wait",3,mode=mode,max="5",cond=cond,errmon="errorFlow"),
                  "3":node("end")}
            e = self.e
            e._prepare(config(ns),"F",None,False)
            def update(_):
                e._exec("4",node("reg_set",ref="r",src="固定值",value="1"))
            with patch.object(e,"_sleep",side_effect=update) as sleep:
                self.assertEqual(e._wait(ns["2"]["data"],"2"),"满足")
                sleep.assert_called_once()
            self.assertEqual(e._mon_hit({"d":dict(trig=mode,cond=cond)},False),"满足条件")

    def test_register_mixed_conditions(self):
        cfg = self.while_config()
        cfg["flow"]["drawflow"]["F"]["data"]["2"]["data"]["cond"] = {"items":[
            {"ref":"y","cmp":">","rhs":"输出参数","ref2":"r"},
            {"ref":"r","cmp":"<","rhs":"输出参数","ref2":"y"}]}
        self.e._prepare(cfg,"F",None,False)
        with patch.object(self.e.ctx,"read_output",return_value=1) as read:
            self.assertTrue(self.e._cond(self.e.nodes["2"]["data"]["cond"],{},"2"))
            read.assert_called_once()
        with patch.object(self.e,"_din",return_value=1):
            self.assertTrue(self.e._cond(dict(ref="@1",cmp=">",rhs="输出参数",ref2="r"),{},"2"))
            self.assertTrue(self.e._cond(dict(ref="r",cmp="<",rhs="输出参数",ref2="@1"),{},"2"))

    def test_dynamic_data_ports(self):
        cond = {"items": [{"items": [{"ref":"@3","cmp":">","rhs":"输出参数","ref2":"@1"}]}]}
        for t in ("wait", "while", "branch"):
            n = node(t, mode="输出满足条件", nin="4", cond=cond)
            self.assertEqual(engine.din_names(n), ["数据1", "", "数据3"])
        for mode in ("固定时间", "图形稳定", "页面出现"):
            self.assertEqual(engine.din_names(node("wait", mode=mode, cond=cond)), [])
        self.assertEqual(engine.din_names(node("reg_set", src="固定值")), [])
        self.assertEqual(engine.din_names(node("mail_reply", nin="0")), [])
        self.assertEqual(engine.din_names(node("mail_reply")), ["数据1", "数据2"])
        self.assertEqual(len(engine.din_names(node("mail_reply", nin="8"))), 8)
        ns = {"1":node("start",2), "2":node("branch",3,4,cond=cond,nin="4",errmon="errorFlow"),
              "3":node("reg_set",4,ref="r",src="固定值",value="5"), "4":node("end"),
              "5":node("const",value="1"), "6":node("const",value="2")}
        ns["2"]["inputs"] = {"input_2":link(5,1),"input_3":link(99),"input_4":link(6,1)}
        ns["3"]["inputs"]["input_2"] = link(99)
        self.e._prepare(config(ns),"F",None,False)
        self.assertEqual(self.e._branch(ns["2"]["data"],"2"),"是")
        del ns["2"]["inputs"]["input_4"]
        with self.assertRaisesRegex(RuntimeError,"@3 没有连线"):
            self.e.preflight(config(ns),"F")

    def test_data_cycle(self):
        ns = {**sample(),"3":node("calc",b="1"),"4":node("calc",b="1")}
        ns["3"]["inputs"]["input_2"] = link(4)
        ns["4"]["inputs"]["input_2"] = link(3)
        with self.assertRaisesRegex(RuntimeError,"成环"):
            self.e.preflight(config(ns),"F")

    def test_from_selected_needs_snapshot(self):
        ns = {"1":node("start",2),"2":node("reg_get",3,ref="r"),
              "3":node("reg_set",4,ref="r"),"4":node("end")}
        ns["2"]["inputs"]["input_1"] = link(1,1)
        ns["3"]["inputs"]["input_2"] = link(2)
        self.e.preflight(config(ns),"F")
        with self.assertRaisesRegex(RuntimeError,"尚未执行"):
            self.e.preflight(config(ns),"F","3")

    def test_bad_register_and_missing_object(self):
        ns={**sample(), "3":node("reg_get",ref="not_a_register"),"4":node("read_output",ref="gone")}
        with self.assertRaisesRegex(RuntimeError,"对象不存在"):
            self.e.preflight(config(ns),"F")

    def test_window_ambiguity(self):
        rule = instrument()["props"]["窗口"]
        a = SimpleNamespace(**rule,hwnd=1,pid=10)
        b = SimpleNamespace(title="B",cls="c",process="p",hwnd=2,pid=11)
        with patch.object(window, "list_windows",return_value=[b]):
            with self.assertRaises(LookupError):
                window.resolve(rule)
        with patch.object(window, "list_windows",return_value=[a,a]):
            with self.assertRaisesRegex(LookupError,"多个窗口"):
                window.resolve(rule)
        with patch.object(window,"list_windows",return_value=[b,a]):
            self.assertEqual(window.resolve(rule).hwnd,1)

    def test_window_reuse_and_crash(self):
        i=instrument()
        i["props"]["窗口"]=dict(pid=101,created=1.)
        ctx=objects.Ctx({"instruments":[i]})
        with patch.object(window,"process_stamp",return_value=1.) as stamp, patch.object(
                window,"process_windows",return_value=[SimpleNamespace(hwnd=11)]), patch.object(
                window,"identity",return_value=(101,1,"c",1.)):
            self.assertEqual(ctx.inst_hwnd(i),11)
            stamp.return_value=2.
            self.assertIn("PID 已被复用",ErrWatch(ctx)._crashed(i))

    def test_duplicate_binding(self):
        i=instrument()
        j={"id":"b","name":"B","page":[dict(i["page"][0],id="other")]}
        ctx=objects.Ctx({"instruments":[i,j]})
        ctx.require_instrument(i)
        ctx.require_instrument(j)
        img=np.full((80,120,3),80,np.uint8)
        with patch.object(window,"process_stamp",return_value=1.),patch.object(window,"verify_owner"),patch.object(
                window,"process_windows",return_value=[SimpleNamespace(hwnd=11,pid=101)]),patch.object(
                ctx,"_background",return_value=img),patch.object(ctx,"img",return_value=img):
            with self.assertRaisesRegex(objects.ObjError,"同一进程"):
                ctx.bind_homes()
            self.assertFalse(ctx._processes)

    def test_invalid_number_or_page(self):
        i=instrument()
        ctx=objects.Ctx({"instruments":[i]})
        for value in ("Error 17","1e999","NaN","12.0 mm"):
            with self.assertRaises(objects.ObjError):
                ctx.write_input(i["input"][0],i,value)
        with patch.object(ctx,"_windows_for",return_value=[11]),self.assertRaises(objects.ObjError):
            ctx.find_page(i["page"][0],i,True)

    def test_failed_write_does_not_replay_and_explicit_restart_resets_cursor(self):
        ns={"1":node("start",2),"2":node("set_input",3,ref="v",src="列表下一个值",errmon="4"),
            "3":node("end"),"4":node("monitor",5,None,trig="流程触发"),"5":node("monitor_end")}
        cfg=dict(config(ns),instruments=[instrument()])
        calls=[]
        def write(ctx,o,i,value,verify):
            calls.append(value)
            if len(calls)==1:
                raise objects.ObjError("模拟第一次写入失败")
        with patch.object(objects.Ctx,"write_input",write):
            self.e._prepare(cfg,"F",None,False)
            self.e.interval=0
            self.e._init_monitors()
            with self.assertRaisesRegex(engine.RunError,"未重新发送"):
                self.e._run_chain("1")
            self.assertEqual(calls,["20"])
            self.e._exec("2",ns["2"])
            self.e._exec("2",ns["2"])
            self.e._prepare(cfg,"F",None,False)
            self.e._exec("2",ns["2"])
        self.assertEqual(calls,["20","20","25","20"])

    def test_typed_constant_data_line(self):
        ns={"1":node("start",2),"2":node("reg_set",3,ref="r"),"3":node("end"),
            "4":node("const",valueType="文本",value="001")}
        ns["2"]["inputs"]["input_2"]=link(4,1)
        cfg=config(ns)
        cfg["registers"][0]["props"]={"数据类型":"文本","初始值":""}
        self.e._prepare(cfg,"F",None,False)
        self.e.interval=0
        self.e._init_monitors()
        self.e._run_chain("1")
        self.assertEqual(self.e.regs["r"],"001")
        self.assertEqual(engine.constant_value({"value":"001"}),1.0)
        self.assertIs(engine.constant_value({"value":"关闭","valueType":"布尔"}),False)
        with self.assertRaises(ValueError):
            engine.constant_value({"value":"abc","valueType":"数值"})
        ns["4"]["data"].update(valueType="布尔",value="1")
        self.assertEqual(self.e._dout("4",0,{}),"001")
        self.e._prepare(cfg,"F",None,False)
        self.assertTrue(self.e._leaf(dict(ref="@1",cmp="=",value="1"),{},"2"))

    def test_command_error_flow_only_once(self):
        ns={"1":node("start",2),"2":node("command",3,4,ref="button",errmon="errorFlow"),
            "3":node("end"),"4":node("end")}
        inst=instrument()
        inst["command"]=[dict(id="button",name="启动",props={"所在页面":"home","按钮标签图_label":"mock"})]
        cfg=dict(config(ns),instruments=[inst])
        self.e._prepare(cfg,"F",None,False)
        self.e.interval=0
        self.e._init_monitors()
        with patch.object(self.e.ctx,"click_command",side_effect=objects.ObjError("未确认")) as sent:
            self.assertEqual(self.e._run_chain("1"),"end")
            sent.assert_called_once()
            self.assertEqual(self.e.node,"4")
        ns["2"]["outputs"]["output_2"]["connections"]=[]
        del ns["4"]
        self.e._prepare(cfg,"F",None,False)
        self.e._init_monitors()
        with patch.object(self.e.ctx,"click_command",side_effect=objects.ObjError("未确认")) as sent:
            with self.assertRaisesRegex(engine.RunError,"未确认.*错误流程出口未连接"):
                self.e._run_chain("1")
            sent.assert_called_once()

    def test_calc_error_route_and_latch(self):
        ns={"1":node("start",2),"2":node("calc",3,None,None,4,op="取余数 A÷B",a="9",b="2",errmon="errorFlow"),
            "3":node("end"),"4":node("end")}
        ns["2"]["inputs"]["input_1"]=link(1,1)
        self.e._prepare(config(ns),"F",None,False)
        self.e._init_monitors()
        self.e._run_chain("1")
        self.assertEqual(self.e.node,"3")
        self.assertEqual(self.e.latch["2"],[4,1])
        self.e.nodes["2"]["data"]["b"]="0"
        self.e._run_chain("1")
        self.assertEqual(self.e.node,"4")
        self.assertNotIn("2",self.e.latch)
        ns["4"]=node("reg_set",3,ref="r")
        ns["4"]["inputs"]["input_2"]=link(2)
        with self.assertRaisesRegex(RuntimeError,"数据来源尚未执行"):
            self.e.preflight(config(ns),"F")
        ns["2"]["inputs"].clear()
        with self.assertRaisesRegex(RuntimeError,"请先连接执行入口"):
            self.e.preflight(config(ns),"F")

    def while_config(self, **settings):
        inst=instrument()
        inst["output"]=[dict(id="y",name="读数",props={"所在页面":"home","标签图":"mock",
            "框位置_offset":{"w":20},"采样方式":"自动","采样间隔(ms)":"200"})]
        cond={"logic":"且","items":[{"ref":"y","cmp":"<","value":"3"},{"ref":"y","cmp":"≥","value":"0"}]}
        ns={"1":node("start",2),"2":node("while",3,4,5,cond=cond,errmon="errorFlow",**settings),
            "3":node("reg_set",2,ref="r",src="固定值",value="11"),"4":node("end"),"5":node("end")}
        return dict(config(ns),instruments=[inst])

    def test_while_resamples_and_error_branch(self):
        for readings, rounds, end, sense in [
                ([0,1,3],2,"4","成立时继续"),([3],0,"4","成立时继续"),
                ([3,0],1,"4","成立时退出"),([0,objects.ObjError("读数失败")],1,"5","成立时继续")]:
            with self.subTest(values=readings):
                self.e._prepare(self.while_config(sense=sense),"F",None,False)
                self.e.interval=0
                self.e._init_monitors()
                with (patch.object(self.e.ctx,"read_output",side_effect=readings) as read, 
                      patch.object(self.e.register_store,"write",return_value=11) as write, 
                      patch.object(self.e,"_sleep")):
                    self.e._run_chain("1")
                    self.assertEqual(write.call_count,rounds)
                    self.assertEqual(read.call_count,len(readings))
                    self.assertEqual(self.e.node,end)
                    self.assertFalse(self.e.loops)

    def test_while_break_and_timeout(self):
        cfg=self.while_config(max="0.02")
        ns=cfg["flow"]["drawflow"]["F"]["data"]
        for do_break in (False,True):
            if do_break:
                ns["3"]=node("break")
                ns["2"]["data"]["max"]="0"
            self.e._prepare(cfg,"F",None,False)
            self.e.interval=0
            self.e._init_monitors()
            with patch.object(self.e.ctx,"read_output",return_value=0) as read:
                self.e._run_chain("1")
                read.assert_called_once()
                self.assertFalse(self.e.loops)
                self.assertEqual(self.e.node,"4" if do_break else "5")

    def test_while_validation(self):
        cfg=self.while_config()
        out=cfg["instruments"][0]["output"][0]["props"]
        out["采样方式"]="流程"
        with self.assertRaisesRegex(RuntimeError,"自动采样"):
            self.e.preflight(cfg,"F")
        out["采样方式"]="自动"
        n=cfg["flow"]["drawflow"]["F"]["data"]["2"]
        n["outputs"]["output_3"]["connections"]*=2
        with self.assertRaisesRegex(RuntimeError,"错误流程.*只能"):
            self.e.preflight(cfg,"F")
        n["outputs"]["output_3"]["connections"].pop()
        n["data"]["cond"]["items"]=[]
        with self.assertRaisesRegex(RuntimeError,"条件组不能为空"):
            self.e.preflight(cfg,"F")

    def test_monitor_does_not_repeat_command(self):
        ns={"1":node("start",2),"2":node("command",3,ref="button",errmon="4"),
            "3":node("end"),"4":node("monitor",5,None,trig="流程触发"),"5":node("monitor_end")}
        inst=instrument()
        inst["command"]=[dict(id="button",name="启动",props={"所在页面":"home","按钮标签图_label":"mock"})]
        self.e._prepare(dict(config(ns),instruments=[inst]),"F",None,False)
        self.e.interval=0
        self.e._init_monitors()
        with patch.object(self.e.ctx,"click_command",side_effect=[objects.ObjError("未确认"),None]) as sent:
            with self.assertRaisesRegex(engine.RunError,"未重新发送"):
                self.e._run_chain("1")
            sent.assert_called_once()

    def test_flow_type_change_after_save(self):
        ns={"1":node("start",2),"2":node("reg_set",3,ref="r"),"3":node("end"),
            "4":node("reg_get",ref="grid")}
        ns["2"]["inputs"]["input_2"]=link(4)
        cfg=config(ns)
        cfg["registers"][0]["props"]={"数据类型":"数值","初始值":"1"}
        cfg["registers"].append(dict(id="grid",name="表格",props={"数据类型":"数值表格","初始值":[[1,2]]}))
        with self.assertRaisesRegex(RuntimeError,"数值表格不能直接接入数值入口"):
            self.e.preflight(cfg,"F")
        cfg["registers"][0]["props"]={"数据类型":"数值表格","初始值":[]}
        self.e.preflight(cfg,"F")

    def test_dropdown_fixed_preflight(self):
        ns={"1":node("start",2),"2":node("set_input",3,ref="v",src="固定值",value="20",errmon="4"),
            "3":node("end"),"4":node("monitor",5,None,trig="流程触发"),"5":node("monitor_end")}
        cfg=dict(config(ns),instruments=[instrument()])
        inp=cfg["instruments"][0]["input"][0]
        inp["props"].update(数据类型="下拉",选项="123\n234",展开列表范围={"w":80,"h":45})
        with self.assertRaisesRegex(RuntimeError,"固定值无效"):
            self.e.preflight(cfg,"F")
        ns["2"]["data"]["value"]="123"
        self.e.preflight(cfg,"F")
        ns["2"]["data"]["src"]="列表下一个值"
        with self.assertRaisesRegex(RuntimeError,"值列表第 1 行"):
            self.e.preflight(cfg,"F")

    def test_large_loop(self):
        i=instrument()
        i["input"]=[dict(i["input"][0],id=str(j),values=list(range(100))) for j in range(4)]
        self.e.ctx=objects.Ctx({"instruments":[i]})
        lp=self.e._new_loop("x",{"refs":list("0123"),"combo":"组合"})
        self.assertEqual(lp.total,100000000)
        lp.i=12345678
        self.assertEqual(list(lp.current.values()),["12","34","56","78"])
        self.assertEqual(self.e._new_loop("x",{"refs":list("0123"),"combo":"配对"}).total,100)

    def test_two_instruments_one_engine(self):
        i = instrument()
        j = {"name":"B", "id":"b", "props":{"窗口":{"title":"B","process":"p","cls":"c"}},
             "page":[{"id":"page_b","name":"主页","props":{"类型":"主页","特征图":"mockB"}}],
             "output":[{"id":"y","name":"读数","props":{"所在页面":"page_b","标签图":"mock","框位置_offset":{"w":20}}}]}
        ns={"1":node("start",2),"2":node("loop",3,6,refs=["v"]),
            "3":node("set_input",4,ref="v",src="当前循环的列表值",errmon="7"),
            "4":node("reg_set",2,ref="r"),"5":node("read_output",None,None,ref="y"),
            "6":node("end"),"7":node("monitor",8,9,trig="流程触发"),"8":node("stop"),"9":node("monitor_end")}
        ns["4"]["inputs"]["input_2"]=link(5)
        cfg=dict(config(ns),instruments=[i,j])
        calls=[]
        def write(ctx,o,inst,value,verify):
            calls.append((inst["id"],value))
        def read(ctx,o,inst):
            calls.append((inst["id"],"read"))
            return len(calls)
        def initialize(ctx,checkpoint):
            self.assertEqual(set(ctx.required),{"a","b"})
            self.assertEqual(calls,[])
        with patch.object(objects.Ctx,"bind_homes",initialize),patch.object(objects.Ctx,"write_input",write), patch.object(objects.Ctx,"read_output",read):
            self.e.start(cfg,"F")
            self.e.thread.join(8)
        self.assertEqual(self.e.status,"finished")
        self.assertEqual(calls,[(inst,value) for v in ["20","25","30"] for inst,value in [("a",v),("b","read")]])
        self.assertEqual(self.e.regs["r"],6)
        with self.assertRaisesRegex(RuntimeError,"列表循环"):
            self.e.preflight(cfg,"F","3")

    def test_break_in_nested_loop(self):
        ns={"1":node("start",2),"2":node("loop",3,6,mode="固定次数",n="2"),
            "3":node("loop",4,2,mode="固定次数",n="2"),"4":node("break"),"6":node("end")}
        self.e.start(config(ns),"F")
        self.e.thread.join(3)
        self.assertEqual(self.e.status,"finished")
        self.assertEqual(sum("跳出循环（第" in entry["msg"] for entry in self.e.logs),2)

    def test_check_api_and_lock(self):
        from velo import server
        from fastapi import HTTPException
        with patch.object(inputq.Hotkey,"set"):
            app=server.create_app("local-test",None)
            actions={route.path:route.endpoint for route in app.routes}
            request=server.RunReq(config=config(sample()),flow="F")
            self.assertTrue(actions["/api/run/check"](request)["ok"])
            self.assertIsNone(app.state.engine.thread)
            app.state.hotkey.on_press()
            self.assertTrue(actions["/api/run/state"]()["emergency"])
            with self.assertRaises(HTTPException):
                actions["/api/run/start"](request)
            self.assertFalse(actions["/api/run/{action}"]("reset-emergency")["emergency"])
            request.config["flow"]["drawflow"]["F"]["data"]["1"]=node("start",404)
            with self.assertRaises(HTTPException):
                actions["/api/run/check"](request)

    def test_remote_requires_allowlist(self):
        cfg = {"flow":{"drawflow":{"邮件命令":{"data":{"1":node("mail_recv",2,recv="n"),"2":node("end")}}}},
               "notifies":[{"id":"n","name":"启动","props":{"方向":"接收","命令":"START"}}]}
        with patch.object(engine.mailer,"Inbox") as inbox,self.assertRaisesRegex(RuntimeError,"允许的发件人"):
            self.e.remote_on(cfg)
        inbox.assert_not_called()

    def test_emergency_prevents_pending_restart(self):
        e=self.e
        cfg=config(sample())
        e.remote={"stop":threading.Event(),"cfg":cfg}
        def issue():
            e._flow_ctl({"act":"启动","flow":"F"})
            e.mailq.append(("1",{},None))
            e.emergency_stop()
            e._check()
        with patch.object(e,"_run_mail",issue),patch.object(e,"_main") as main:
            e._busy=True
            e.thread=threading.Thread(target=e._worker,args=(("mail",),))
            e.thread.start()
            e.thread.join(5)
            main.assert_not_called()
        self.assertFalse(e.running or e.mailq or e.remote or e._next_flow)
        with self.assertRaisesRegex(RuntimeError,"锁定"):
            e.start(cfg,"F")
        inputq.reset()
        with self.assertRaises(inputq.Aborted):
            inputq.check()
        e.reset_emergency()
        e.start(cfg,"F")
        e.thread.join(5)
        self.assertEqual(e.status,"finished")


if __name__ == "__main__":
    unittest.main(verbosity=2)
