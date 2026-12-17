"""1.2.19 实时监控回归。真实线程和时钟，只模拟仪器底层读写。"""
import threading
import time
import unittest
from unittest.mock import patch

from test_monitor_rules import example, started, nodes, node, inputq, engine
import test_monitor_rules as fixtures
from velo import controls, objects, capture
from velo.monitoring import MonitorHub


def flow(seconds=.45, count=1):
    cfg = example()
    ns = nodes(cfg)
    ns["2"]["data"]["sec"] = seconds
    fixtures.ReviewAndQueue.output(cfg)
    out = cfg["instruments"][0]["output"][0]
    out["props"].update({"读取方式":"单次读取", "稳定判据":"不判断", "采样间隔(ms)":200})
    ns["5"]["data"]["cond"]["items"][0].update(ref="o",value="1")
    ns["5"]["data"]["max"] = 3
    for j in range(1,count):
        key, ref = 10*j, "o"+str(j)
        cfg["instruments"][0]["output"].append(dict(out,id=ref,props=dict(out["props"])))
        ns[str(key)] = node("monitor",key+1,key+2,trig="满足条件",max=3,
                            cond={"items":[dict(ref=ref,cmp="=",value="1")]},**{"from":"2","to":"2"})
        ns[str(key+1)] = node("reg_set",key+2,ref="r",src="固定值",value=str(40+j),errmon="errorFlow")
        ns[str(key+2)] = node("monitor_end")
    return cfg


