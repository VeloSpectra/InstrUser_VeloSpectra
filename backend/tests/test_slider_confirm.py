"""滑块拖动、按钮确认和鼠标释放。单元测试中不接触真实键鼠。"""
from contextlib import ExitStack
import unittest
from unittest.mock import patch
import numpy as np

from test_phase1 import instrument
from test_1216 import numeric_target, prepare
from velo import inputq, controls, objects, vision, capture


class DragEvents(unittest.TestCase):
    def setUp(self):
        self.cursor = (0, 0)
        self.events = []
        self.front = 3
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.addCleanup(inputq.estop.clear)
        inputq.reset()
        def mock(module,key,**kw):
            return stack.enter_context(patch.object(module,key,**kw))
        mock(inputq, "_ensure_front")
        mock(inputq.window, "window_rect", return_value=(0,0,300,200))
        mock(inputq.win32gui,"GetForegroundWindow",side_effect=lambda:self.front)
        mock(inputq.win32gui,"WindowFromPoint",return_value=3)
        mock(inputq,"_same_app",return_value=True)
        mock(inputq.win32api,"GetAsyncKeyState",return_value=0)
        mock(inputq.win32api,"GetCursorPos",side_effect=lambda:self.cursor)
        mock(inputq.win32api,"SetCursorPos",side_effect=self.move)
        mock(inputq,"_send",side_effect=lambda m,release=False:self.events.append((m.u.mi.dwFlags,release)))
        self.wait=mock(inputq,"sleep")

    def move(self, pos):
        self.cursor=pos

    def run_drag(self):
        inputq.drag(3,(15,20),(125,20),before_press=lambda:None)

    def test_reaches_target_and_releases(self):
        self.run_drag()
        self.assertEqual(self.cursor,(125,20))
        self.assertEqual(self.events,[(2,False),(4,True)])

    def test_drops_focus_releases_without_reactivation(self):
        def lose_focus(_):
            if self.events:
                self.front=5
        self.wait.side_effect=lose_focus
        with self.assertRaises(inputq.InputError):
            self.run_drag()
        self.assertEqual(self.events,[(2,False),(4,True)])
        self.assertEqual(self.cursor,(15,20))

    def test_stop_after_mouse_down(self):
        def stop(_):
            if self.events:
                inputq.estop.set()
                inputq.check()
        self.wait.side_effect=stop
        with self.assertRaises(inputq.Aborted):
            self.run_drag()
        self.assertEqual(self.events,[(2,False),(4,True)])

    def test_target_blocked_before_press(self):
        with patch.object(inputq,"_same_app",return_value=False),self.assertRaises(inputq.InputError):
            self.run_drag()
        self.assertFalse(self.events)


