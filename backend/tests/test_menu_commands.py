"""菜单路径回归。所有窗口、鼠标、键盘均由内存中的桌面替代。"""
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from types import SimpleNamespace
import cv2
import numpy as np

from test_phase1 import instrument, config, node
from velo import menus, objects, engine, vision, inputq, diagnostics, errwatch
from velo.objects import ObjError


def panel(*labels):
    a = np.full((len(labels)*30, 168, 3), 242, np.uint8)
    for i, label in enumerate(labels):
        cv2.putText(a, label, (10, 30*i+22), cv2.FONT_HERSHEY_SIMPLEX, .65, (20,20,20), 1, cv2.LINE_AA)
    return a


def fixture():
    home = np.full((450,760,3), 165, np.uint8)
    home[20:50,100:268] = panel("Setup")
    a = panel("System","Calibrate","Cancel")
    b = panel("Auto","Manual","Custom")
    inst = instrument()
    inst["page"][0]["props"]["特征图"] = vision.encode_image(home)
    steps = [dict(method="图像匹配", action=how, separate=True, text=name,
                  props={"菜单项_label":vision.encode_image(img[32:59,6:112])})
             for i,(img,how,name) in enumerate([(a,"悬停","Calibrate"),(b,"单击","Manual")])]
    cmd = dict(id="menu1", name="手动设置", props={"所在页面":"home","点击方式":"单击",
              "按钮标签图_label":vision.encode_image(home[22:49,106:180]),
              "单级展开超时(秒)":.6, "展开稳定时间(ms)":0}, steps=steps)
    inst["menu"] = [cmd]
    cfg = config({"1":node("start",2),"2":node("command",3,ref="menu1",errmon="errorFlow"),"3":node("end")})
    cfg["instruments"] = [inst]
    return cfg,inst,cmd,home,a,b


