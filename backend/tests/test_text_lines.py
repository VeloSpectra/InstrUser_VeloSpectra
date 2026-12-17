"""输出文本模式。每个对象仍只产生一个文本值。"""
import unittest
from unittest.mock import patch
import numpy as np

from test_1216 import prepare
from test_1221 import setup_graph, graph
from velo import controls, vision
from velo.objects import Ctx, ObjError


def output(**props):
    return graph("log", "输出框", 数据类型="文本", 读取方式="单次读取", **props)


class LogTextTests(unittest.TestCase):
    def setUp(self):
        self.ctx = Ctx({"instruments":[]})
        image = np.zeros((90,220,3), np.uint8)
        location = (15, image, (0,0), (0,0,220,90))
        locate = patch.object(self.ctx,"_locate_box",return_value=location)
        locate.start()
        self.addCleanup(locate.stop)
        self.words = [
            ("   ", (70,77,80,10), .1),
            ("STOP", (70,51,86,12), .97),
            ("运行", (70,7,90,16), .92),
            ("停止", (70,30,90,11), .94),
            ("12:01", (2,29,46,12), .95),
            ("12:00", (2,8,46,12), .91),
            ("12:02", (2,52,46,12), .96),
        ]

    def test_line_order_split_columns_and_tail(self):
        with patch.object(vision, "ocr_boxes", return_value=self.words):
            for mode,n,expected in [
                ("多行文本",0,"12:00 运行\n12:01 停止\n12:02 STOP"),
                ("最后一行",0,"12:02 STOP"),
                ("最后 N 行",1,"12:02 STOP"),
                ("最后 N 行",2,"12:01 停止\n12:02 STOP"),
                ("最后 N 行",9,"12:00 运行\n12:01 停止\n12:02 STOP"),
            ]:
                with self.subTest(mode=mode,n=n):
                    v = self.ctx.read_output(output(文本模式=mode,读取行数=n),{})
                    self.assertEqual(v,expected)
            r = vision.read_text_lines(np.zeros((90,220,3)), 1)
            self.assertEqual((r["ocr_score"],r["line_count"]),(.96,1))

    def test_repeated_rows_retained_and_empty_read_is_failure(self):
        with patch.object(vision,"ocr_boxes",return_value=[
                ("ok",(1,3,16,9),.96),("ok",(1,14,16,9),.95)]):
            self.assertEqual(self.ctx.read_output(output(文本模式="多行文本"),{}),"ok\nok")
        with patch.object(vision,"ocr_boxes",return_value=[]):
            with self.assertRaisesRegex(ObjError,"非空文字行"):
                controls.read_once(self.ctx,output(文本模式="最后一行"),{})

    def test_single_line_input_and_dropdown_unchanged(self):
        with patch.object(vision,"read_box",return_value=dict(ok=True,value="old")) as read, \
             patch.object(vision,"ocr_boxes",side_effect=AssertionError):
            for mode in ({},{"文本模式":"单行文本"}):
                self.assertEqual(self.ctx.read_output(output(**mode),{}),"old")
            o = output(文本模式="最后一行")
            self.assertEqual(controls.read_once(self.ctx,o,{},True),"old")
            o["props"]["形式"] = "下拉框当前值"
            self.assertEqual(self.ctx.read_output(o,{}),"old")
            self.assertEqual(read.call_count,4)

    def test_preflight_and_defaults(self):
        for invalid in (0,-1,"2.5","-2","1e3","3.0","100001",True):
            o = output(文本模式="最后 N 行",读取行数=invalid)
            with self.subTest(invalid=invalid),self.assertRaisesRegex(RuntimeError,"读取行数"):
                prepare(setup_graph([],o)[0])
        with self.assertRaisesRegex(RuntimeError,"文本模式"):
            prepare(setup_graph([],output(文本模式="字符串数组"))[0])
        self.assertEqual(controls.text_settings(output(文本模式="最后 N 行"))[1],5)
        self.assertEqual(controls.text_settings(output(文本模式="最后 N 行",读取行数="100000"))[1],100000)

    def test_flow_output_is_one_text_value(self):
        o = output(文本模式="最后 N 行",读取行数="2")
        e = prepare(setup_graph([],o)[0])
        with patch.object(e.ctx,"_locate_box",side_effect=self.ctx._locate_box), \
             patch.object(vision,"ocr_boxes",return_value=self.words):
            e._run_chain("1")
        self.assertEqual(e.latch["2"],["12:01 停止\n12:02 STOP"])

    def test_auto_stability_checks_only_returned_rows(self):
        o = output(文本模式="最后一行",稳定判据="连续一致",稳定次数=2)
        o["props"].update({"采样方式":"自动","采样间隔(ms)":0})
        with patch.object(vision,"ocr_boxes",side_effect=[self.words,self.words[:2]+self.words[-1:]]):
            self.assertEqual(self.ctx.read_output(o,{}),"12:02 STOP")
