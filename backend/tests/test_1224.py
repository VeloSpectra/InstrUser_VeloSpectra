"""1.2.24 单选分格和线性刻度。所有屏幕和鼠标操作均由本地替身完成。"""
import unittest
from contextlib import ExitStack
from unittest.mock import patch
import numpy as np

from test_phase1 import config, instrument, node
from velo import capture, controls as c, engine, inputq, objects, vision


class CalibratedControls(unittest.TestCase):
    def setUp(self):
        self.i = instrument()
        self.o = self.i["input"][0]
        self.p = self.o["props"]
        self.p.update(回读校验="否")
        self.ctx = objects.Ctx(dict(instruments=[self.i]))
        self.frame = np.zeros((112, 220, 3), np.uint8)
        self.box = (10, 26, 160, 56)
        self.org = (100, 200)
        self.actions = []
        self.nextframe = self.frame
        stack = ExitStack()
        self.addCleanup(stack.close)
        inputq.reset()
        def mock(module, name, **kwargs):
            return stack.enter_context(patch.object(module, name, **kwargs))
        mock(self.ctx, "goto_page")
        mock(self.ctx, "check_target")
        mock(self.ctx, "_locate_box", side_effect=lambda *a: (3, self.frame, self.org, self.box))
        mock(capture, "grab_window", side_effect=lambda *a, **kw: (self.nextframe, (*self.org, 220, 112), True))
        mock(inputq, "sleep")
        mock(inputq, "move_away")
        def click(h, x, y, **kw):
            if "before_commit" in kw:
                kw["before_commit"]()
            self.actions.append((x, y))
        def drag(h, start, end, *, before_press):
            before_press()
            self.actions.append((start, end))
        mock(inputq, "click", side_effect=click)
        mock(inputq, "drag", side_effect=drag)
        self.marker = np.random.default_rng(24).integers(0, 255, (8,10,3), dtype=np.uint8)

    def read(self, inp=True):
        return c.read_once(self.ctx, self.o, self.i, inp)

    def write(self, value):
        return self.ctx.write_input(self.o, self.i, value)

    def radio(self):
        self.p.update(数据类型="单选", 选项="Halogen\nDeuterium\nHg-Ar\nOff",
                      行数="2", 列数="2", 选中标记图=vision.encode_image(self.marker))

    def test_2x2_light_source(self):
        self.radio()
        for n, name in enumerate(("Halogen", "Deuterium", "Hg-Ar", "Off")):
            self.frame[:] = 0
            x, y = 17 + (n % 2)*80, 36 + (n//2)*28
            self.frame[y:y+8, x:x+10] = self.marker
            self.assertEqual(self.read(), name)
            self.write(name)
            self.assertFalse(self.actions)
        for name in ("Halogen","Deuterium","Hg-Ar"):
            self.write(name)
        self.frame[:] = 0
        self.frame[36:44,17:27] = self.marker
        self.write("Off")
        self.assertEqual(self.actions, [(150,240),(230,240),(150,268),(230,268)])

    def test_semicolon_grid_spaces_read_click_and_list(self):
        self.radio()
        self.p["选项"] = " Halogen Light ; Deuterium Lamp \r\n Hg  Ar； All Off \r\n"
        self.o["values"] = ["Hg  Ar", "All Off"]
        c.validate_choice_list(self.o)
        self.assertEqual(c.option_names(self.o), ["Halogen Light", "Deuterium Lamp", "Hg  Ar", "All Off"])
        self.frame[64:72,17:27] = self.marker
        self.assertEqual(self.read(), "Hg  Ar")
        self.write("Hg  Ar")
        self.write("All Off")
        self.write("Deuterium Lamp")
        self.assertEqual(self.actions, [(230,268), (230,240)])

    def test_invalid_semicolon_rows_do_not_shift_clicks(self):
        self.radio()
        self.frame[36:44,17:27] = self.marker
        for raw, msg in [("A;B;C\nD", "第 1 行"), ("A;B\nC;", "第 2 行第 2 列"),
                         ("A;B\n;D", "第 2 行第 1 列"), ("A;B\n\nC;D", "第 2 行"),
                         ("A;B\nC; B ", "重复"), ("A;B\nC;D\nE;F", "单选组")]:
            self.p["选项"] = raw
            with self.subTest(raw=raw), self.assertRaisesRegex(c.ObjError, msg):
                self.write("B")
        self.assertFalse(self.actions)

    def test_preflight_reports_bad_grid_once(self):
        self.radio()
        self.p["选项"] = "Halogen;Deuterium\nHg Ar;"
        cfg = config({"1":node("start",2), "2":node("set_input",3,ref="v",value="Hg Ar",errmon="4"),
                      "3":node("end"), "4":node("monitor",5,None,trig="流程触发"), "5":node("monitor_end")})
        cfg["instruments"] = [self.i]
        with self.assertRaisesRegex(RuntimeError, "第 2 行第 2 列") as err:
            engine.Engine().preflight(cfg, "F")
        self.assertEqual(str(err.exception).count("第 2 行第 2 列"), 1)
        self.p["选项"] += "All Off"
        engine.Engine().preflight(cfg, "F")

    def test_single_column_and_dropdown_keep_spaces(self):
        self.radio()
        self.p.update(行数="2", 列数="1", 选项="Warm White\nCool White")
        self.assertEqual(c.radio_shape(self.o), (2,1))
        self.assertEqual(c.option_names(self.o), ["Warm White", "Cool White"])
        self.p.update(数据类型="下拉", 选项="A; B\nC； D")
        self.assertEqual(c.option_names(self.o), ["A; B", "C； D"])

    def test_ambiguous_and_empty_radio_no_action(self):
        self.radio()
        with self.assertRaisesRegex(c.ObjError, "唯一"):
            self.write("Off")
        self.frame[36:44,17:27] = self.frame[64:72,97:107] = self.marker
        with self.assertRaisesRegex(c.ObjError, "唯一"):
            self.write("Off")
        self.assertFalse(self.actions)

    def test_shape_validation_and_old_layout(self):
        self.radio()
        self.assertEqual(list(c.radio_cells(self.o, 161, 57))[-1], (80,28,161,57))
        for rows, cols in ((3,2),(1,0),("1.5",2),(-1,1)):
            self.p.update(行数=rows, 列数=cols)
            with self.assertRaises(c.ObjError):
                c.radio_shape(self.o)
        del self.p["行数"], self.p["列数"]
        self.assertEqual(c.radio_shape(self.o), (1,4))
        self.p["排列"]="纵向"
        self.assertEqual(c.radio_shape(self.o), (4,1))
        self.p["选项"]="A\nA"
        with self.assertRaisesRegex(c.ObjError,"重复"):
            c.radio_shape(self.o)

    def slider(self):
        self.p.update(数据类型="滑块", 输入方式="点击", 填充颜色="#0080ff")
        self.box=(10, 26, 100, 16)
        self.frame[26:42,10:35]=(255,128,0)

    def auto(self, out=False, above=False):
        self.slider()
        key = "框位置" if out else "输入框位置"
        if out:
            self.p["形式"]="进度条"
            del self.p["数据类型"]
        self.p.update(数值模式="自动读取刻度")
        self.p[key+"_offset"]=dict(dx=0,dy=10,w=100,h=16)
        self.p[key+"_ticks"]={"scale":dict(dx=-5,dy=-10 if above else 30,w=110,h=12)}

    def test_legacy_manual_reverse_and_clamp(self):
        self.slider()
        self.assertEqual(self.read(), .25)
        self.assertEqual(self.write(17), "1")
        self.p.update(数值模式="手动填写范围", 左端值="12.5", 右端值="-7.5")
        self.assertAlmostEqual(self.read(), 7.5)
        self.assertEqual(self.write("7.5"), "7.5")
        self.assertEqual(self.write(-100), "-7.5")
        self.assertEqual(self.write(400), "12.5")
        self.assertEqual(self.actions, [(209,234),(135,234),(209,234),(110,234)])
        self.p["右端值"]="12.50"
        with self.assertRaisesRegex(c.ObjError, "不能相同"):
            self.read()

    def test_auto_progress_above_and_below(self):
        for above in [False,True]:
            self.auto(out=True,above=above)
            with patch.object(vision, "axis_ticks",return_value=[(10,100),(60,0),(109,-100)]) as ticks:
                self.assertEqual(self.read(False), 50)
                self.assertEqual(ticks.call_args.args[1:], ((5,6 if above else 46,110,12),"x"))
                self.assertTrue(ticks.call_args.kwargs["strict"])
            self.assertEqual(c.scale_rect(self.o,(20,52,200,32)), (10,12 if above else 92,220,24))

    def test_auto_limits_and_readback_in_physical_units(self):
        self.auto()
        self.p["回读校验"]="是"
        with patch.object(vision,"axis_ticks",return_value=[(10,-1000),(60,0),(109,1000)]):
            self.assertEqual(self.write(-500), "-500")
            self.assertEqual(self.write(-495), "-495")
            self.p["回读误差"]="2"
            with self.assertRaisesRegex(c.ObjError,"不一致"):
                self.write(-495)
            self.p["回读校验"]="否"
            self.assertEqual(self.write(4000), "1000")
        self.assertEqual(self.actions, [(135,234)]*3+[(209,234)])

    def test_invalid_ocr_no_click(self):
        self.auto()
        for ticks in [[],[(10,0)],[(10,2),(109,2)],[(40,0),(109,1)],[(10,0),(60,9),(109,10)]]:
            with patch.object(vision, "axis_ticks",return_value=ticks),self.assertRaises(c.ObjError):
                self.write(1)
        self.p["输入框位置_ticks"]["scale"]["dy"]=12
        with self.assertRaisesRegex(c.ObjError,"不要包含轨道"):
            self.write(0)
        self.assertFalse(self.actions)

    def test_drag_physical_travel(self):
        self.auto()
        self.p.update(输入方式="拖动", 滑块图_label=vision.encode_image(self.marker))
        self.frame[30:38,10:20]=self.marker
        with patch.object(vision,"axis_ticks",return_value=[(15,20),(104,-20)]):
            self.assertEqual(self.write(0), "0")
            self.assertEqual(self.actions,[((115,234),(160,234))])

    def test_changed_scale_blocks_click_and_drag(self):
        self.auto()
        self.p.update(滑块图_label=vision.encode_image(self.marker))
        self.frame[30:38,10:20]=self.marker
        self.nextframe=self.frame.copy()
        self.nextframe[49,15]=255
        original=[(15,0),(104,100)]
        changed=[(15,0),(104,200)]
        for mode in ["点击","拖动"]:
            self.p["输入方式"]=mode
            with patch.object(vision, "axis_ticks",side_effect=[original,changed]),self.assertRaisesRegex(c.ObjError,"范围发生变化"):
                self.write(50)
        self.assertFalse(self.actions)
        self.p["输入方式"]="点击"
        with patch.object(vision,"axis_ticks",return_value=original):
            self.write(50)
        self.assertEqual(self.actions,[(160,234)])


if __name__ == "__main__":
    unittest.main()