class MenuRules(unittest.TestCase):
    def setUp(self):
        self.cfg,self.inst,self.cmd,self.home,self.a,self.b = fixture()
        self.ctx = objects.Ctx(self.cfg)

    def test_stable_target_ignores_changes_on_other_rows(self):
        step = self.cmd["steps"][0]
        new = panel("Updated", "Calibrate", "Cancel")
        self.assertTrue(menus.stable_item(self.a, new, step, .8))
        for other in (panel("System","Changed","Cancel"), panel("Calibrate","System","Cancel"),
                      panel("Calibrate","Calibrate","Cancel")):
            self.assertFalse(menus.stable_item(self.a, other, step, .8))

    def test_config_navigation_and_flow(self):
        self.assertIs(self.ctx.get("menu1","command")[0],self.cmd)
        engine.Engine().preflight(self.cfg,"F")
        page = dict(id="child", name="子页", props={"类型":"分页面","父页面":"home","进入命令":"menu1","特征图":"valid"})
        self.inst["page"].append(page)
        self.assertEqual(self.ctx.navigation_plan(self.inst["page"][0],page,self.inst),[(self.cmd,page)])
        self.cmd["steps"][-1]["action"]="悬停"
        with self.assertRaisesRegex(RuntimeError,"末级"):
            engine.Engine().preflight(self.cfg,"F")
        with self.assertRaisesRegex(ObjError,"末级"):
            self.ctx.navigation_plan(self.inst["page"][0],page,self.inst)

    def test_implicit_menu_validation(self):
        self.inst["page"].append(dict(id="child",name="子页",props={"类型":"分页面","父页面":"home",
                                       "进入命令":"menu1","特征图":"valid"}))
        self.inst.setdefault("command",[]).append(dict(id="go",name="启动",props={"所在页面":"child",
                                               "点击方式":"快捷键","快捷键":"enter"}))
        self.cfg["flow"]["drawflow"]["F"]["data"]["2"]["data"]["ref"]="go"
        engine.Engine().preflight(self.cfg,"F")
        self.cmd["steps"][-1]["action"]="悬停"
        with self.assertRaisesRegex(RuntimeError,"末级"):
            engine.Engine().preflight(self.cfg,"F")

    def test_only_pure_expansion_allowed(self):
        self.cmd["steps"][0]["opens"]=False
        menus.validate(self.cmd,0)
        self.cmd["steps"][-1]["opens"]=True
        menus.validate(self.cmd)
        menus.validate(self.cmd,1)
        for i in [2,-1,True]:
            with self.assertRaises(ObjError):
                menus.validate(self.cmd,i)
        for key,val in [("action","悬停"),("method","区域 OCR"),("separate",False)]:
            steps=fixture()[2]["steps"]
            steps[-1][key]=val
            steps[-1]["text"]=""
            with self.assertRaises(ObjError):
                menus.validate(dict(self.cmd,steps=steps))

    def test_timing(self):
        self.cmd["props"]["单级展开超时(秒)"]=.2
        menus.validate(self.cmd)
        self.cmd["props"]["展开稳定时间(ms)"]=200
        self.cmd["props"]["单级展开超时(秒)"]=.3
        menus.validate(self.cmd)
        for value in ["inf","nan","0","-1","bad",.05,.199,.299]:
            self.cmd["props"]["单级展开超时(秒)"]=value
            with self.assertRaises(ObjError):
                menus.validate(self.cmd)

    def test_highlight_disabled_and_ambiguity(self):
        step=self.cmd["steps"][0]
        self.assertEqual(menus.locate(step,255-self.a,.8),(6,32,106,27))
        for img in (np.vstack([self.a,self.a]),(self.a*.25+150).astype(np.uint8),self.b):
            with self.assertRaises(ObjError):
                menus.locate(step,img,.8)

    def test_ocr_exact_case(self):
        step=dict(self.cmd["steps"][0],method="区域 OCR")
        rect=(6,32,106,27)
        with patch.object(vision,"ocr_boxes",return_value=[("Calibrate",rect,.9)]) as ocr:
            self.assertEqual(menus.locate(step,self.a,.8),rect)
            for results in [[("calibrate",rect,.9)],[("Calibrate",rect,.4)],[("Calibrate",rect,.98)]*2]:
                ocr.return_value=results
                with self.assertRaises(ObjError):
                    menus.locate(step,self.a,.8)

    def test_side_gap_and_unchanged_background(self):
        row=(300,200,168,30)
        for x in (130,470):
            rect=(x,200,168,90)
            self.assertTrue(menus.nearby(rect,row))
            after=self.home.copy()
            after[200:290,x:x+168]=self.a
            self.assertEqual(vision.locate_inline_menu(self.home,after,self.a,row,(372,215),(168,90),cascade=True)[0],rect)
            with self.assertRaises(ValueError):
                vision.locate_inline_menu(after,after,self.a,row,(372,215),(168,90),cascade=True)

    def test_ocr_finishes_after_menu_identified_or_closed(self):
        main=SimpleNamespace(hwnd=1,pid=5)
        watcher=errwatch.ErrWatch(self.ctx.monitor_copy())
        err={"props":{"触发类型":"弹窗关键字","关键字":"Error"}}
        pops=[dict(hwnd=2,title="Log"),dict(hwnd=3,title="Alarm")]
        def ocr(img):
            if img is self.a:
                self.ctx.menu_state.references[2]=("Log", img.copy())
                self.ctx.menu_windows[2]="stamp"
            return [("Error Log" if img is self.a else "Error 42",None,.99)]
        with patch.object(inputq,"menu_valid",return_value=True),patch.object(watcher,"_main",return_value=main),              patch.object(menus.window,"popups",return_value=pops),patch.object(menus.window,"info",return_value=main),              patch.object(menus.capture,"print_window",side_effect=lambda h:self.a if h==2 else self.b),              patch.object(vision,"ocr_boxes",ocr):
            self.assertIn("Error 42",watcher.check(err,self.inst))
            self.ctx.menu_windows.clear()
            watcher._popup_cache.clear()
            pops.pop()
            def vanished(img):
                pops.clear()
                return [("Error Log",None,.99)]
            with patch.object(vision,"ocr_boxes",vanished):
                self.assertIsNone(watcher.check(err,self.inst))

    def test_error_log_in_inline_menu_excluded_but_other_error_visible(self):
        main=SimpleNamespace(hwnd=1,pid=5)
        watcher=errwatch.ErrWatch(self.ctx.monitor_copy())
        err={"props":{"触发类型":"弹窗关键字","关键字":"Error"}}
        self.ctx.menu_state.overlays[2]=menus.Overlay(self.a,((0,0,100,30),),False)
        lines=[("Error Log",(0,1,60,16),1)]
        with patch.object(watcher,"_main",return_value=main),patch.object(menus.window,"info",return_value=main),              patch.object(menus.window,"popups",return_value=[dict(hwnd=2,title="Settings")]),              patch.object(menus.capture,"print_window",return_value=self.a),patch.object(vision,"ocr_boxes",return_value=lines):
            self.assertIsNone(watcher.check(err,self.inst))
            self.a[0,0,0]=0
            lines.append(("Error 42",(0,50,60,16),1))
            self.assertIn("Error 42",watcher.check(err,self.inst))

    def test_confirmed_menu_is_not_a_page_or_output(self):
        reader=self.ctx.monitor_copy()
        page=dict(id="pop",name="页面",props={"特征图":vision.encode_image(self.a)})
        main=SimpleNamespace(hwnd=1,pid=5)
        pop=SimpleNamespace(hwnd=2,pid=5)
        self.ctx.menu_windows[2]="stamp"
        self.ctx.menu_state.roots[2]=1
        with patch.object(reader,"bound_process",return_value=(5,10)),patch.object(reader,"check_target"),              patch.object(inputq,"menu_valid",return_value=True),patch.object(menus.window,"process_windows",return_value=[pop,main]),              patch.object(menus.window,"info",side_effect=lambda h:main if h==1 else pop),              patch.object(reader,"_background",side_effect=lambda w:self.home if w is main else self.a),              patch.object(menus.window,"window_rect",return_value=(0,0,760,450)):
            self.assertEqual(reader.page_status(page,self.inst),0)
            self.assertIsNone(reader.find_page(page,self.inst))
            self.ctx.menu_windows.clear()
            self.assertEqual(reader.page_status(page,self.inst),1)

    def test_inline_overlay_unknown_retry_and_clear(self):
        reader=self.ctx.monitor_copy()
        page=self.inst["page"][0]
        after=self.home.copy()
        after[20:110,100:268]=self.a
        self.ctx.menu_state.overlays[1]=menus.Overlay(self.home,((100,20,168,90),),False)
        with patch.object(reader,"_windows_for",return_value=[1]),patch.object(reader,"check_target"),              patch.object(menus.window,"info"),patch.object(reader,"_background",side_effect=[after,after,self.home,None]):
            with self.assertRaises(objects.MenuOccluded):
                reader.page_status(page,self.inst)
            reading=reader.output_steps(dict(id="status",name="状态",props={"所在页面":"home","形式":"页面状态",
                "读取方式":"单次读取","稳定判据":"不判断"}),self.inst)
            self.assertEqual(next(reading),.7)
            self.ctx.menu_state.overlays.clear()
            with self.assertRaises(StopIteration) as end:
                next(reading)
            self.assertEqual(end.exception.value,1)
            self.assertEqual(reader.page_status(page,self.inst),0)

    def test_menu_filter_does_not_hide_real_alert(self):
        main=SimpleNamespace(hwnd=1,pid=5)
        self.ctx.menu_state.references[2]=("Error log", self.a.copy())
        self.ctx.menu_windows[2]="stamp"
        reader=self.ctx.monitor_copy()
        watcher=SimpleNamespace(ctx=reader,_popup_cache={})
        pops=[dict(hwnd=2,title="Error log"),dict(hwnd=3,title="Error")]
        with patch.object(inputq,"menu_valid",return_value=True),patch.object(menus.window,"popups",return_value=pops),patch.object(menus.capture,"print_window",return_value=self.a),patch.object(menus.window,"info",return_value=main):
            self.assertEqual([p["hwnd"] for p,_ in errwatch.ErrWatch._popup_imgs(watcher,main)],[3])


