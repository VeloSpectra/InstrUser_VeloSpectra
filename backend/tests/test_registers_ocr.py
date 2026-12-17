"""寄存器和区域 OCR 回归。仅用临时数据库和合成图像。"""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from velo import registers as reg, engine, vision


def node(name, target=None, **data):
    edges = [{"node":str(target),"output":"input_1"}] if target else []
    return {"name":name, "data":data, "inputs":{}, "outputs":{"output_1":{"connections":edges}} if target else {}}


def setup_project():
    module = {"data":{"1":node("start",2), "2":node("end")}}
    return {"project_id":"p", "settings":{}, "instruments":[],
            "registers":[{"id":str(i), "name":"R"+str(i),
                          "props":{"数据类型":"数值","初始化方式":mode,"初始值":"0"}}
                         for i,mode in enumerate(reg.MODES)],
            "flow":{"drawflow":{"F":module,"G":copy.deepcopy(module)}}}


class Registers(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"test.sqlite"
        self.store=reg.RegisterStore(self.path)
        self.cfg=setup_project()

    def start(self, expected, flow="F"):
        self.assertEqual(list(self.store.start(self.cfg,flow).values()),expected)

    def fill(self):
        for key in range(4):
            self.store.write(str(key),7)

    def test_condition_rename_keeps_registers(self):
        m = self.cfg["flow"]["drawflow"]["F"]
        m["data"]["3"] = node("wait",mode="输出满足条件")
        m["data"]["4"] = node("monitor",trig="输出满足条件")
        self.start([0]*4)
        self.fill()
        m["data"]["3"]["data"]["mode"] = "满足条件"
        m["data"]["4"]["data"]["trig"] = "满足条件"
        self.start([0,7,7,7])

    def test_lifecycle(self):
        self.start([0]*4)
        self.fill()
        self.start([0,7,7,7])
        self.fill()
        self.store=reg.RegisterStore(self.path)
        self.start([0,0,7,7])
        self.fill()
        self.start([0,0,0,7],"G")
        self.fill()
        self.start([0,7,7,7],"F")
        ns=self.cfg["flow"]["drawflow"]["F"]["data"]
        ns["1"]["pos_x"]=80
        ns["1"]["outputs"]["output_1"]["connections"][0]["points"]=[{"pos_x":99}]
        self.start([0,7,7,7])
        ns["1"]["data"]["x"]=2
        self.start([0,0,0,7])
        self.fill()
        self.cfg["registers"][3]["props"]["备注"]="新备注"
        self.start([0,0,0,0])

    def test_fourth_independent_and_project_isolation(self):
        self.cfg["registers"][2]["props"]["初始化方式"]=reg.MODES[3]
        self.start([0]*4)
        self.fill()
        self.cfg["registers"][3]["name"]="改名"
        self.start([0,0,7,0])
        self.cfg["project_id"]="another"
        self.start([0]*4)
        self.cfg["project_id"]="p"
        self.start([0,0,7,0])

    def test_free_text_and_mails(self):
        e=engine.Engine()
        r=self.cfg["registers"][0]
        r["props"].update(数据类型="文本",初始值="00123")
        e._prepare(self.cfg,"F",None,False)
        self.assertEqual(e.regs["0"],"00123")
        e._exec("10",node("reg_set",ref="0",src="固定值",value=" 0001E3 "))
        self.assertEqual(e.regs["0"]," 0001E3 ")
        self.assertEqual(e._register_lines({}),[])
        self.assertEqual(e._register_lines({"regList":["0","0","bad"]}),["【寄存器】","  R0： 0001E3 ",""])
        self.assertEqual(len(e.snapshot()["registers"]),4)
        with self.assertRaises(engine.RunError):
            e._exec("11",node("reg_set",ref="1",src="固定值",value="XYZ"))
        self.assertEqual(e.regs["1"],0)
        self.cfg["registers"][1]["name"]=r["name"]
        with self.assertRaisesRegex(RuntimeError,"重复"):
            e.preflight(self.cfg,"F")

    def test_invalid_preflight(self):
        e=engine.Engine()
        ns=self.cfg["flow"]["drawflow"]["F"]["data"]
        ns["2"]=node("reg_set",3,ref="1",src="固定值",value="XYZ")
        ns["3"]=node("end")
        with self.assertRaisesRegex(RuntimeError,"有限数值"):
            e.preflight(self.cfg,"F")
        self.assertFalse(e.register_store.memory)

    def test_types(self):
        r={"name":"A","props":{"数据类型":"数值数组","初始值":[1,2],"尺寸模式":"固定尺寸"}}
        self.assertEqual(reg.convert(r,"[3,4]"),[3.,4.])
        with self.assertRaises(ValueError):reg.convert(r,"[3]")
        r["props"].update(数据类型="数值表格",初始值=[[1,2],[3,4]])
        self.assertEqual(reg.convert(r,"5\t6\n7\t8"),[[5,6],[7,8]])
        with self.assertRaises(ValueError):reg.convert(r,"1\t2\n3")
        r["props"].update(数据类型="布尔")
        self.assertIs(reg.convert(r,"开启"),True)
        self.assertIs(reg.convert(r,0),False)
        with self.assertRaises(ValueError):reg.convert(r,"no idea")


class OCR(unittest.TestCase):
    def setUp(self):
        self.img=np.zeros((200,500,3),np.uint8)
        self.off=dict(dx=95,dy=-4,w=90,h=32,ref=dict(W=500,H=200),
                      ocr=dict(text="Gain",area=dict(x=100,y=60,w=140,h=60),
                               anchor=dict(x=110,y=70,w=55,h=22)))

    def test_strict_region(self):
        def boxes(region,upscale):
            self.assertEqual(region.shape,(60,140,3))
            return [("Gain max",(0,0,50,20),.99),("gain",(1,1,20,12),.99),("Gain",(24,14,55,22),.99)]
        with patch.object(vision,"ocr_boxes",side_effect=boxes),patch.object(vision,"match_multiscale",side_effect=AssertionError):
            r=vision.locate(self.img,None,self.off)
            self.assertEqual(r["label_rect"],(124,74,55,22))
            self.assertEqual(r["box_rect"],(219,70,90,32))

    def test_unsafe_match(self):
        hit=("Gain",(20,14,55,22),.99)
        for matches in ([],[hit,hit],[("Gain max",hit[1],.99)],[("Gain",hit[1],.42)]):
            with patch.object(vision,"ocr_boxes",return_value=matches):
                self.assertFalse(vision.locate(self.img,None,self.off)["found"])
        with self.assertRaises(ValueError):vision.check_ocr_offset(self.off,"Other")
        self.off["dx"]=310
        with patch.object(vision,"ocr_boxes",return_value=[hit]):
            self.assertFalse(vision.locate(self.img,None,self.off)["found"])

    def test_real_move(self):
        def frame(delta):
            img=np.full_like(self.img,255)
            for x,y in ((110+delta,100),(20,170)):
                cv2.putText(img,"Gain",(x,y),cv2.FONT_HERSHEY_SIMPLEX,.85,(0,0,0),2,cv2.LINE_AA)
            return img
        (x,y,w,h),_=vision.unique_label(frame(0)[60:120,100:240],"Gain")
        self.off["ocr"]["anchor"]=dict(x=100+x,y=60+y,w=w,h=h)
        self.off.update(dx=175-x,dy=20-y)
        res=vision.locate(frame(29),None,self.off)
        self.assertTrue(res["found"],res)
        self.assertAlmostEqual(res["box_rect"][0],304,delta=3)
        self.assertAlmostEqual(res["box_rect"][1],80,delta=3)
        print("OCR moved",res["label_rect"],res["box_rect"])


if __name__=="__main__":
    unittest.main(verbosity=2)