class AsyncMonitors(unittest.TestCase):
    def tearDown(self):
        inputq.reset()

    def test_slow_intervals_release_pool_and_do_not_delay_alarm(self):
        cfg = flow(.45, 8)
        for o in cfg["instruments"][0]["output"][:-1]:
            o["props"].update({"稳定判据":"连续一致","稳定次数":3,"采样间隔(ms)":2000})
        e = started(cfg)
        readers, actions, samples = set(), [], []
        def read(ctx,o,*_):
            readers.add(threading.get_ident())
            samples.append(o["id"])
            return int(o["id"] == "o7" and not e.regs["r"])
        run = e._exec
        def log(k,*args):
            actions.append((k,threading.get_ident(),time.monotonic()-t))
            return run(k,*args)
        with patch.object(controls,"read_once",read), patch.object(e,"_exec",log):
            t = time.monotonic()
            e._run_chain("1")
        self.assertEqual(e.regs, {"r":47,"s":47})
        self.assertFalse(readers & {x[1] for x in actions})
        self.assertEqual({x[1] for x in actions}, {threading.get_ident()})
        self.assertLess(next(x[2] for x in actions if x[0]=="71"), .35)
        # 三次稳定采样需四秒，主流程与快速报警均不等待。
        self.assertLess(next(x[2] for x in actions if x[0]=="2"), .35)
        self.assertLess(time.monotonic()-t, 1.5)
        for o in cfg["instruments"][0]["output"][:-1]:
            self.assertEqual(samples.count(o["id"]), 1)
        self.assertEqual(len(set(samples)),8)

    def test_ordinary_slow_read_does_not_hold_main(self):
        cfg=flow(.35)
        ns=nodes(cfg)
        ns["5"]["data"]["to"]="4"
        e=started(cfg)
        running, released, finished=threading.Event(),threading.Event(),threading.Event()
        actions=[]
        execute=e._exec
        def read(*_):
            if "initial" not in actions:
                actions.append("initial")
            elif not running.is_set():
                running.set()
                self.assertTrue(released.wait(2))
                actions.append("returned")
                finished.set()
            return 0
        def action(k,*args):
            if k=="2":
                self.assertTrue(running.wait(1))
            if k=="3":
                actions.append("main")
                released.set()
                self.assertTrue(finished.wait(1))
            return execute(k,*args)
        with patch.object(controls,"read_once",read),patch.object(e,"_exec",action):
            e._run_chain("1")
        self.assertEqual(actions,["initial","main","returned"])

    def test_register_first_check_precedes_write(self):
        cfg=example()
        ns=nodes(cfg)
        ns["2"]=node("reg_set",3,ref="r",src="固定值",value="52",errmon="errorFlow")
        e=started(cfg)
        e._run_chain("1")
        self.assertEqual(e.mons[0]["count"],1)
        self.assertEqual(e.regs,{"r":52,"s":52})

    def test_no_boundary_or_recheck_wait(self):
        # 只有主流程继续走到下一框才释放后台读取，禁止两个方向互等。
        for phase in ("first","last","recheck"):
            with self.subTest(phase=phase):
                cfg=flow(.15 if phase=="recheck" else 0)
                e=started(cfg)
                running,released,returned=threading.Event(),threading.Event(),threading.Event()
                reads=[]
                execute=e._exec
                def read(*_):
                    reads.append(1)
                    if len(reads)==(1 if phase=="first" else 2):
                        running.set()
                        self.assertTrue(released.wait(2))
                        returned.set()
                    return int(phase=="recheck" and len(reads)==1)
                def action(k,*args):
                    if k=="2" and phase=="first":
                        self.assertTrue(running.wait(1))
                    if k=="3":
                        self.assertTrue(running.wait(1))
                        self.assertFalse(returned.is_set())
                        released.set()
                        self.assertTrue(returned.wait(1))
                    return execute(k,*args)
                with patch.object(controls,"read_once",read),patch.object(e,"_exec",action):
                    e._run_chain("1")
                self.assertEqual(e.mons[0]["count"],int(phase=="recheck"))

    def test_reenter_while_first_read_is_running(self):
        e=started(flow())
        entered,release=threading.Event(),threading.Event()
        calls=[]
        def read(*args):
            calls.append(len(calls)+1)
            entered.set()
            self.assertTrue(release.wait(2))
            return 0
        with patch.object(controls,"read_once",read):
            e._start_sampling()
            try:
                e._mon_activate("2")
                self.assertTrue(entered.wait(1))
                for _ in range(3):
                    e._check_monitors(ending="2")
                    e._mon_deactivate("2")
                    e._mon_activate("2")
                e._check_monitors(ending="2")
                self.assertEqual(calls,[1])
                self.assertEqual(sum("合并尚未开始" in x["msg"] for x in e.logs),1)
                release.set()
                with e._hub.cv:
                    self.assertTrue(e._hub.cv.wait_for(lambda:not e._hub.jobs,timeout=1))
                self.assertEqual(calls,[1,2,3,4])
            finally:
                release.set()
                e._hub.close()

    def test_navigation_refreshes_register_before_write(self):
        cfg=flow(0)
        ns=nodes(cfg)
        ns["2"]=node("set_input",3,ref="v",src="数据输入",verify=False,errmon="errorFlow")
        ns["2"]["inputs"]["input_2"]=fixtures.link(9)
        e=started(cfg)
        arrived=threading.Event()
        def alarm(*args):
            self.assertTrue(arrived.wait(1))
            return int(not e.regs["r"])
        def navigate(*args):
            if not arrived.is_set():
                arrived.set()
                self.assertTrue(e._hub.signal.wait(1))
                self.assertTrue(e.ctx.action_checkpoint())
        loc=(1,None,(0,0),(100,100,30,20),None)
        with patch.object(controls,"read_once",alarm), patch.object(e.ctx,"goto_page",navigate), \
             patch.object(controls,"locate",return_value=loc),patch.object(e.ctx,"check_target"), \
             patch.object(inputq,"click") as click,patch.object(inputq,"keys"),patch.object(inputq,"move_away"), \
             patch.object(inputq,"type_text") as send:
            e._run_chain("1")
        click.assert_called_once()
        send.assert_called_once_with(1,"37")

    def test_interrupt_before_write(self):
        for scenario in ("stop", "refresh", "during_read_wait", "before_action"):
            with self.subTest(scenario=scenario):
                cfg = flow(0)
                ns = nodes(cfg)
                ns["5"]["data"]["from"] = "1"
                if scenario == "stop":
                    ns["6"] = node("stop")
                ns["2"] = node("set_input", 3, ref="v", src="数据输入", errmon="errorFlow")
                ns["7"] = node("read_output", ref="t")
                ns["2"]["inputs"]["input_2"] = fixtures.link(7)
                outputs = cfg["instruments"][0]["output"]
                outputs.append(dict(outputs[0], id="t", name="控温设定"))
                e = started(cfg)
                ready = threading.Event()
                execute = e._exec
                initial = threading.Event()
                def sample(*args):
                    if not initial.is_set():
                        initial.set()
                        return 0
                    self.assertTrue(ready.wait(2))
                    return int(not e.regs["r"])
                def interrupt():
                    ready.set()
                    self.assertTrue(e._hub.signal.wait(1))
                    self.assertEqual(e.snapshot()["monitor_queue"], ["5"])
                def read(*args):
                    if e.regs["r"]:
                        return 37.
                    if scenario != "before_action":
                        interrupt()
                        if scenario == "during_read_wait":
                            e._sleep(.02)
                    return 25.
                def action(k, *args):
                    if k == "2" and scenario == "before_action":
                        interrupt()
                    return execute(k, *args)
                with patch.object(controls, "read_once", sample), patch.object(e, "_exec", action), \
                     patch.object(e.ctx, "read_output", side_effect=read) as reads, \
                     patch.object(e.ctx, "write_input", return_value=None) as send:
                    if scenario == "stop":
                        with self.assertRaises(engine.Stopped):
                            e._run_chain("1")
                        send.assert_not_called()
                    else:
                        e._run_chain("1")
                        self.assertEqual(reads.call_count, 2)
                        send.assert_called_once()
                        self.assertEqual(send.call_args.args[2], "37")

    def test_final_read_after_inflight_snapshot(self):
        cfg = flow(0)
        ns = nodes(cfg)
        ns["5"]["data"]["cond"] = {"logic":"且", "items":[
            dict(ref="r", cmp="=", value="1"), dict(ref="o", cmp="=", value="1")]}
        ns["2"] = node("reg_set", 3, ref="r", src="固定值", value="1", errmon="errorFlow")
        e = started(cfg)
        captured, closing = threading.Event(), threading.Event()
        snapshot, finish, execute = MonitorHub.register_snapshot, MonitorHub.finish, e._exec
        samples = []
        def register_snapshot(hub, ids):
            result = snapshot(hub, ids)
            samples.append(result["r"])
            captured.set()
            self.assertTrue(closing.wait(2))
            return result
        def close_range(hub, ids):
            finish(hub, ids)
            if "5" in ids:
                self.assertTrue(hub.jobs["5"].closing)
        def action(k, *args):
            if k == "2":
                self.assertTrue(captured.wait(1))
            result = execute(k, *args)
            if k == "3":
                # 末轮结果在 #3 已写入之后才产生，不回滚、不重发 #3。
                closing.set()
                self.assertTrue(e._hub.signal.wait(1))
            return result
        with patch.object(controls, "read_once", return_value=1.) as read, \
             patch.object(MonitorHub, "register_snapshot", register_snapshot), \
             patch.object(MonitorHub, "finish", close_range), patch.object(e, "_exec", action):
            e._run_chain("1")
        self.assertEqual(samples, [0, 1])  # 首轮与末轮。区间关闭后不再启动额外复查。
        self.assertEqual(read.call_count, 1)  # 仅末次 R=1 时才读取“且”的右侧。
        self.assertEqual(e.mons[0]["count"], 1)
        self.assertEqual(e.regs, {"r":37, "s":1})

    def test_final_read_even_without_register_change(self):
        cfg = example()
        nodes(cfg)["2"]["data"]["sec"] = .05
        nodes(cfg)["5"]["data"]["cond"]["items"][0]["value"] = "1"
        e = started(cfg)
        with patch.object(e, "_mon_hit", wraps=e._mon_hit) as check:
            e._run_chain("1")
        self.assertEqual(check.call_count, 2)
        self.assertEqual(e.mons[0]["count"], 0)

    def test_fifo_during_atomic_operation_and_no_replay(self):
        cfg = flow(0, 2)
        e = started(cfg)
        release = {key: threading.Event() for key in ("o","o1")}
        order = []
        initial = set()
        def read(ctx,o,*_):
            if o["id"] not in initial:
                initial.add(o["id"])
                return 0
            if not release[o["id"]].wait(2):
                raise AssertionError("未释放采样")
            return int(not order)
        run = e._exec
        def atomic(k,*args):
            if k=="2":
                for key, expected in (("o1",["10"]),("o",["10","5"])):
                    release[key].set()
                    until = time.monotonic()+1
                    while time.monotonic()<until and e.snapshot()["monitor_queue"]!=expected:
                        time.sleep(.005)
                    self.assertEqual(e.snapshot()["monitor_queue"],expected)
                    self.assertFalse(order)
            if e.in_handler and k in ("6","11"):
                order.append(k)
            return run(k,*args)
        with patch.object(controls,"read_once",read), patch.object(e,"_exec",atomic):
            e._run_chain("1")
        self.assertEqual(order,["11","6"])
        self.assertEqual(e.regs["s"],37)

    def test_external_repeat_and_limit(self):
        e = started(flow())
        with patch.object(controls,"read_once",return_value=1), patch.object(e,"_run_handler",wraps=e._run_handler) as run:
            e._run_chain("1")
        self.assertEqual([c.args[1] for c in run.call_args_list], ["触发"]*3+["达到上限"])
        self.assertTrue(e.mons[0]["done"])

    def test_three_samples_and_reset_on_failure(self):
        cfg = flow(.56)
        cfg["settings"] = {"retries":0}
        cfg["instruments"][0]["output"][0]["props"].update({"稳定判据":"连续一致","稳定次数":3,"采样间隔(ms)":50})
        e = started(cfg)
        samples = []
        def read(*_):
            samples.append(time.monotonic())
            if len(samples)==2:
                raise objects.ObjError("断读")
            return int(not e.regs["r"])
        with patch.object(controls,"read_once",read):
            e._run_chain("1")
        self.assertEqual(e.regs["s"],37)
        self.assertEqual(e.mons[0]["count"],1)
        self.assertGreaterEqual(len(samples),6)
        self.assertGreaterEqual(samples[4]-samples[2],.099)

    def test_success_after_failed_sample_reported_once(self):
        cfg = flow(.65)
        cfg["settings"] = {"retries": 0}
        e = started(cfg)
        reads = []
        def read(*args):
            reads.append(1)
            if len(reads) <= 2:
                raise objects.ObjError("截图失败")
            return 0
        with patch.object(controls, "read_once", read):
            e._run_chain("1")
        self.assertEqual(sum("采样失败" in x["msg"] for x in e.logs),1)
        self.assertEqual(sum("恢复采样" in x["msg"] for x in e.logs),1)
        self.assertEqual(e.mons[0]["count"],0)

    def test_mail_write_on_monitor_boundary(self):
        e = started(example())
        e.regs["r"] = 1
        e._main_active = True
        e._start_sampling()
        e._mon_activate("2")
        e.mailq.append(1)
        e.remote = {"active": True}
        def command():
            e.mailq.clear()
            e._exec("11",node("reg_set",ref="r",src="固定值",value="0"))
        with patch.object(e, "_run_mail",command):
            e._check_monitors(ending="2")
            e._mon_deactivate("2")
        self.assertEqual(e.regs["r"],37)
        self.assertEqual(e.mons[0]["count"],1)

    def test_passive_capture_never_activates_window(self):
        ctx = started(flow()).ctx.monitor_copy()
        with patch.object(objects.window,"info",return_value=object()), patch.object(ctx,"_background",return_value=None), \
             patch.object(capture,"grab_window",side_effect=AssertionError("抢占前台")):
            with self.assertRaises(objects.ObjError):
                ctx.grab(1)

    def test_paused_result_held_until_resume(self):
        e = started(flow(.25))
        entered, release = threading.Event(), threading.Event()
        def read(*_):
            entered.set()
            release.wait(2)
            return int(not e.regs["r"])
        with patch.object(controls,"read_once",read):
            thread = threading.Thread(target=e._run_chain,args=("1",),daemon=True)
            thread.start()
            try:
                self.assertTrue(entered.wait(1))
                e.pause()
                release.set()
                time.sleep(.1)
                self.assertEqual(e.regs["r"],0)
            finally:
                e.resume()
                thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(e.regs["s"],37)

    def test_stop_and_late_return_do_not_reach_next_run(self):
        for emergency in (False,True):
            e = started(flow(8))
            started_read, release = threading.Event(), threading.Event()
            def slow(*_):
                started_read.set()
                release.wait(3)
                return 1
            with patch.object(controls,"read_once",slow), patch.object(objects.Ctx,"bind_homes"), patch.object(inputq,"keep_awake"):
                try:
                    e.start(e.ctx.cfg,"F")
                    self.assertTrue(started_read.wait(2))
                    hub = e._hub
                    (e.emergency_stop if emergency else e.stop)()
                    e.thread.join(1)
                    self.assertFalse(e.thread.is_alive())
                    self.assertEqual(e.status,"stopped")
                    if emergency:
                        e.reset_emergency()
                    e._prepare(example(),"F",None,False)
                    release.set()
                    for thread in [hub.scheduler,*hub.workers]:
                        thread.join(1)
                        self.assertFalse(thread.is_alive())
                    self.assertFalse(e._monitor_queue or hub.requests or e._hub)
                    self.assertEqual(e.regs,{"r":0,"s":0})
                finally:
                    release.set()
                    if emergency and e._halted.is_set():
                        e.reset_emergency()


if __name__ == "__main__":
    unittest.main(verbosity=2)