class MenuDesktop(unittest.TestCase):
    def setUp(self):
        self.cfg,self.inst,self.cmd,self.home,self.a,self.b=fixture()
        self.ctx=objects.Ctx(self.cfg)
        self.actions=[]
        self.depth=0
        self.pos=(0,0)
        self.inline=False
        self.pending=False
        self.fg=1
        self.boxes={1:(0,0,760,450),2:(100,51,168,90),3:(270,81,168,90)}
        self.stamps={h:SimpleNamespace(rect=r,identity=(5,8,"MenuWindow",90)) for h,r in self.boxes.items()}
        self.imgs={1:self.home,2:self.a,3:self.b}
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        def mock(obj,name,func):
            self.stack.enter_context(patch.object(obj,name,func))
        mock(inputq,"_send",self.send)
        mock(inputq,"keys",self.escape)
        mock(inputq,"_click_target",lambda a,b,c:a==(c or b))
        mock(inputq,"visible_menus",self.visible)
        mock(inputq,"menu_valid",lambda h,m,s:self.visible(m).get(h)==s)
        mock(inputq.win32api,"SetCursorPos",self.move)
        mock(inputq.win32api,"GetCursorPos",lambda:self.pos)
        mock(menus.win32gui,"GetForegroundWindow",lambda:self.fg)
        mock(menus.win32gui,"IsWindow",lambda h:h in self.visible(1) or h==1)
        mock(menus.win32gui,"IsWindowVisible",lambda h:h in self.visible(1) or h==1)
        mock(menus.win32gui,"WindowFromPoint",self.at)
        mock(menus.window,"window_rect",lambda h:self.boxes[h])
        mock(menus.capture,"grab_window",self.grab)
        mock(menus.capture,"grab_region",self.region)
        mock(objects.Ctx,"check_target",lambda *a:None)
        mock(objects.Ctx,"bound_process",lambda *a:(8,9))
        mock(objects.Ctx,"find_page",lambda *a:(1,self.home,(0,0),{"method":"整页"}))

    def visible(self,h):
        return {} if self.inline else {k:self.stamps[k] for k in range(2,self.depth+2)}

    def grab(self,h,activate=False):
        img=self.imgs[h].copy()
        if self.inline:
            for k in range(2,self.depth+2):
                x,y,w,d=self.boxes[k]
                img[y:y+d,x:x+w]=self.imgs[k]
        return img,self.boxes[h],h==1

    def region(self,x,y,w,h):
        k=self.at((x,y))
        ox,oy=self.boxes[k][:2]
        return self.grab(k)[0][y-oy:y-oy+h,x-ox:x-ox+w]

    def at(self,p):
        for k in reversed(self.visible(1)):
            x,y,w,h=self.boxes[k]
            if x<=p[0]<x+w and y<=p[1]<y+h:
                return k
        return 1

    def move(self,pos):
        self.pos=pos
        if self.depth==1 and pos==(159,96):
            self.depth=2
            self.actions.append("hover")

    def send(self,*events,**kw):
        if self.depth==0:
            self.depth=1
            self.actions.append("open")
        elif self.depth==2:
            self.depth=0
            self.actions.append("final")
        else:
            self.fail("unexpected click")

    def escape(self,fg,key):
        self.assertEqual(key,"esc")
        self.assertGreater(self.depth,0)
        self.depth-=1
        self.actions.append("esc")

    def go(self,**kw):
        return menus.run(self.ctx,self.cmd,self.inst,False,**kw)

    def test_full(self):
        self.ctx.click_command(self.cmd,self.inst,False)
        self.assertEqual(self.actions,["open","hover","final"])
        self.assertFalse(self.ctx.menu_windows)

    def test_new_dialog_after_final_is_left_alone(self):
        def send(*events):
            self.send(*events)
            if self.actions[-1] == "final":
                self.fg = 99
        with patch.object(inputq, "_send", send):
            self.go()
        self.assertEqual(self.actions, ["open", "hover", "final"])
        self.ctx.require_action(self.inst)

    def test_only_last_level_disappears(self):
        def send(*events):
            self.send(*events)
            if self.actions[-1] == "final":
                self.depth = 1
        with patch.object(inputq, "_send", send), self.assertRaisesRegex(ObjError, "末次点击已发送"):
            self.go()
        self.assertEqual(self.actions, ["open", "hover", "final"])
        with self.assertRaisesRegex(ObjError, "禁止键鼠"):
            self.ctx.require_action(self.inst)

    def test_inline(self):
        self.inline=True
        for s,img in zip(self.cmd["steps"],[self.a,self.b]):
            s["separate"]=False
            s["props"]["菜单范围_label"]=vision.encode_image(img)
        self.go()
        self.assertEqual(self.actions,["open","hover","final"])

    def test_preview_no_final(self):
        self.go(mode="preview")
        self.assertEqual(self.actions,["open","hover","esc","esc"])

    def test_capture_prefix(self):
        self.cmd["steps"][1]={}
        shot=self.go(mode="capture",capture_index=1)
        np.testing.assert_array_equal(vision.decode_image(shot["image"]),self.b)
        self.assertTrue(shot["separate"])
        self.assertEqual(self.actions,["open","hover","esc","esc"])

    def test_ticket_single_use(self):
        tester=diagnostics.Tester()
        req=dict(type="menu",config=self.cfg,id="menu1")
        entry=tester.preview(req)
        self.assertTrue(entry["ok"],entry.get("error"))
        self.assertNotIn("ticket",entry)
        preview=tester.preview(dict(req,menuMode="preview"))
        once=dict(ticket=preview["ticket"],menuMode="run")
        res=tester.once(once,lambda hk:None)
        self.assertTrue(res["ok"],res.get("error"))
        self.assertEqual(len(res["menus"]),2)
        self.assertFalse(tester.once(once,lambda hk:None)["ok"])
        self.assertNotIn("final",self.actions)

    def test_manual_capture_under_cursor(self):
        tester=diagnostics.Tester()
        req=dict(type="menu",config=self.cfg,id="menu1",menuMode="manual",index=1,delay=8)
        self.cmd["steps"][0]={}
        for bad in (0, 61, True, 2.5):
            self.assertFalse(tester.preview(dict(req,delay=bad))["ok"])
        for inline in (False,True):
            self.inline=inline
            self.depth=0
            preview=tester.preview(req)
            def user(seconds):
                self.assertEqual(seconds,8)
                self.depth,self.pos=2,(300,100)
            with patch.object(diagnostics.Report,"wait",side_effect=user):
                res=tester.once(dict(ticket=preview["ticket"],menuMode="run"),lambda hk:None)
            self.assertTrue(res["ok"],res.get("error"))
            shot=res["capture"]
            self.assertEqual(shot["separate"],not inline)
            np.testing.assert_array_equal(vision.decode_image(shot["image"]),self.grab(1 if inline else 3)[0])
            self.assertFalse(self.actions)

    def test_manual_capture_rejects_wrong_focus_and_cancel(self):
        tester=diagnostics.Tester()
        req=dict(type="menu",config=self.cfg,id="menu1",menuMode="manual",index=0)
        for cancel in (False,True):
            preview=tester.preview(req)
            def user(seconds):
                if cancel:
                    tester.stop.set()
                else:
                    self.fg=777
            with patch.object(diagnostics.Report,"wait",side_effect=user):
                res=tester.once(dict(ticket=preview["ticket"]),lambda hk:None)
            self.assertFalse(res["ok"])
            self.assertNotIn("capture",res)
            self.assertFalse(self.actions)

    def test_interrupt_before_ocr(self):
        self.cmd["steps"][0]["method"]="区域 OCR"
        self.ctx.menu_pending=lambda:self.depth==1 and "interrupt" not in self.actions
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        def ocr(*_):
            self.actions.append("ocr")
            return [("Calibrate",(6,32,106,27),.98)]
        with patch.object(vision,"ocr_boxes",ocr):
            self.go()
        self.assertEqual(self.actions,["open","esc","interrupt","open","ocr","hover","final"])

    def test_pause_in_handler_reopens_without_nested_dispatch(self):
        from test_monitor_rules import started, example
        e=started(example())
        e.in_handler=True
        e.status="running"
        self.ctx.menu_pending=e.ctx.menu_pending
        self.ctx.menu_paused=e.ctx.menu_paused
        self.ctx.menu_dispatch=e.ctx.menu_dispatch
        def trigger(*events,**kw):
            self.send(*events,**kw)
            if self.actions==["open"]:
                e.pause()
        original=e._check
        def resume():
            if not e._resume.is_set():
                self.assertEqual(self.actions,["open","esc"])
                self.actions.append("resume")
                e.resume()
            original()
        with patch.object(inputq,"_send",trigger), patch.object(e,"_check",resume), patch.object(
                e,"_pending_monitors",return_value=["10"]),patch.object(e,"_dispatch_monitors") as nested:
            self.go()
            nested.assert_not_called()
        self.assertEqual(self.actions,["open","esc","resume","open","hover","final"])

    def test_navigation_dispatch_before_next_click(self):
        page=dict(name="目标页面",props={"稳定时间(ms)":0})
        cmd=dict(id="go",name="继续")
        self.ctx.menu_pending=lambda:self.actions[-1:]==["final"]
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        with patch.object(self.ctx,"command_target",return_value=(1,(100,50,"单击"))), patch.object(
                inputq,"click",side_effect=lambda *_:self.actions.append("next")),patch.object(inputq,"move_away"):
            self.actions.append("final")
            self.ctx._wait_page(page,self.inst,"菜单")
            self.ctx.click_command(cmd,self.inst,False)
        self.assertEqual(self.actions,["final","interrupt","next"])

    def test_interrupt_replay(self):
        self.ctx.menu_pending=lambda:self.depth==1 and "interrupt" not in self.actions
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        self.go()
        self.assertEqual(self.actions,["open","esc","interrupt","open","hover","final"])

    def test_fails_to_close_no_replay(self):
        self.ctx.menu_pending=lambda:self.depth==1
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        with patch.object(inputq,"keys",lambda *a:None),self.assertRaisesRegex(ObjError,"禁止重复"):
            self.go()
        self.assertEqual(self.actions,["open","interrupt"])

    def test_blocked_click(self):
        with patch.object(inputq,"_click_target",lambda a,h,m:m!=3),self.assertRaisesRegex(ObjError,"遮挡"):
            self.go()
        self.assertNotIn("final",self.actions)

    def test_stop_during_expand(self):
        def stop(sec):
            if self.depth:raise inputq.Aborted()
        with patch.object(inputq,"sleep",stop),self.assertRaises(inputq.Aborted):
            self.go()
        self.assertEqual(self.actions,["open"])

    def test_moved_popup_does_not_count_as_closed(self):
        self.ctx.menu_pending=lambda:self.depth==1
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        def relocate(fg,key):
            self.stamps[2]=SimpleNamespace(rect=(300,220,168,90))
        with patch.object(inputq,"keys",relocate),self.assertRaisesRegex(ObjError,"禁止重复"):
            self.go()
        self.assertEqual(self.actions,["open","interrupt"])

    def test_unconfirmed_window_interrupt_never_replays(self):
        self.ctx.menu_pending=lambda:self.depth>0
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        with patch.object(inputq,"visible_menus",return_value={}),self.assertRaisesRegex(ObjError,"禁止重复"):
            self.go()
        self.assertEqual(self.actions,["open","interrupt"])

    def test_interrupt_during_double_click(self):
        self.cmd["steps"][-1]["action"]="双击"
        self.ctx.menu_pending=lambda:"click1" in self.actions
        self.ctx.menu_dispatch=lambda:self.actions.append("interrupt")
        def click(*args):
            if self.depth==2 and "click1" not in self.actions:self.actions.append("click1")
            else:self.send(*args)
        with patch.object(inputq,"_send",click):
            self.go()
        self.assertEqual(self.actions,["open","hover","click1","final"])

    def test_popup_class_substitution(self):
        self.cmd["steps"][0]["windowClass"]="NotTheSame"
        with self.assertRaisesRegex(ObjError,"弹窗类型"):
            self.go()
        self.assertEqual(self.actions,["open"])

    def test_cursor_moved(self):
        with patch.object(inputq.win32api,"GetCursorPos",return_value=(1,1)), self.assertRaisesRegex(ObjError,"鼠标"):
            self.go()
        self.assertEqual(self.actions,[])

    def test_hover_popup_takes_foreground_before_mouse_check(self):
        def hover(pos):
            self.move(pos)
            if self.depth==2:
                self.fg=3
        with patch.object(inputq.win32api,"SetCursorPos",hover):
            self.go()
        self.assertEqual(self.actions,["open","hover","final"])

    def test_hover_rejects_foreign_focus(self):
        def hover(pos):
            self.move(pos)
            if self.depth==2:
                self.fg=66
        with patch.object(inputq.win32api,"SetCursorPos",hover),self.assertRaisesRegex(ObjError,"失去焦点"):
            self.go()
        self.assertNotIn("final",self.actions)

    def test_unknown_close_blocks_same_instrument_before_handler(self):
        self.ctx._processes[self.inst["id"]]=(8,9)
        self.ctx._processes["alias"]=(8,9)
        self.ctx._processes["second"]=(10,11)
        self.ctx.menu_pending=lambda:self.depth==1
        def handler():
            for call in (lambda:self.ctx.click_command(self.cmd,self.inst),lambda:self.ctx.goto_page({},self.inst),
                         lambda:self.ctx.write_input({},self.inst,1),lambda:self.ctx.click_command(
                             {},dict(id="alias",name="alias"))):
                with self.assertRaisesRegex(ObjError,"禁止键鼠"):
                    call()
            self.ctx.require_action(dict(id="second",name="second"))
            self.actions.append("interrupt")
        self.ctx.menu_dispatch=handler
        with patch.object(inputq,"keys",lambda *a:None),self.assertRaisesRegex(ObjError,"禁止重复"):
            self.go()
        self.assertEqual(self.actions,["open","interrupt"])
        with self.assertRaisesRegex(ObjError,"禁止键鼠"):
            self.ctx.click_command(self.cmd,self.inst)

    def test_modal_focus_stolen(self):
        self.fg=66
        with self.assertRaisesRegex(ObjError,"失去焦点"): self.go()
        self.assertEqual(self.actions,[])

    def test_inline_capture(self):
        self.inline=True
        r=self.go(mode="capture",capture_index=0)
        self.assertFalse(r["separate"])
        self.assertEqual(self.actions,["open"])

    def test_never_confirm_wrong_row_after_ocr(self):
        self.cmd["steps"][1]["method"]="区域 OCR"
        def ocr(*args):
            self.imgs[3]=panel("Auto","Wrong","Custom")
            return [("Manual",(6,32,106,27),.97)]
        with patch.object(vision,"ocr_boxes",ocr),self.assertRaises(ObjError):
            self.go()
        # 末级点击没有发出：错误的行绝不点击，已展开的两级菜单按 Esc 逐级收起。
        self.assertEqual(self.actions,["open","hover","esc","esc"])