class InputButton(unittest.TestCase):
    def setUp(self):
        self.inst=instrument()
        self.o=self.inst["input"][0]
        self.p=self.o["props"]
        self.ctx=objects.Ctx(dict(instruments=[self.inst]))
        self.screen=np.zeros((62,245,3),np.uint8)
        self.tpl=np.random.default_rng(453).integers(0,255,(12,20,3),dtype=np.uint8)
        self.screen[10:22,180:200]=self.tpl
        self.screen[15:27,30:50]=self.tpl
        self.p.update(数据类型="数字",回读校验="否",确认方式="按钮命令",
                      确认按钮_label=vision.encode_image(self.tpl),
                      确认按钮_rects={"crop":dict(x=180,y=10,w=20,h=12)})
        self.org=(-350,90)
        self.box=(10,10,120,20)
        stack=ExitStack()
        self.addCleanup(stack.close)
        def mock(module,key,**kw):
            return stack.enter_context(patch.object(module,key,**kw))
        mock(self.ctx,"goto_page")
        mock(self.ctx,"check_target")
        mock(self.ctx,"_locate_box",return_value=(3,self.screen,self.org,self.box))
        self.page=mock(self.ctx,"_visible_match",return_value={"method":"整页"})
        self.grab=mock(capture,"grab_window",return_value=self.frame(self.screen))
        mock(inputq,"sleep")
        mock(inputq,"move_away")
        mock(inputq.window,"window_rect",return_value=(0,0,245,62))
        self.presses=[]
        def click(h,x,y,**kw):
            if "before_commit" in kw:
                kw["before_commit"]()
            self.presses.append((x,y))
        self.click=mock(inputq,"click",side_effect=click)
        self.keys=mock(inputq,"keys")
        self.send=mock(inputq,"type_text")
        self.drag=mock(inputq,"drag",side_effect=lambda *a,before_press:before_press())
        self.paste=mock(inputq,"paste_table")

    def frame(self,img):
        return img,(*self.org,245,62),True

    def write(self,v="25"):
        return self.ctx.write_input(self.o,self.inst,v)

    def test_one_button_after_number_or_text(self):
        for k in ("数字","文本"):
            self.p["数据类型"]=k
            self.presses.clear()
            self.write()
            self.assertEqual(self.presses,[(-280,110),(-160,106)])
        self.assertEqual(self.keys.call_count,2)
        self.assertEqual(self.send.call_count,2)

    def test_table_button_once_after_last_value(self):
        self.p.update(数据类型="表格",行数=2,列数=2)
        for method in ["逐格写入","整表粘贴"]:
            self.p["写入方式"]=method
            self.presses.clear()
            self.write([[1,2],[3,4]])
            self.assertEqual(self.presses.count((-160,106)),1)
            self.assertEqual(self.presses[-1],(-160,106))
        self.assertEqual(self.send.call_count,4)
        self.assertEqual(self.paste.call_count,1)

    def test_changed_button_does_not_follow_duplicate(self):
        changed=self.screen.copy()
        changed[10:22,180:200]=0
        self.grab.side_effect=[self.frame(self.screen), self.frame(changed)]
        with self.assertRaisesRegex(objects.ObjError,"确认失败"):
            self.write()
        self.send.assert_called_once()
        self.assertEqual(self.presses,[(-280,110)])

    def test_bad_config_rejected_before_input(self):
        del self.p["确认按钮_label"]
        with self.assertRaisesRegex(objects.ObjError,"确认按钮"):
            self.write()
        self.click.assert_not_called()
        for props,reason in [(dict(确认方式="按钮命令"),"确认按钮"),(dict(数据类型="滑块",输入方式="拖动"),"滑块图"),
                             (dict(数据类型="滑块",输入方式="未知"),"输入方式")]:
            cfg=numeric_target("数值","0.2")
            cfg["instruments"][0]["input"][0]["props"].update(props)
            with self.assertRaisesRegex(RuntimeError,reason):
                prepare(cfg)

    def test_switch_page_no_confirmation(self):
        self.page.return_value=None
        with self.assertRaisesRegex(objects.ObjError,"输入页面"):
            self.write()
        self.assertEqual(self.presses,[(-280,110)])

    def test_drag_then_confirm_and_noop(self):
        self.p.update(数据类型="滑块",输入方式="拖动",滑块图_label=vision.encode_image(self.tpl))
        self.write("0.75")
        self.assertEqual(self.drag.call_args.args,(3,(-310,111),(-255,111)))
        self.assertEqual(self.presses,[(-160,106)])
        self.p["确认方式"]="不确认"
        self.write("0.2")
        self.assertEqual(self.drag.call_count,1)
        self.assertEqual(len(self.presses),1)

    def test_two_thumbs_or_moved_before_press(self):
        self.p.update(数据类型="滑块",输入方式="拖动",滑块图_label=vision.encode_image(self.tpl),确认方式="不确认")
        self.screen[15:27,70:90]=self.tpl
        with self.assertRaisesRegex(objects.ObjError,"多个滑块"):
            self.write(".7")
        self.drag.assert_not_called()
        moved=self.screen.copy()
        moved[15:27,30:50]=0
        self.screen[15:27,70:90]=0
        self.grab.return_value=self.frame(moved)
        with self.assertRaisesRegex(objects.ObjError,"移入后"):
            self.write(".7")

    def test_no_repeat_on_readback_mismatch(self):
        self.p.update(数据类型="滑块",输入方式="拖动",滑块图_label=vision.encode_image(self.tpl),回读校验="是")
        with self.assertRaisesRegex(objects.ObjError,"未重复操作"):
            self.write(".7")
        self.assertEqual(self.drag.call_count,1)
        self.assertEqual(self.presses,[(-160,106)])
