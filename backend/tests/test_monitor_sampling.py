"""实线程、模拟底层读写。覆盖监控失效、停止清队列、短路和弹窗来源。"""
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np

from test_1219 import flow, started, nodes, node, inputq, controls, objects, fixtures
from velo import errwatch, monitoring, vision


def item(ref, value="1"):
    return dict(ref=ref, cmp="=", value=value)


def combined(logic="或", first="o", second="o1"):
    cfg = flow(.12, 2)
    ns = nodes(cfg)
    for k in ("10", "11", "12"):
        del ns[k]
    ns["5"]["data"]["cond"] = {"logic":logic,"items":[item(first), item(second)]}
    cfg["settings"] = {"retries":0}
    return cfg


class MonitorSampling(unittest.TestCase):
    def tearDown(self):
        inputq.reset()

    def test_lost_hwnd_preserves_other_alarm(self):
        cfg = flow(.15, 2)
        cfg["instruments"][0]["output"][1]["props"]["形式"] = "谱图"
        nodes(cfg)["10"]["data"].update(trig="图形稳定", ref="o1")
        e = started(cfg)
        release = threading.Event()
        execute = e._exec
        def windows(*args):
            self.assertTrue(release.wait(2))
            return [0x7ffffffe]
        def atomic(k, *args):
            if k == "6":
                self.assertEqual(e.snapshot()["monitor_id"], "5")
                release.set()
                with e._hub.cv:
                    self.assertTrue(e._hub.cv.wait_for(lambda: "10" in e._hub.notices, timeout=1))
            return execute(k, *args)
        with patch.object(objects.Ctx,"_windows_for",windows), patch.object(e,"_exec",atomic), \
             patch.object(controls,"read_once",side_effect=lambda *a:int(not e.regs["r"])):
            e._run_chain("1")
        self.assertEqual(e.regs, {"r":37, "s":37})
        self.assertTrue(any("#10 采样失败" in x["msg"] for x in e.logs))
        self.assertEqual([m["count"] for m in e.mons], [1,0])

    def test_blocked_reads_do_not_starve_fifth_alarm_or_final_check(self):
        e = started(flow(.55,5))
        release = threading.Event()
        handled = threading.Event()
        execute = e._exec
        def read(ctx, o, *_):
            if o["id"] == "o4":
                return int(not handled.is_set())
            release.wait(3)
            return 1
        def action(k, *args):
            if k == "41":
                handled.set()
            return execute(k, *args)
        with patch.object(monitoring,"STEP_TIMEOUT",.35), patch.object(controls,"read_once",read), \
             patch.object(e,"_exec",action), patch.object(objects.Ctx,"bind_homes"), patch.object(inputq,"keep_awake"):
            try:
                e.start(e.ctx.cfg, "F")
                self.assertTrue(handled.wait(.3))
                e.thread.join(1.2)
                self.assertEqual(e.status, "finished")
                self.assertEqual(e.regs["s"],44)
                self.assertEqual(sum("单次后台采样超过" in x["msg"] for x in e.logs),4)
            finally:
                release.set()
                e.thread.join(2)

    def test_timeout_recovery_and_late_value_discard(self):
        e = started(flow(.52))
        reads = []
        def read(*args):
            reads.append(1)
            if len(reads)==1:
                time.sleep(.16)
                return 1
            return 0
        with patch.object(monitoring,"STEP_TIMEOUT",.09), patch.object(controls,"read_once",read):
            e._run_chain("1")
        self.assertGreaterEqual(len(reads),2)
        self.assertEqual(e.mons[0]["count"],0)
        self.assertTrue(any("恢复采样" in x["msg"] for x in e.logs))

    def test_monitor_short_circuit_and_failed_left(self):
        for logic, first, expected in [("或",1,True), ("且",0,False), ("或",objects.ObjError("断读"),False),
                                       ("或",TimeoutError("超时"),False)]:
            with self.subTest(logic=logic,first=first):
                cfg = combined(logic)
                e = started(cfg)
                calls=[]
                def read(ctx, o, *_):
                    calls.append(o["id"])
                    if isinstance(first, Exception):
                        raise first
                    return first
                with patch.object(controls,"read_once",read):
                    e._run_chain("1")
                self.assertEqual(set(calls),{"o"})
                self.assertEqual(bool(e.mons[0]["count"]),expected)
                self.assertEqual(any("采样失败" in x["msg"] for x in e.logs),isinstance(first, Exception))

    def test_nested_and_register_short_circuit(self):
        cfg=combined()
        d=nodes(cfg)["5"]["data"]
        d["cond"]={"logic":"或","items":[item("r","0"),{"logic":"且","items":[item("o"),item("o1")]}]}
        e=started(cfg)
        calls=[]
        def read(ctx,o,*_):
            calls.append((o["id"],e.regs["r"]))
            return 0.
        with patch.object(controls,"read_once",read):
            e._run_chain("1")
        self.assertEqual(e.regs["s"],37)
        self.assertTrue(calls)
        self.assertEqual(set(calls),{("o",37)})

    def test_foreground_order_timeout_and_error_port(self):
        for kind in ("branch","wait","while"):
            e=started(combined())
            cond={"logic":"或","items":[item("o"),item("o1")]}
            d=dict(cond=cond,mode="满足条件",max="2")
            e.nodes["2"]=node(kind,**d)
            call={"branch":e._branch,"wait":e._wait,"while":lambda d,n:e._while(n,d)}[kind]
            with patch.object(e.ctx,"read_output",side_effect=objects.ObjError("读取失败")) as read:
                self.assertEqual(call(d,"2"),"读取失败")
                read.assert_called_once()
            with patch.object(e.ctx,"read_output",side_effect=[1]) as read:
                self.assertIn(call(d,"2"),["是","满足","循环体"])
                read.assert_called_once()
            if kind=="wait":
                now=[0.]
                e.clock=lambda:now[0]
                def late(*args):
                    now[0]+=3
                    return 0.
                with patch.object(e.ctx,"read_output",side_effect=late) as read:
                    self.assertEqual(call(d,"2"),"超时")
                    read.assert_called_once()

    def test_skipped_lazy_wire_never_samples_instrument(self):
        cfg=combined()
        ns=nodes(cfg)
        del ns["5"],ns["6"],ns["8"]
        ns["2"]=node("branch",3,4,errmon="errorFlow",
                     cond={"logic":"或","items":[item("r","0"),item("@1")]})
        ns["7"]=node("read_output",ref="o")
        ns["2"]["inputs"]["input_2"]=fixtures.link(7)
        e=started(cfg)
        with patch.object(e.ctx,"read_output",side_effect=AssertionError("不应读取")) as read:
            e._run_chain("1")
            read.assert_not_called()

    def test_stop_discards_queued_reads_and_following_operands(self):
        cfg=flow(8,8)
        nodes(cfg)["5"]["data"]["cond"]={"logic":"且","items":[item("o"),item("o7")]}
        e=started(cfg)
        entered,release=threading.Event(),threading.Event()
        calls=[]
        def read(ctx,o,*args):
            calls.append(o["id"])
            if len(calls)>=4:
                entered.set()
            release.wait(3)
            return 1
        with patch.object(controls,"read_once",read), patch.object(objects.Ctx,"bind_homes"), \
             patch.object(inputq,"keep_awake"):
            try:
                e.start(cfg,"F")
                self.assertTrue(entered.wait(1))
                hub=e._hub
                e.stop()
                before=calls.copy()
                self.assertTrue(hub.closed)
                self.assertFalse(hub.tasks or hub.requests or hub.values or e.snapshot()["monitor_queue"])
                e.thread.join(1)
                self.assertEqual(e.status,"stopped")
                e._prepare(fixtures.example(),"F",None,False)
            finally:
                release.set()
                e.thread.join(1)
            for thread in hub.workers:
                thread.join(1)
            self.assertEqual(calls,before)
            self.assertNotIn("o7",calls)
            self.assertFalse(e.values or e.snapshot()["parameters"] or hub.requests)
            self.assertEqual(e.regs,{"r":0,"s":0})

    def test_pending_alarm_is_removed_before_main_operation_returns(self):
        e=started(flow(1))
        entered, release=threading.Event(),threading.Event()
        execute=e._exec
        def action(k,*args):
            if k=="2":
                entered.set()
                release.wait(2)
            return execute(k,*args)
        with patch.object(controls,"read_once",side_effect=lambda *_:int(entered.is_set())), patch.object(e,"_exec",action), \
             patch.object(objects.Ctx,"bind_homes"), patch.object(inputq,"keep_awake"):
            try:
                e.start(e.ctx.cfg,"F")
                self.assertTrue(entered.wait(1))
                self.assertTrue(e._hub.signal.wait(1))
                self.assertEqual(e.snapshot()["monitor_queue"],["5"])
                e.stop()
                self.assertEqual(e.snapshot()["monitor_queue"],[])
                self.assertFalse(e._hub.values)
            finally:
                release.set()
                e.thread.join(2)
        self.assertEqual(e.status,"stopped")
        self.assertEqual(e.regs["r"],0)

    def test_crash_monitor_handler_can_continue(self):
        cfg=flow(.12)
        cfg["instruments"][0]["error"]=[dict(id="err",name="进程",props={"触发类型":"崩溃"})]
        nodes(cfg)["5"]["data"].update(trig="报错对象",err="err",mtype="报错")
        e=started(cfg)
        with patch.object(errwatch.ErrWatch,"check",side_effect=lambda *_:None if e.regs["r"] else "进程消失"):
            self.assertEqual(e._run_chain("1"),"end")
        self.assertEqual(e.regs["r"],37)

    def test_monitor_ocr_does_not_wait_for_foreground_engine(self):
        e=started(flow(.05))
        image=np.full((30,80,3),230,dtype=np.uint8)
        def read(*args):
            return int(vision.ocr(image)[0])
        def model(*args,**kwargs):
            return SimpleNamespace(txts=["0"],scores=[1.])
        with patch.object(vision,"_background_ocr",vision.queue.LifoQueue(2)), \
             patch.object(vision,"_new_ocr",return_value=model),patch.object(controls,"read_once",read), \
             patch.object(monitoring,"STEP_TIMEOUT",.25),vision._ocr_lock:
            vision._background_ocr.put(None)
            e._run_chain("1")
        self.assertEqual([x["value"] for x in e.snapshot()["parameters"] if x["id"]=="o"][-1],0)

    def test_popup_rechecks_changed_pixels_title_and_reopened_window(self):
        watch=errwatch.ErrWatch(started(flow()).ctx)
        main=SimpleNamespace(pid=3)
        popups=[dict(hwnd=1,title="Status")]
        err={"props":{"触发类型":"弹窗关键字","关键字":"Error"}}
        img=np.full((16,24,3),110,dtype=np.uint8)
        def recognize(frame):
            return [("Error" if frame[0,0,0]==111 else "Normal", (0,0,4,4), 1.)]
        with patch.object(watch,"_main",return_value=main),patch.object(errwatch.window,"popups",return_value=popups), \
             patch.object(errwatch.window,"info",return_value=main),patch.object(errwatch.capture,"print_window",return_value=img), \
             patch.object(vision,"ocr_boxes",side_effect=recognize) as ocr:
            self.assertIsNone(watch.check(err,{}))
            self.assertIsNone(watch.check(err,{}))
            self.assertEqual(ocr.call_count,1)
            img[0,0,0]=111
            self.assertTrue(watch.check(err,{}))
            self.assertTrue(watch.check(err,{}))
            self.assertEqual(ocr.call_count,2)
            img[0,0,0]=110
            self.assertIsNone(watch.check(err,{}))
            popups[0]["title"]="State"
            self.assertIsNone(watch.check(err,{}))
            self.assertEqual(ocr.call_count,4)
            saved=popups.pop()
            self.assertIsNone(watch.check(err,{}))
            self.assertFalse(watch._popup_cache)
            popups.append(saved)
            self.assertIsNone(watch.check(err,{}))
            self.assertEqual(ocr.call_count,5)

    def test_parameter_history_orders_delayed_reads_and_keeps_repeated_writes(self):
        e=started(flow())
        with patch.object(controls,"read_once",return_value=0.), \
             patch.object(e.ctx,"read_output",return_value=42.),patch.object(e.ctx,"write_input",return_value="25"):
            e._start_sampling()
            try:
                e._mon_activate("2")
                with e._hub.cv:
                    self.assertTrue(e._hub.cv.wait_for(lambda: len(e._hub.values)>0, timeout=1))
                    self.assertEqual(e._read("o",{}),42.)
                    before=e.snapshot()["seq"]
                    e.nodes["99"]=node("set_input",ref="v",src="固定值",value="25")
                    for _ in range(2):
                        e._exec("99",e.nodes["99"])
                    e._drain_samples()
            finally:
                e._hub.close()
        history=e.snapshot()["parameters"]
        self.assertEqual([x["value"] for x in history],[0.,42.,"25","25"])
        self.assertEqual([x["value"] for x in e.snapshot(before)["parameters"]],[0.,"25","25"])
        self.assertEqual(e.snapshot(e.snapshot()["seq"])["parameters"],[])
        e._prepare(flow(),"F",None,False)
        self.assertFalse(e.snapshot()["parameters"])

    def test_background_samples_are_not_coalesced(self):
        e=started(flow())
        with patch.object(controls,"read_once",side_effect=[0.,42.,25.,25.]):
            e._start_sampling()
            try:
                e._mon_activate("2")
                with e._hub.cv:
                    self.assertTrue(e._hub.cv.wait_for(lambda: len(e._hub.values)>=3, timeout=2))
                    e._drain_samples()
            finally:
                e._hub.close()
        self.assertEqual([x["value"] for x in e.snapshot()["parameters"][:3]],[0.,42.,25.])

    def test_notification_rereads_outputs_without_attaching_inputs(self):
        e=started(flow())
        e._record_parameter("v","private-input","写入")
        e._record_parameter("o",12345.,"读取")
        notice=dict(name="报告",props={},outList=["o","v"],shotList=["v"])
        inst=e.ctx.cfg["instruments"][0]
        with patch.object(e.ctx,"read_output",side_effect=[42.,objects.ObjError("断读")]) as read, \
             patch.object(e.ctx,"_locate_box",side_effect=AssertionError("输入对象不能用作通知截图")):
            success,failed=[e.notification_content(notice,inst,"test")[1] for _ in range(2)]
            self.assertEqual([call.args[0]["id"] for call in read.call_args_list],["o","o"])
        self.assertIn("42",success)
        self.assertIn("读取失败",failed)
        self.assertNotIn("温度：42",failed)
        for text in (success,failed):
            self.assertNotIn("private-input",text)
            self.assertNotIn("12345",text)
            self.assertNotIn("本次运行最后写入",text)

    def test_popup_failure_never_uses_occluded_screen(self):
        watch=errwatch.ErrWatch(started(flow()).ctx)
        main=SimpleNamespace(pid=3)
        popups=[dict(hwnd=1,title="Status"),dict(hwnd=2,title="Status")]
        err={"props":{"触发类型":"弹窗关键字","关键字":"Error"}}
        with patch.object(watch,"_main",return_value=main),patch.object(errwatch.window,"popups",return_value=popups), \
             patch.object(errwatch.capture,"grab_window",side_effect=AssertionError("禁止屏幕回退")), \
             patch.object(errwatch.window,"info",return_value=main), patch.object(vision,"ocr_boxes",return_value=[("Error",None,1)]) as ocr:
            with patch.object(errwatch.capture,"print_window",side_effect=[None,np.zeros((8,8,3))]):
                with self.assertRaises(objects.ObjError):
                    watch.check(err,{})
            ocr.assert_not_called()
            with patch.object(errwatch.capture,"print_window",side_effect=[None,np.ones((8,8,3))*100]):
                self.assertTrue(watch.check(err,{}))
            ocr.assert_called_once()


if __name__ == "__main__":
    unittest.main()
