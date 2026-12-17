"""只用合成截图、临时对象与模拟键鼠和邮件。"""
from pathlib import Path
from unittest.mock import patch, Mock
from types import SimpleNamespace
import json
import sys
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from velo.errwatch import ErrWatch
from velo import diagnostics as diag, objects, vision, inputq, window, mailer, capture


def obj(key, **props):
    return dict(id=key, name=key, props=props)


class Tests(unittest.TestCase):
    def setUp(self):
        self.t=diag.Tester()
        self.img=np.random.default_rng(180).integers(0,255,(150,320,3),dtype=np.uint8)
        self.label=vision.encode_image(self.img[20:50,30:100])
        self.offset=dict(dx=100,dy=0,w=90,h=29)
        self.pg=obj("home",类型="主页",特征图=vision.encode_image(self.img),特征图_label=self.label)
        self.input=obj("input",所在页面="home",标签图=self.label,输入框位置_offset=self.offset,数据类型="数字")
        self.out=obj("output",所在页面="home",标签图=self.label,框位置_offset=self.offset,
                     读取方式="多次平均",读取次数=2,稳定判据="范围校验",下限=1,上限=5,**{"读取间隔(ms)":0})
        self.cmd=obj("cmd",所在页面="home",按钮标签图_label=self.label,点击方式="单击")
        self.notify=obj("n",收件人="t@example.invalid",邮件标题="测量",正文模板="{仪器名}")
        self.i=dict(obj("I",窗口=dict(pid=90,created=12.25)),page=[self.pg],
                    input=[self.input],output=[self.out],command=[self.cmd])
        self.cfg=dict(instruments=[self.i],settings=dict(threshold=".93",smtp_host="test"),notifies=[self.notify])
        self.w=SimpleNamespace(hwnd=10,title="I",cls="X",pid=90,process="test",minimized=False,hung=False)
        for mod,k,val in [(window,"process_windows",[self.w]),(window,"process_stamp",12.25),
                          (capture,"print_window",self.img),(window,"identity",(90,3,"X",12.25)),
                          (window.win32gui,"IsWindow",True),(window,"window_rect",(0,0,320,150)),
                          (window,"popups",[]),(window,"info",self.w),
                          (capture,"grab_window",(self.img,(0,0,320,150),True)),
                          (inputq,"click",None),(inputq,"move_away",None),(inputq,"type_text",None),
                          (inputq,"keys",None),(inputq,"sleep",None),(mailer,"send",None),(mailer,"send_async",None)]:
            p=patch.object(mod,k,return_value=val);p.start();self.addCleanup(p.stop)
        self.read=patch.object(vision,"read_box",return_value=dict(ok=True,text="002.00",value=2.,ocr_score=.999))
        self.read.start();self.addCleanup(self.read.stop)
        self.hk=Mock()

    def preview(self, kind, key=None):
        r=self.t.preview(dict(type=kind,id=key or kind,config=self.cfg))
        json.dumps(r,allow_nan=False)
        for f in (inputq.click,inputq.keys,inputq.type_text,mailer.send,mailer.send_async):
            f.assert_not_called()
        return r

    def once(self, r, value="2"):
        return self.t.once(dict(ticket=r["ticket"],value=value),self.hk)

    def test_error_template_matches_preview(self):
        window.popups.return_value=[dict(hwnd=17,title="测试")]
        for typ,field in [("报错图形","报错图形"),("❌图标","自定义图标")]:
            for cropped in (False,True):
                with self.subTest(kind=typ,cropped=cropped):
                    err=obj("error",触发类型=typ,**{field:self.pg["props"]["特征图"]})
                    if cropped:
                        err["props"][field+"_label"]=self.label
                    watch=ErrWatch(objects.Ctx(self.cfg))
                    with patch.object(watch,"_main",return_value=self.w), patch.object(
                            vision,"match_multiscale",return_value=(1.,(1,1,5,5),1.)) as match:
                        self.assertTrue(watch.check(err,self.i))
                        expected=self.img[20:50,30:100] if cropped else self.img
                        np.testing.assert_array_equal(match.call_args.args[1],expected)

    def test_threshold(self):
        for s in (0.,.7,.97):
            self.cfg["settings"]["threshold"]=str(s)
            self.assertEqual(objects.Ctx(self.cfg).threshold,s)
        with self.assertRaises(ValueError):objects.Ctx(dict(settings=dict(threshold="1.1")))

    def test_read(self):
        r=self.preview("output")
        self.assertTrue(r["ok"],r.get("error"))
        self.assertEqual(r["samples"][-1]["result"],"2")
        self.assertEqual(r["samples"][0]["text"],"002.00")
        self.assertTrue(r["crop"] and r["image"])
        self.assertEqual(len(r["samples"]),2)
        self.assertNotIn("ticket",r)

    def test_command_once(self):
        r=self.preview("command","cmd")
        self.assertTrue(r["ok"],r.get("error"))
        self.assertTrue(self.once(r)["ok"])
        self.assertFalse(self.once(r)["ok"])
        inputq.click.assert_called_once()
        self.hk.assert_called_once()

    def test_wrong_window(self):
        window.process_windows.return_value=[self.w,SimpleNamespace(hwnd=17)]
        r=self.preview("command","cmd")
        self.assertFalse(r["ok"]);self.assertNotIn("ticket",r)
        self.assertIn("多个窗口",r["error"])

    def test_identity_change(self):
        r=self.preview("command","cmd")
        window.identity.return_value=(91,4,"X",12.25)
        self.assertFalse(self.once(r)["ok"])
        inputq.click.assert_not_called()

    def test_input_relocated(self):
        r=self.preview("input")
        with patch.object(vision,"locate",return_value=dict(found=True,box_rect=(127,20,90,29))):
            self.assertFalse(self.once(r)["ok"])
        inputq.click.assert_not_called()

    def test_write_verify_failed(self):
        r=self.preview("input")
        result=self.once(r,"15")
        self.assertFalse(result["ok"])
        self.assertIn("回读",result["error"])
        self.assertFalse(self.once(r,"15")["ok"])
        inputq.type_text.assert_called_once_with(10,"15")
        inputq.click.assert_called_once()

    def test_default_hotkey(self):
        self.assertEqual(inputq.DEFAULT_HOTKEY,"Ctrl+Q")
        self.assertEqual(inputq.parse_hotkey(inputq.DEFAULT_HOTKEY),(2,ord("Q")))
        r=self.preview("command","cmd")
        self.once(r)
        self.hk.assert_called_with(inputq.DEFAULT_HOTKEY)

    def test_bad_hotkey(self):
        r=self.preview("command","cmd")
        self.hk.side_effect=ValueError("占用")
        self.assertFalse(self.once(r)["ok"])
        inputq.click.assert_not_called()
        for key in ("Alt+F25","Ctrl++Q","Ctrl+XX+Z","Ctrl+Q+W"):
            with self.assertRaises(ValueError):inputq.parse_hotkey(key)

    def test_page_labels(self):
        self.pg["props"]["特征图_extras"]=[dict(image=vision.encode_image(self.img[90:110,80:110]))]
        self.img[90:110,80:110]=0
        r=self.preview("page","home")
        self.assertEqual([d["ok"] for d in r["labels"]],[True,False])

    def test_mail(self):
        r=self.preview("notify","n")
        self.assertTrue(r["ok"],r.get("error"))
        self.assertIn("I",r["mail"]["body"])
        self.assertTrue(self.once(r)["ok"])
        self.assertFalse(self.once(r)["ok"])
        mailer.send.assert_called_once()
        self.assertEqual(mailer.send.call_args.args[3],r["mail"]["body"])

    def test_graph(self):
        self.out["props"].update(形式="谱图",采样方式="自动",排除区域=[dict(x=0,y=0,w=.5,h=1)],
                                 **{"稳定时间(秒)":.01,"采样间隔(ms)":100})
        r=self.preview("output")
        self.assertTrue(r["ok"],r.get("error"))
        self.assertEqual(r["stability"]["valid"],45*29)
        self.assertGreaterEqual(len(r["samples"]),2)

    def test_spectrum(self):
        self.out["props"].update(形式="谱图",采样方式="流程",坐标轴="手动填写范围",X最小=0,X最大=10,Y最小=0,Y最大=1)
        with patch.object(vision,"curve_points",return_value=[(130,35),(140,22),(150,33)]):
            r=self.preview("output")
        self.assertTrue(r["ok"],r.get("error"))
        self.assertEqual(r["graph"]["n"],3)
        capture.grab_window.assert_called_once()

    def test_popup_under_parent(self):
        pg=obj("modal",类型="弹窗",父页面="home")
        self.pg["props"].update(类型="分页面",父页面="modal")
        self.i["page"]=[obj("main",类型="主页"),pg,self.pg]
        pg["props"]["父页面"]="main"
        window.process_windows.return_value=[self.w,SimpleNamespace(hwnd=17)]
        window.info.side_effect=lambda h:SimpleNamespace(**{**vars(self.w),"hwnd":h})
        capture.print_window.side_effect=lambda h:self.img if h==17 else np.full_like(self.img,128)
        r=self.preview("output")
        self.assertTrue(r["ok"],r.get("error"))
        self.assertEqual(capture.grab_window.call_args.args[0],17)


if __name__=="__main__":
    unittest.main(verbosity=2)
