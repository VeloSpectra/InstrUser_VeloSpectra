"""只使用合成图像和模拟的进程、窗口，不截取桌面、不触发实际输入。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from velo import objects, window, capture, vision, engine, inputq, server
from velo.errwatch import ErrWatch


class BindingTests(unittest.TestCase):
    def setUp(self):
        inputq.reset()
        rng = np.random.default_rng(451)
        self.home, self.other = rng.integers(0, 255, (2, 90, 180, 3), dtype=np.uint8)
        enc = vision.encode_image
        self.pg = dict(id="p", name="主页", props=dict(类型="主页", 特征图=enc(self.home),
            特征图_label=enc(self.home[8:30, 6:48]), 特征图_extras=[dict(image=enc(self.home[40:60, 6:48]))]))
        self.child = dict(id="q", name="设置", props={"类型":"分页面","父页面":"p","特征图":enc(self.other),"稳定时间(ms)":0})
        self.inst = dict(id="i", name="A", page=[self.pg,self.child],
                         props=dict(窗口=dict(pid=9999,created=8,title="过时窗口"),身份图="过时截图"))
        self.config = dict(instruments=[self.inst])
        self.ctx = objects.Ctx(self.config)
        self.ctx.require_instrument(self.inst)
        self.unrelated = rng.integers(0, 255, self.home.shape, dtype=np.uint8)
        self.frames = {11:(701,self.home),12:(702,self.unrelated)}
        self.stamps = {701:1.5,702:2.5}
        def info(h):
            return window.WinInfo(h,"同名", "test", self.frames[h][0], "cls"+str(h),(0,0,180,90),False,0,False)
        def windows(pid=None):
            return [info(h) for h,(owner,_) in self.frames.items() if pid is None or pid==owner]
        self.lookups=[]
        def enum(pid=None):
            self.lookups.append(pid)
            return windows(pid)
        def ident(h):
            if h not in self.frames:
                raise LookupError("已关闭")
            w=info(h)
            return w.pid, h, w.cls, self.stamps[w.pid]
        for mod,key,fn in [
            (window,"process_windows",enum),(window,"process_stamp",lambda pid:self.stamps[pid]),
            (window,"identity",ident),(window,"info",info),
            (capture,"print_window",lambda h:self.frames[h][1]),
            (capture,"grab_window",lambda h,*a,**kw:(self.frames[h][1],(0,0,180,90),True)),
            (inputq,"click",AssertionError("禁止点击")),(inputq,"keys",AssertionError("禁止输入"))]:
            p=patch.object(mod,key,side_effect=fn)
            p.start()
            self.addCleanup(p.stop)

    def test_whole_without_labels_then_window_replacement(self):
        self.pg["props"].pop("特征图_label")
        self.pg["props"].pop("特征图_extras")
        self.ctx.bind_homes()
        self.assertEqual(self.ctx.bound_process(self.inst),(701,1.5))
        self.frames={44:(701,self.other),11:(702,self.home)}
        self.assertEqual(self.ctx.find_page(self.child,self.inst)[0],44)
        self.assertIsNone(self.ctx.find_page(self.pg,self.inst))
        self.assertEqual(self.lookups.count(None),1)
        with self.assertRaises(objects.ObjError):self.ctx.check_target(self.inst,11)

    def test_tags_all_required(self):
        frame=self.home.copy()
        frame[70:80]=0
        self.frames[11]=(701,frame)
        self.ctx.bind_homes()
        self.assertEqual(self.ctx._hwnd["i"],11)
        frame[40:60]=0
        other=objects.Ctx(self.config)
        other.require_instrument(self.inst)
        with self.assertRaisesRegex(objects.ObjError,"未找到"):other.bind_homes()
        self.assertFalse(other._processes)

    def test_ambiguous_start(self):
        self.frames[12]=(702,self.home)
        with self.assertRaisesRegex(objects.ObjError,"多个窗口"):self.ctx.bind_homes()
        self.assertFalse(self.ctx._processes)
        capture.grab_window.assert_not_called()

    def configure_exit(self, nested=False):
        self.frames = {11:(701,self.other)}
        self.pg["props"]["稳定时间(ms)"] = 0
        self.child["props"]["退出命令"] = "out"
        self.inst["command"] = [dict(id="out", name="退出设置",
            props={"所在页面":"q", "点击方式":"快捷键", "快捷键":"F6"})]
        if nested:
            self.frames[11] = (701,self.unrelated)
            self.inst["page"].append(dict(id="inner", name="详细设置", props={
                "类型":"分页面", "父页面":"q", "特征图":vision.encode_image(self.unrelated), "退出命令":"back"}))
            self.inst["command"].append(dict(id="back", name="上一级",
                props={"所在页面":"inner", "点击方式":"快捷键", "快捷键":"F7"}))
        self.ctx = objects.Ctx(self.config)
        self.ctx.require_instrument(self.inst)

    def test_startup_home_and_child_both_match_even_if_home_is_exact(self):
        self.child["props"]["特征图_label"] = self.pg["props"]["特征图_label"]
        with self.assertRaisesRegex(objects.ObjError,"多个页面.*主页.*设置"):
            self.ctx.bind_homes()
        capture.grab_window.assert_not_called()
        self.assertFalse(self.ctx._processes)

    def test_startup_two_subpages_and_two_windows(self):
        self.configure_exit(nested=True)
        self.child["props"]["特征图"] = vision.encode_image(self.unrelated)
        with self.assertRaisesRegex(objects.ObjError,"多个页面.*设置.*详细设置"):
            self.ctx.bind_homes()
        self.frames[12] = (702,self.home)
        with self.assertRaisesRegex(objects.ObjError,"多个窗口"):
            self.ctx.bind_homes()
        inputq.keys.assert_not_called()
        self.assertFalse(self.ctx._hwnd)

    def test_startup_nested_exit_rechecks_each_page_and_updates_handle(self):
        self.configure_exit(nested=True)
        sent = []
        def exit_page(h, key):
            sent.append((h,key))
            self.frames = {h+1:(701,self.other if key=="f7" else self.home)}
        with patch.object(inputq,"keys",side_effect=exit_page),patch.object(inputq,"sleep"):
            self.ctx.bind_homes()
        self.assertEqual(sent,[(11,"f7"),(12,"f6")])
        self.assertEqual(self.ctx._hwnd,{"i":13})
        self.assertEqual(self.ctx.bound_process(self.inst),(701,1.5))
        self.assertFalse(self.ctx._startup_pages)

    def test_startup_invalid_exit_plan_sends_nothing(self):
        self.configure_exit(nested=True)
        for prop,value,error in [("允许自动退出","否","不允许自动退出"),
                                 ("退出命令","back","所在页面错误"),("退出命令","","未设置")]:
            with self.subTest(prop=prop,value=value),patch.dict(self.child["props"],{prop:value}):
                with self.assertRaisesRegex(objects.ObjError,error):
                    self.ctx.bind_homes()
                self.assertFalse(self.ctx._processes)
        inputq.keys.assert_not_called()

    def test_startup_later_instrument_ambiguous_before_first_exit(self):
        self.configure_exit()
        self.frames[12] = (702,self.unrelated)
        second = dict(id="b",name="B",page=[dict(id="b0",name="主页",props={
            "类型":"主页","特征图":vision.encode_image(self.unrelated)}),
            dict(id="b1",name="配置",props={"类型":"分页面","特征图":vision.encode_image(self.unrelated)})])
        self.ctx.require_instrument(second)
        with self.assertRaisesRegex(objects.ObjError,"B.*多个页面"):
            self.ctx.bind_homes()
        inputq.keys.assert_not_called()
        self.assertFalse(self.ctx._processes)

    def test_startup_skip_popup_tree_and_unconfigured_page(self):
        self.configure_exit(nested=True)
        self.child["props"]["类型"] = "弹窗"
        self.inst["page"].append(dict(id="empty",name="新页面",props={"类型":"分页面"}))
        for image in (self.other, self.unrelated):
            self.frames[11] = (701,image)
            with self.assertRaisesRegex(objects.ObjError,"未找到"):
                self.ctx.bind_homes()
        self.frames[11] = (701,self.home)
        self.ctx.bind_homes()
        inputq.keys.assert_not_called()

    def test_startup_check_only_does_not_navigate(self):
        self.configure_exit()
        with self.assertRaisesRegex(objects.ObjError,"未找到"):
            self.ctx.bind_homes(return_home=False)
        inputq.keys.assert_not_called()

    def test_startup_abort_or_timeout_never_replays_exit(self):
        self.configure_exit()
        with patch.object(inputq,"keys") as send:
            for exc in (inputq.Aborted(), objects.ObjError("超时")):
                with patch.object(self.ctx,"_wait_page",side_effect=exc),self.assertRaises(type(exc)):
                    self.ctx.bind_homes()
                send.assert_called_once_with(11,"f6")
                send.reset_mock()
                self.assertFalse(self.ctx._processes)
                self.assertFalse(self.ctx._startup_pages)

    def test_startup_detects_ambiguity_on_arrival(self):
        self.configure_exit()
        self.child["props"]["特征图_label"] = self.pg["props"]["特征图_label"]
        def exit_page(*args):
            self.frames[11] = (701,self.home)
        with patch.object(inputq,"keys",side_effect=exit_page) as send,patch.object(inputq,"sleep"):
            with self.assertRaisesRegex(objects.ObjError,"多个页面"):
                self.ctx.bind_homes()
            send.assert_called_once()
        self.assertFalse(self.ctx._processes)

    def test_startup_two_pages_in_separate_windows_after_exit(self):
        self.configure_exit()
        def exit_page(*args):
            self.frames[22] = (701,self.home)
        with patch.object(inputq,"keys",side_effect=exit_page) as send,patch.object(inputq,"sleep"):
            with self.assertRaisesRegex(objects.ObjError,"多个页面"):
                self.ctx.bind_homes()
            send.assert_called_once()
        self.assertFalse(self.ctx._processes)

    def test_startup_exit_before_monitors_and_first_node(self):
        self.configure_exit()
        self.config["settings"] = {"english_input":"否"}
        nodes = {str(i):dict(name=name, inputs={}, data=data, outputs={
            "output_1":{"connections":[{"node":str(i+1)}] if i < 3 else []}})
            for i,(name,data) in enumerate([("start",{}),("go_home",{"inst":"i","errmon":"errorFlow"}),
                                           ("end",{})],1)}
        self.config["flow"] = dict(drawflow={"F":{"data":nodes}})
        app = engine.Engine()
        start = app._prepare(self.config,"F",None,False)
        events = []
        def exit_page(h, key):
            events.append((h,key))
            self.frames[11] = (701,self.home)
        with patch.object(inputq,"keys",side_effect=exit_page),patch.object(inputq,"sleep"), \
                patch.object(inputq,"keep_awake"), patch.object(app,"_init_monitors",side_effect=lambda:events.append("监控")), \
                patch.object(app,"_run_chain",side_effect=lambda k:events.append(k)):
            app._main(start)
        self.assertEqual(app.status,"finished",app.error)
        self.assertEqual(events,[(11,"f6"),"监控","1"])

    def test_startup_changed_before_exit_never_clicks(self):
        self.configure_exit()
        with patch.object(self.ctx,"grab",return_value=(self.home,(0,0))):
            with self.assertRaisesRegex(objects.ObjError,"未匹配"):
                self.ctx.bind_homes()
        inputq.keys.assert_not_called()
        self.assertFalse(self.ctx._processes)

    def test_unique_target_or_stop(self):
        self.ctx.bind_homes()
        self.frames[17]=(701,self.other)
        self.assertEqual(self.ctx.find_page(self.child,self.inst)[0],17)
        self.frames[18]=(701,self.other)
        with self.assertRaisesRegex(objects.ObjError,"多个窗口"):self.ctx.find_page(self.child,self.inst)

    def read_status(self, ctx=None):
        output = dict(id="status", name="页面状态", props={"形式":"页面状态","所在页面":"p",
                      "读取方式":"单次读取","稳定判据":"不判断"})
        return (ctx or self.ctx).read_output(output, self.inst)

    def test_page_status_capture_failure_is_zero_in_both_modes(self):
        self.ctx.bind_homes()
        with patch.object(capture,"grab_window",side_effect=RuntimeError("窗口被遮挡")) as grab:
            self.assertEqual(self.read_status(),0)
            grab.assert_called_once()
        with patch.object(capture,"print_window",return_value=None) as image:
            self.assertEqual(self.read_status(self.ctx.monitor_copy()),0)
            image.assert_called_once()
            self.frames[13]=(701,self.other)
            self.assertEqual(self.read_status(),0)
            self.assertEqual(image.call_count,3)
            del self.frames[13]
            with self.assertRaises(objects.ObjError):
                self.ctx.monitor_copy().find_page(self.pg,self.inst,True)

    def test_page_status_first_reliable_match_and_full_labels(self):
        self.ctx.bind_homes()
        page=self.home.copy()
        page[70:80]=0
        self.frames={11:(701,None),12:(702,self.home),13:(701,page),14:(701,self.home)}
        capture.print_window.reset_mock()
        self.assertEqual(self.read_status(),1)
        self.assertEqual([c.args[0] for c in capture.print_window.call_args_list],[11,13])
        capture.grab_window.assert_not_called()
        del self.frames[14]
        page[40:60]=0
        self.assertEqual(self.read_status(),0)
        self.frames={12:(702,self.home)}
        self.assertEqual(self.read_status(),0)

    def test_page_status_invalid_owner_process_and_abort(self):
        self.ctx.bind_homes()
        def replace_owner(h):
            self.frames[h]=(702,self.home)
            return self.home
        with patch.object(capture,"print_window",side_effect=replace_owner):
            self.assertEqual(self.read_status(self.ctx.monitor_copy()),0)
        self.stamps[701]=99
        with self.assertRaises(objects.WindowGone):
            self.read_status()
        with patch.object(inputq,"check",side_effect=inputq.Aborted()):
            with self.assertRaises(inputq.Aborted):
                self.read_status()

    def test_gap_then_restart(self):
        self.ctx.bind_homes()
        del self.frames[11]
        self.assertIsNone(ErrWatch(self.ctx)._crashed(self.inst))
        self.assertIsNone(self.ctx.find_page(self.child,self.inst,True))
        def wait(_):
            self.frames[55]=(701,self.other)
        with patch.object(inputq,"sleep",side_effect=wait):
            self.ctx._wait_page(self.child,self.inst,"切换")
        self.stamps[701]=99
        self.assertIn("复用",ErrWatch(self.ctx)._crashed(self.inst))
        with self.assertRaises(objects.WindowGone):self.ctx.find_page(self.child,self.inst)

    def test_notification_and_unrelated(self):
        self.config["notifies"]=[dict(id="n",name="报告",props={},shotList=["p"])]
        self.config["instruments"].append(dict(id="idle",name="不用",page=[],props={}))
        def node(name,target=None,**data):
            return dict(name=name,inputs={},data=data,outputs={"output_1":{"connections":[{"node":str(target)}]}} if target else {})
        self.config["flow"]=dict(drawflow={"F":{"data":{"1":node("start",2),"2":node("notify",3,ref="n"),"3":node("end")}}})
        ctx,_,_=engine.Engine().preflight(self.config,"F")
        self.assertEqual(list(ctx.required),["i"])
        self.assertEqual(self.lookups,[])
        ctx.bind_homes()
        self.assertEqual(ctx.bound_process(self.inst)[0],701)

    def test_engine_initialization_then_switch(self):
        cmd=dict(id="cmd",name="进入",props={"所在页面":"p","点击方式":"快捷键","快捷键":"F5"})
        self.inst["command"]=[cmd]
        self.child["props"]["进入命令"]="cmd"
        def node(name,target=None,**data):
            return dict(name=name,inputs={},data=data,outputs={"output_1":{"connections":[{"node":str(target)}]}} if target else {})
        nodes={"1":node("start",2),"2":node("goto_page",3,ref="q",errmon="4"),"3":node("end"),
               "4":node("monitor",5,trig="流程触发"),"5":node("stop"),"6":node("monitor_end")}
        nodes["4"]["outputs"]["output_2"]={"connections":[{"node":"6","output":"input_1"}]}
        self.config["flow"]=dict(drawflow={"F":{"data":nodes}})
        app=engine.Engine()
        start=app._prepare(self.config,"F",None,False)
        app.interval=0
        def replace(h,*args,**kwargs):
            self.assertEqual(h,11)
            self.frames={99:(701,self.other)}
        with patch.object(inputq,"keep_awake"),patch.object(inputq,"keys",side_effect=replace) as key:
            app._main(start)
            self.assertEqual(app.status,"finished",app.error)
            key.assert_called_once()
            self.assertEqual(app.ctx.inst_hwnd(self.inst),99)
            self.assertEqual(self.lookups.count(None),1)
            start=app._prepare(self.config,"F",None,False)
            app._main(start)
            self.assertEqual(app.status,"error")
            self.assertIn("主页",app.error)
            key.assert_called_once()

    def test_config_snapshot_ownership(self):
        with patch.object(inputq.Hotkey,"set"):
            api=server.create_app("test",None)
        routes={r.path:r.endpoint for r in api.routes}
        def request(hwnd=None):
            return server.SnapshotReq(window=server.Target(pid=701,created=1.5,hwnd=hwnd),return_focus=False)
        choices=routes["/api/windows/process"]
        shot=routes["/api/snapshot"]
        self.assertEqual(len(choices(request())),1)
        self.frames[18]=(701,self.other)
        self.assertEqual(len(choices(request())),2)
        with self.assertRaises(server.HTTPException):shot(request())
        with self.assertRaises(server.HTTPException):shot(request(12))
        with patch.object(window.win32gui,"GetForegroundWindow",return_value=0):
            self.assertEqual(shot(request(18))["window"]["hwnd"],18)
        self.stamps[701]=10.
        with self.assertRaises(server.HTTPException):shot(request(18))
        capture.grab_window.assert_called_once()


if __name__=="__main__":
    unittest.main(verbosity=2)
