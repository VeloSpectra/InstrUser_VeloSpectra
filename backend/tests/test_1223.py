"""报错确认回归。真实引擎、监控线程，隔离窗口和鼠标。"""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from test_phase1 import config, instrument, node
from test_monitor_rules import started
from velo import capture, error_ack, inputq, objects, vision, window
from velo.errwatch import ErrWatch, popup_key


def example(monitor=False):
    err = dict(id="err", name="采集失败", props={"触发类型":"弹窗关键字", "关键字":"Error",
                                            "自动点击":"是", "错误确认关键字":"确认，确定, OK"})
    ack = node("error_ack", 3, ref="err", errmon="errorFlow")
    ns = {"1":node("start", 2), "2":ack, "3":node("end")}
    if monitor:
        ns.update({"2":node("wait", 3, sec=.25, errmon="errorFlow"),
                   "5":node("monitor", 6, 7, mtype="报错", trig="报错对象", err="err", max=1),
                   "6":node("error_ack", 7, ref="err", errmon="errorFlow"), "7":node("monitor_end")})
    return dict(config(ns), instruments=[dict(instrument(), error=[err])])


class Confirm(unittest.TestCase):
    def setUp(self):
        self.addCleanup(inputq.reset)
        self.cfg = example()
        self.inst = self.cfg["instruments"][0]
        self.err = self.inst["error"][0]
        self.ctx = objects.Ctx(self.cfg)
        self.main = SimpleNamespace(pid=123, hwnd=1)
        self.p = dict(hwnd=2, pid=123, title="Error", cls="#32770", owned=True, rect=(-450,150,400,200))
        self.popups = [self.p]
        self.frame = np.full((200,400,3),210,np.uint8)
        self.words = [("请点击确定以继续",(15,60,110,25),1.), ("确定(&O)",(110,150,60,22),.98),
                      ("取消",(260,150,40,22),.98)]
        self.calls = []
        self.commits = []
        self.before = lambda: None
        self.close = True
        def click(hwnd, x, y, *, before_commit):
            self.calls.append(threading.get_ident())
            self.before()
            before_commit()
            self.commits.append((hwnd, x, y))
            if self.close:
                self.popups.clear()
        for module, name, value in [
            (objects.Ctx, "inst_hwnd", lambda *_: 1), (objects.Ctx,"check_target",lambda *_: None),
            (window,"window_rect",lambda *_:self.p["rect"]),
            (window,"info",lambda *_:self.main), (window,"popups",lambda *_:self.popups.copy()),
            (capture,"print_window",lambda *_:self.frame),
            (vision,"ocr_boxes",lambda *a,**kw:self.words.copy()),
            (error_ack,"_client",lambda *_:(-445,180,390,170)),
            (error_ack,"_check_control", lambda *_:None),
            (error_ack.win32gui,"IsWindow",lambda *_:bool(self.popups)),
            (error_ack.win32gui,"IsWindowVisible",lambda *_:True), (inputq,"click",click)]:
            m = patch.object(module, name, value)
            m.start()
            self.addCleanup(m.stop)

    def ack(self, event=None):
        error_ack.acknowledge(self.ctx,self.err,self.inst,event)

    def test_default_off_and_validation(self):
        for field, value, reason in [("自动点击",None,"自动点击"), ("触发类型","崩溃","弹窗类型"),
                                     ("触发类型","无响应","弹窗类型"), ("错误确认关键字"," ， ,","关键字")]:
            with self.subTest(field=field, value=value), patch.dict(self.err["props"],{field:value}):
                with self.assertRaisesRegex(RuntimeError,reason):
                    started(self.cfg)
                with self.assertRaisesRegex(objects.ObjError,reason):
                    self.ack()
        self.assertFalse(self.calls)

    def test_legacy_monitor_and_diagnostics_never_click(self):
        for value in ("是", "否", None):
            self.err["props"]["自动点击"] = value
            self.assertTrue(ErrWatch(self.ctx).check(self.err,self.inst))
            self.assertTrue(ErrWatch(self.ctx.monitor_copy()).check(self.err,self.inst))
        self.assertFalse(self.calls)

    def test_click_only_at_handler_on_execution_thread(self):
        e = started(example(True))
        def at_button():
            self.assertEqual(e.node, "6")
            self.assertTrue(e.in_handler)
            self.assertEqual(e._trigger["error_event"].popup,popup_key(self.main,self.p))
        self.before = at_button
        self.assertEqual(e._run_chain("1"),"end")
        self.assertEqual(self.calls,[threading.get_ident()])
        self.assertEqual(self.commits,[(2,-310,311)])
        self.assertEqual(e.mons[0]["count"],1)

    def test_handler_wrong_object_rejected(self):
        cfg = example(True)
        cfg["instruments"][0]["error"].append(dict(self.err,id="other"))
        cfg["flow"]["drawflow"]["F"]["data"]["6"]["data"]["ref"] = "other"
        with self.assertRaisesRegex(RuntimeError,"相同的报错对象"):
            started(cfg)

    def test_cancel_in_main_flow(self):
        self.err["props"]["错误确认关键字"] = "取消"
        self.assertEqual(started(self.cfg)._run_chain("1"),"end")
        self.assertEqual(self.commits,[(2,-170,311)])

    def test_missing_and_ambiguous_popup(self):
        self.popups.append(dict(self.p,hwnd=3))
        with self.assertRaisesRegex(objects.ObjError,"2 个报错弹窗"):
            self.ack()
        self.popups.pop()
        self.p["title"]="信息"
        with self.assertRaisesRegex(objects.ObjError,"未找到"):
            self.ack()
        self.assertFalse(self.calls)

    def test_exact_match_unique_position_client_only(self):
        self.err["props"]["错误确认关键字"] = "确定，取消"
        with self.assertRaisesRegex(objects.ObjError,"2 处"):
            self.ack()
        self.words[1:] = [("确定",(15,5,80,22),1.)]
        with self.assertRaisesRegex(objects.ObjError,"完整按钮文字"):
            self.ack()
        self.words.append(("取消",(260,150,40,22),.6))
        with self.assertRaisesRegex(objects.ObjError,"置信度"):
            self.ack()
        self.assertFalse(self.calls)

    def test_icon_and_image_errors(self):
        for typ in ("❌图标","报错图形"):
            self.popups[:] = [self.p]
            self.err["props"]["触发类型"] = typ
            self.err["props"]["报错图形"] = "mock"
            with patch("velo.errwatch.red_x",return_value=True), patch.object(self.ctx,"img", return_value=self.frame), \
                 patch.object(vision,"match_multiscale",return_value=(1.,(15,60,110,25),1)):
                self.ack()
        self.assertEqual(len(self.commits),2)

    def test_main_image_or_replaced_popup_cannot_redirect_click(self):
        key = popup_key(self.main,self.p)
        self.p["hwnd"]=3
        for detected in (None,key):
            with self.assertRaises(objects.ObjError):
                self.ack(error_ack.ErrorEvent("报错","err",detected))
        self.assertFalse(self.calls)

    def test_button_changes_before_press(self):
        def changed():
            self.frame[0,0,0]=205
            self.words[1]=("确认",(235,150,60,22),.99)
        self.before=changed
        with self.assertRaisesRegex(objects.ObjError,"改变"):
            self.ack()
        self.assertFalse(self.commits)

    def test_unrelated_animation_during_ocr(self):
        changed = self.frame.copy()
        changed[10,10] = 90
        changed[50:85, 20:100] = 30
        changed[140:144, 95:190] = 80  # 焦点边框
        with patch.object(capture,"print_window",side_effect=[self.frame,self.frame,changed]):
            self.ack()
        self.assertEqual(self.commits, [(2,-310,311)])

    def test_changed_button_text_during_ocr(self):
        changed = self.frame.copy()
        changed[155:164,123:155] = 0
        with patch.object(capture,"print_window",side_effect=[self.frame,self.frame,changed,changed,self.frame]):
            with self.assertRaisesRegex(objects.ObjError,"按钮文字或位置不稳定"):
                self.ack()
        self.assertFalse(self.commits)

    def test_late_loss_of_error_icon_during_ocr(self):
        self.err["props"]["触发类型"]="❌图标"
        latest=self.frame.copy()
        latest[38:59, 22:46]=0
        with patch("velo.errwatch.red_x",side_effect=[True,True,False]), \
             patch.object(capture,"print_window",side_effect=[self.frame,self.frame,latest]):
            with self.assertRaisesRegex(objects.ObjError,"原报错条件已消失"):
                self.ack()
        self.assertFalse(self.commits)

    def test_error_disappears_during_hover(self):
        self.p["title"] = "相机"
        self.words.append(("Error", (10, 35, 50, 20), .95))
        def changed():
            self.frame[42,20] = 0
            self.words.pop()
        self.before = changed
        with self.assertRaisesRegex(objects.ObjError,"未找到"):
            self.ack()
        self.assertFalse(self.commits)

    def test_hover_reverses_text_color(self):
        self.frame[155:164,123:155:6] = 25
        changed = self.frame.copy()
        changed[150:172,110:170] = 255 - self.frame[150:172,110:170]
        with patch.object(capture,"print_window",side_effect=[self.frame,self.frame,changed]):
            self.ack()
        self.assertEqual(self.commits, [(2,-310,311)])

    def test_no_repeat_when_popup_remains(self):
        self.close=False
        with patch.object(error_ack,"time",monotonic=unittest.mock.Mock(side_effect=[0,4])):
            with self.assertRaisesRegex(objects.ObjError,"未确认弹窗关闭"):
                self.ack()
        self.assertEqual(len(self.commits),1)

    def test_native_menu_and_shadow_are_not_error_frames(self):
        self.popups[:] = [dict(self.p, hwnd=i, cls=cls, title="", owned=False)
                          for i, cls in enumerate(("#32768", "SysShadow", "tooltips_class32"), 3)]
        watch = ErrWatch(self.ctx.monitor_copy())
        with patch.object(capture, "print_window", side_effect=AssertionError("不应截取系统浮窗")):
            self.assertIsNone(watch.check(self.err, self.inst))
        self.assertFalse(self.calls)

    def test_shadow_next_to_real_dialog_and_reused_menu_handle(self):
        shadow = dict(self.p, hwnd=3, cls="SysShadow", title="", owned=False)
        self.popups[:] = [shadow, dict(self.p, cls="#32768", title="", owned=False)]
        watch = ErrWatch(self.ctx.monitor_copy())
        def screen(h):
            return self.frame if h == 2 else np.zeros_like(self.frame)
        with patch.object(capture, "print_window", side_effect=screen) as grab:
            self.assertIsNone(watch.check(self.err, self.inst))
            self.popups[1] = self.p
            self.assertTrue(watch.check(self.err, self.inst))
            self.assertEqual(watch.matched_popup, popup_key(self.main, self.p))
            self.ack(error_ack.ErrorEvent("报错", "err", watch.matched_popup))
            self.assertEqual({c.args[0] for c in grab.call_args_list}, {2})
        self.assertEqual(self.commits, [(2, -310, 311)])

    def test_real_unreadable_dialog_still_fails_sampling(self):
        watch = ErrWatch(self.ctx.monitor_copy())
        self.frame.fill(0)
        with self.assertRaisesRegex(objects.ObjError, "无法取得可信的弹窗后台截图"):
            watch.check(self.err, self.inst)
        self.assertFalse(self.calls)

    def test_menu_and_emergency_stop(self):
        with patch.object(self.ctx.menu_state,"is_panel",return_value=True):
            with self.assertRaisesRegex(objects.ObjError,"未找到"):
                self.ack()
        self.assertFalse(self.calls)
        self.before=inputq.estop.set
        with self.assertRaises(inputq.Aborted):
            self.ack()
        self.assertFalse(self.commits)

    def test_failure_exit(self):
        ns = self.cfg["flow"]["drawflow"]["F"]["data"]
        ns["2"]=node("error_ack",3,4,ref="err",errmon="errorFlow")
        ns["4"]=node("end")
        self.popups.clear()
        e=started(self.cfg)
        self.assertEqual(e._run_chain("1"),"end")
        self.assertTrue(any("错误流程" in x["msg"] for x in e.logs))
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
