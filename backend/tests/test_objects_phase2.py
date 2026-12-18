"""只使用合成图像与模拟窗口，不向仪器发送命令。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock, ANY
from types import SimpleNamespace
import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from velo import objects as ob, controls as c, vision, inputq, window, capture


real_click=inputq.click


def obj(i, **props):
    return dict(id=i, name=i, props=props)


class ObjectTests(unittest.TestCase):
    def setUp(self):
        self.image = np.random.default_rng(42).integers(0, 256, (120, 160, 3), dtype=np.uint8)
        self.one, self.two = [vision.encode_image(self.image[y:y+22, 8:38]) for y in (5, 60)]
        self.root = obj("r", 类型="主页", 特征图=vision.encode_image(self.image),
                        特征图_label=self.one, 特征图_extras=[dict(image=self.two)])
        self.a = obj("a", 类型="分页面", 父页面="r", 进入命令="in1", 退出命令="out1", 特征图=self.one)
        self.b = obj("b", 类型="分页面", 父页面="a", 进入命令="in2", 退出命令="out2", 特征图=self.two)
        self.i = dict(id="inst", name="i", page=[self.root,self.a,self.b],
                      command=[obj(k, 所在页面=v, 点击方式="快捷键",快捷键="F4") for k,v in (("in1","r"),("out1","a"),("in2","a"),("out2","b"))])
        self.ctx = ob.Ctx(dict(instruments=[self.i]))
        self.ctx._windows_for = MagicMock(return_value=[3])
        self.ctx.grab = MagicMock(return_value=(self.image.copy(),(100,200)))
        self.ctx.check_target = MagicMock()
        self.o = obj("o", 所在页面="r", 标签图=self.one, 输入框位置_offset=dict(dx=32,dy=0,w=101,h=22))
        for key in ("click","keys","sleep","type_text","move_away"):
            p = patch.object(inputq,key)
            setattr(self,key,p.start())
            self.addCleanup(p.stop)

    def test_match(self):
        img = self.ctx.grab.return_value[0]
        find = lambda: self.ctx.find_page(self.root,self.i)
        self.assertEqual(find()[-1]["method"],"整页")
        img[100:] = 0
        self.assertIn("2 个", find()[-1]["method"])
        img[60:82] = 0
        self.assertIsNone(find())

    def test_whole_page_rendering_noise_without_tags(self):
        frame = self.ctx.img(self.root, "特征图").copy()
        self.root["props"].pop("特征图_label")
        self.root["props"].pop("特征图_extras")
        frame[12, 50] = 0
        frame[30:60] = np.clip(frame[30:60].astype(int)+2, 0, 255)
        self.ctx.grab.return_value = (frame, (100,200))
        self.assertTrue(self.ctx.find_page(self.root,self.i))
        self.assertEqual(self.ctx.page_status(self.root,self.i),1)
        frame[5:14,30:33] = 0
        self.assertIsNone(self.ctx.find_page(self.root,self.i))
        self.assertFalse(vision.same_page_rendering(np.zeros_like(frame),np.ones_like(frame)))

    def test_page_matching_keeps_all_tags_when_other_regions_refresh(self):
        frame = self.ctx.img(self.root, "特征图").copy()
        frame[:,80:] = 255
        self.assertTrue(self.ctx._match_page(self.root,frame))
        frame[60:82,8:38] = 0
        self.assertIsNone(self.ctx._match_page(self.root,frame))

    def test_identity(self):
        hits=[SimpleNamespace(hwnd=n,title="abc",process="dev",cls="Main") for n in (1,2)]
        rule=dict(title="abc",cls="Main",process="dev",labels=[self.one,self.two])
        bad=self.image.copy()
        bad[60:82]=0
        with patch.object(window,"list_windows",return_value=hits), patch.object(capture,"print_window",side_effect=[bad,self.image]), patch.object(capture,"grab_window",return_value=(bad,None,True)):
            self.assertEqual(window.find(rule).hwnd,2)
            self.assertIsNone(window.find(dict(rule,title="ab")))

    def test_route(self):
        path = lambda a,b:[x[2] for x in ob.route(a,b,self.i)]
        self.assertEqual(path(self.root,self.b),["in1","in2"])
        self.assertEqual(path(self.b,self.root),["out2","out1"])
        self.b["props"]["允许自动进入"]="否"
        self.assertRaises(ob.ObjError,path,self.root,self.b)
        self.assertEqual(path(self.a,self.b),["in2"])
        self.a["props"]["允许自动进入"]="否"
        self.assertEqual(path(self.b,self.a),["out2"])
        self.a["props"]["父页面"]="b"
        self.assertRaises(ob.ObjError,path,self.b,self.root)

    def test_path_preflight(self):
        self.ctx.click_command=MagicMock()
        self.b["props"]["进入命令"]="notset"
        self.assertRaises(ob.ObjError,self.ctx.goto_page,self.b,self.i)
        self.ctx.click_command.assert_not_called()

    def test_nav_integration(self):
        self.ctx._wait_page=MagicMock()
        self.ctx.click_command=MagicMock()
        self.ctx.goto_page(self.b,self.i)
        self.assertEqual([call.args[0]["id"] for call in self.ctx.click_command.call_args_list],["in1","in2"])
        self.ctx._wait_page.side_effect=ob.ObjError("timeout")
        self.ctx.click_command.reset_mock()
        self.assertRaises(ob.ObjError,self.ctx.goto_page,self.b,self.i)
        self.ctx.click_command.assert_called_once()

    def test_radio(self):
        crop=self.image[5:27,40:141]
        self.o["props"].update(数据类型="单选",选项="A\nB",选中标记图=vision.encode_image(crop[2:20,5:18]),回读校验="否")
        self.ctx.write_input(self.o,self.i,"A")
        self.click.assert_not_called()
        self.ctx.write_input(self.o,self.i,"B")
        self.click.assert_called_once_with(3,215,216)

    def menu_setup(self):
        self.o["props"].update(数据类型="下拉",选项="10\n100",
                               展开列表范围=dict(dx=0,dy=25,w=101,h=50,refW=101,refH=22,separate=False))
        after=self.image.copy()
        after[30:80,40:141]=0
        after[2:20,5:35]=255  # 范围外还存在其他动态内容
        return after

    def test_menu_coverage_at_threshold(self):
        area = (-100, -80, 100, 50)
        box = (-85, -30, 75, 20)
        def stamp(rect):
            return inputq.MenuStamp((21,1,"Custom",1.2),rect,4)
        candidate = stamp((-50,-95,150,90))
        below = stamp((-49,-95,150,90))
        self.assertEqual(inputq.menu_overlap(area,candidate.rect), ((-50,-80,50,50),0.50))
        self.assertEqual(inputq.menu_overlap(area,below.rect)[1],0.49)
        self.assertEqual(inputq.menu_overlap(area,(-120,-100,160,200))[1],1)
        self.assertEqual(inputq.menu_overlap(area,(-200,-80,100,50))[1],0)
        self.assertEqual(inputq.menu_candidates({}, {7:candidate,8:below},box,area=area), {7:candidate})

    def test_menu_overlap_is_two_dimensional(self):
        area = (100,120,100,100)
        # 宽高各覆盖 70%，实际覆盖面积只有 49%。
        self.assertEqual(inputq.menu_overlap(area,(130,150,150,90))[1],0.49)
        self.assertEqual(inputq.menu_candidates({}, {7:inputq.MenuStamp((21,1,"Menu",1.2),
                         (130,150,150,90),4)},(125,100,60,20),area=area), {})

    def test_reused_menu_geometry(self):
        box, area = (100,100,60,20), (100,120,100,50)
        stamp = inputq.MenuStamp((21,1,"Reused",1.2),area,4)
        for rect in ((100,120,20,10),(500,220,100,50)):
            old = stamp._replace(rect=rect)
            self.assertEqual(inputq.menu_candidates({7:old},{7:stamp},box,area=area), {7:stamp})
        self.assertFalse(inputq.menu_candidates({7:stamp},{7:stamp},box,area=area))
        self.assertFalse(inputq.menu_candidates({}, {7:stamp}, (600,600,60,20),area=area))

    def test_menu_follows_logged_vertical_shift(self):
        # 1.2.10 实测。选中最后一项后菜单上移 46 px，固定标定范围只剩 30.30%。
        box, pos = (1325,264,31,18), (1370,273)
        area = (1303,254,120,66)
        rule = dict(dx=-22,dy=-10,w=120,h=66,refW=31,refH=18,separate=True,menuX=0,menuY=1)
        self.o["props"]["展开列表范围"] = rule.copy()
        self.assertAlmostEqual(inputq.menu_overlap(area,(1303,207,120,67))[1],20/66)
        for top in (253,230,207,253):
            with self.subTest(top=top):
                self.click.reset_mock()
                rect=(1303,top,120,67)
                stamp=inputq.MenuStamp((21,1,"Menu",1.2),rect,4)
                image=self.image[:67,:120]
                with patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp},{7:stamp}]), \
                     patch.object(inputq,"popup_stamp",return_value=stamp), \
                     patch.object(capture,"grab_window",return_value=(image,rect,False)), \
                     patch.object(vision,"ocr_boxes",return_value=[("123",(23,5,20,12),.99)]) as ocr:
                    c.dropdown(self.ctx,self.o,self.i,3,pos,"123",box)
                    np.testing.assert_array_equal(ocr.call_args.args[0],image[1:67,:120])
                    self.click.assert_called_with(3,1336,top+12,menu=7,stamp=stamp,before_commit=ANY)
                    self.assertEqual(self.click.call_count,2)
                    self.assertEqual(self.o["props"]["展开列表范围"],rule)

    def test_menu_follows_full_list_legacy_page(self):
        region=c.menu_region({},(1303,254,120,66),(1325,264,31,18),(1370,273),(1303,207,120,67))
        self.assertEqual(inputq.menu_overlap(region,(1303,207,120,67))[1],1.0)
        self.assertEqual(region[2:],(120,66))

    def test_menu_changes_side_and_scale(self):
        rule=dict(dx=0,dy=20,refW=40,refH=20,separate=True,menuX=4,menuY=2,
                  w=100,h=60,menuW=120,menuH=68)
        box=(-420,102,80,40)
        area=c.menu_bounds({"props":{"展开列表范围":rule}},box)
        # 200% 缩放，控件位于负坐标显示器，菜单改到另一侧并向上展开。
        rect=(-580,-34,240,136)
        self.assertEqual(inputq.menu_overlap(area,rect)[1],0.0)
        self.assertEqual(c.menu_region(rule,area,box,(-341,122),rect),(-572,-30,200,120))
        self.assertIsNone(c.menu_region(rule,area,box,(-341,122),(-580,-34,900,500)))
        self.assertEqual(c.menu_region(rule,area,box,(-341,122),(-580,450,240,136)),area)

    def test_menu_oversized_search_area_reports_recalibration(self):
        self.o["props"]["展开列表范围"]=dict(dx=-26,dy=-67,w=125,h=156,refW=31,refH=18)
        stamp=inputq.MenuStamp((21,1,"Menu",1.2),(1287,224,120,67),4)
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp}]),patch.object(vision,"ocr_boxes") as ocr:
            self.assertRaisesRegex(ob.ObjError,"延时截取",c.dropdown,self.ctx,self.o,self.i,3,
                                   (1354,244),"123",(1309,235,31,18))
            self.click.assert_called_once()
            ocr.assert_not_called()

    def test_menu_reject_movement_during_ocr(self):
        self.o["props"]["展开列表范围"]=dict(dx=-22,dy=-10,w=120,h=66,refW=31,refH=18,
                                          separate=True,menuX=0,menuY=1,menuW=120,menuH=67)
        first=inputq.MenuStamp((21,1,"Menu",1.2),(1303,207,120,67),4)
        moved=first._replace(rect=(1303,253,120,67))
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:first},{7:moved}]), \
             patch.object(inputq,"popup_stamp",return_value=first), \
             patch.object(capture,"grab_window",return_value=(self.image[:67,:120],first.rect,False)), \
             patch.object(vision,"ocr_boxes",return_value=[("123",(23,5,20,12),.99)]):
            self.assertRaisesRegex(ob.ObjError,"位置发生变化",c.dropdown,self.ctx,self.o,self.i,3,
                                   (1370,273),"123",(1325,264,31,18))
            self.click.assert_called_once()

    def test_menu_search_only_in_intersection(self):
        self.menu_setup()
        self.o["props"]["展开列表范围"].update(separate=True,w=100,menuX=0,menuY=0)
        # 范围 (140,230,100,50)，菜单从 x=190 开始，恰好一半在范围内。
        rect = (190,220,120,75)
        stamp = inputq.MenuStamp((21,1,"Borderless",1.2),rect,4)
        screen = self.image[:75,:120]
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp},{7:stamp}]), \
             patch.object(inputq,"popup_stamp",return_value=stamp), \
             patch.object(capture,"grab_window",return_value=(screen,rect,False)), \
             patch.object(vision,"ocr_boxes",return_value=[("10",(1,2,20,10),.95)]) as ocr:
            c.dropdown(self.ctx,self.o,self.i,3,(190,216),"10",(140,205,101,22))
            np.testing.assert_array_equal(ocr.call_args.args[0],screen[10:60,:50])
            self.click.assert_called_with(3,201,237,menu=7,stamp=stamp,before_commit=ANY)
            self.assertEqual(self.click.call_count,2)

    def test_menu_reject_insufficient_or_ambiguous(self):
        self.menu_setup()
        self.o["props"]["展开列表范围"].update(separate=True,w=100,menuX=0,menuY=0)
        valid = inputq.MenuStamp((21,1,"Menu",1.2),(140,230,100,50),4)
        partial = valid._replace(rect=(191,230,100,50))
        for windows,msg in [({7:partial},"50%"),({7:valid,8:valid},"多个窗口")]:
            self.click.reset_mock()
            with patch.object(inputq,"visible_menus",side_effect=[{},windows]), \
                 patch.object(vision,"ocr_boxes") as ocr:
                self.assertRaisesRegex(ob.ObjError,msg,c.dropdown,self.ctx,self.o,self.i,3,
                                       (190,216),"10",(140,205,101,22))
                self.click.assert_called_once()
                ocr.assert_not_called()

    def test_menu_partial_window_not_inline(self):
        self.menu_setup()
        partial = inputq.MenuStamp((21,1,"Menu",1.2),(140,230,49,50),4)
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:partial}]), patch.object(capture,"grab_window") as grab:
            self.assertRaisesRegex(ob.ObjError,"不足 50%",c.dropdown,self.ctx,self.o,self.i,3,
                                   (190,216),"10",(140,205,101,22))
            grab.assert_not_called()
            self.click.assert_called_once()

    def test_menu_reject_late_ambiguity(self):
        self.menu_setup()
        rect=(140,230,101,50)
        stamp=inputq.MenuStamp((21,1,"Menu",1.2),rect,4)
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp},{7:stamp,8:stamp}]), \
             patch.object(inputq,"popup_stamp",return_value=stamp), \
             patch.object(capture,"grab_window",return_value=(self.image[:50,:101],rect,True)), \
             patch.object(vision,"ocr_boxes",return_value=[("10",(1,2,20,10),.95)]):
            self.assertRaisesRegex(ob.ObjError,"多个窗口",c.dropdown,self.ctx,self.o,self.i,3,
                                   (190,216),"10",(140,205,101,22))
            self.click.assert_called_once()

    def test_menu_missing_area_does_not_open(self):
        self.assertRaisesRegex(ob.ObjError,"框选",c.dropdown,self.ctx,self.o,self.i,3,
                               (190,216),"10",(140,205,101,22))
        self.click.assert_not_called()

    @staticmethod
    def inline_sample(selected=0):
        sample = np.full((66,120,3), 246, np.uint8)
        for row, text in enumerate(("123", "136", "266")):
            if row == selected:
                sample[row*22:(row+1)*22,:] = (179,92,29)
            color = (255,)*3 if row == selected else (30,)*3
            cv2.putText(sample,text,(9,row*22+16),cv2.FONT_HERSHEY_SIMPLEX,.5,color,1,cv2.LINE_AA)
        return sample

    def inline_setup(self):
        self.o["props"].update(列表预览图=vision.encode_image(self.inline_sample()),
            展开列表范围=dict(dx=-22,dy=22,w=120,h=66,refW=31,refH=18,separate=False))
        self.origin=(-480,200)
        self.screen_box=(-300,320,31,18)
        self.trigger=(-255,329)
        self.blank=np.full((280,520,3),236,np.uint8)
        self.ctx.grab.return_value=(self.blank,self.origin)

    def inline_choose(self, screen, *, latest=None):
        bounds=(*self.origin,520,280)
        frames=[(screen,bounds,True),(screen if latest is None else latest,bounds,True),
                (self.blank,bounds,True)]
        with patch.object(inputq,"visible_menus",return_value={}), \
             patch.object(capture,"grab_window",side_effect=frames):
            c.dropdown(self.ctx,self.o,self.i,3,self.trigger,"136",self.screen_box)

    def test_inline_follows_offset_highlight_and_static_copy(self):
        self.inline_setup()
        self.ctx.trace = MagicMock()
        for x,y in ((158,142),(158,54),(158,96),(90,54),(211,142)):
            with self.subTest(position=(x,y)):
                self.click.reset_mock()
                self.blank[:]=236
                if y < 100:
                    self.blank[142:208,158:278]=self.inline_sample()  # 原位置已有相同图案
                current=self.blank.copy()
                sample=self.inline_sample(2)
                current[y:y+66,x:x+120]=sample
                current[34:48,190:225]=6  # 同时刷新的读数
                current[142:208,396:516]=self.inline_sample()  # 远处的相同列表
                with patch.object(vision,"ocr_boxes",return_value=[("136",(9,25,30,14),.99)]) as ocr:
                    self.inline_choose(current)
                    ocr.assert_called_once()
                    np.testing.assert_array_equal(ocr.call_args.args[0],sample)
                self.assertEqual(self.click.call_count,2)
                self.click.assert_called_with(3,x-480+24,y+200+32,menu=None,stamp=None,before_commit=ANY)
                self.ctx.trace.row.assert_any_call("列表位移",f"X {x-158:+d} px，Y {y-142:+d} px")
        self.assertEqual(self.o["props"]["展开列表范围"]["dy"],22)

    def test_inline_image_option(self):
        self.inline_setup()
        sample=self.inline_sample(2)
        current=self.blank.copy()
        current[54:120,158:278]=sample
        self.o["props"]["选项图_136_label"]=vision.encode_image(sample[23:43,6:44])
        with patch.object(vision,"ocr_boxes") as ocr:
            self.inline_choose(current)
            ocr.assert_not_called()
        self.click.assert_called_with(3,-297,287,menu=None,stamp=None,before_commit=ANY)

    def test_inline_reject_two_new_lists(self):
        self.inline_setup()
        current=self.blank.copy()
        current[54:120,158:278]=self.inline_sample(1)
        current[142:208,158:278]=self.inline_sample(2)
        with patch.object(vision,"ocr_boxes") as ocr:
            self.assertRaisesRegex(ob.ObjError,"多个新列表",self.inline_choose,current)
            ocr.assert_not_called()
        self.click.assert_called_once()

    def test_inline_reject_static_or_unrelated_change(self):
        self.inline_setup()
        self.blank[142:208,158:278]=self.inline_sample()
        current=self.blank.copy()
        current[142:208,158:278]=self.inline_sample(2)  # 已存在的列表仅高亮行改变
        current[30:40,165:200]=0
        current[142:208,396:516]=self.inline_sample()
        with patch.object(vision,"ocr_boxes") as ocr:
            self.assertRaisesRegex(ob.ObjError,"未找到",self.inline_choose,current)
            ocr.assert_not_called()
        self.click.assert_called_once()

    def test_dropdown_another_row_updates_and_target_is_reconfirmed(self):
        self.inline_setup()
        current=self.blank.copy()
        current[54:120,158:278]=self.inline_sample()
        latest=current.copy()
        latest[100:116,165:250]=25
        with patch.object(vision,"ocr_boxes",return_value=[("136",(9,25,30,14),.99)]) as ocr:
            self.inline_choose(current,latest=latest)
        self.assertEqual(ocr.call_count,2)
        self.assertEqual(self.click.call_count,2)

    def test_dropdown_another_row_becomes_duplicate(self):
        self.inline_setup()
        current=self.blank.copy()
        current[54:120,158:278]=self.inline_sample()
        latest=current.copy()
        latest[98:120,158:278]=latest[76:98,158:278]
        hit=("136",(9,25,30,14),.99)
        with patch.object(vision,"ocr_boxes",side_effect=[[hit],[hit,("136",(9,47,30,14),.99)]]):
            self.assertRaisesRegex(ob.ObjError,"内容发生变化",self.inline_choose,current,latest=latest)
        self.click.assert_called_once()

    def test_inline_motion_during_recognition(self):
        self.inline_setup()
        current=self.blank.copy()
        current[54:120,158:278]=self.inline_sample()
        latest=self.blank.copy()
        latest[142:208,158:278]=self.inline_sample()
        with patch.object(vision,"ocr_boxes",return_value=[("136",(9,25,30,14),.99)]):
            self.assertRaisesRegex(ob.ObjError,"内容发生变化",self.inline_choose,current,latest=latest)
        self.click.assert_called_once()

    def test_inline_dpi_and_clipped_search_at_edge(self):
        self.inline_setup()
        current=self.blank.copy()
        current[0:99,0:180]=cv2.resize(self.inline_sample(2),(180,99))
        rect,score=vision.locate_inline_menu(self.blank,current,self.inline_sample(),(20,99,46,27),
                                             (71,113),(180,99))
        self.assertEqual(rect,(0,0,180,99))
        self.assertGreater(score,.8)

    def test_inline_no_guess_on_featureless_image(self):
        self.inline_setup()
        current=self.blank.copy()
        current[54:120,158:278]=self.inline_sample()
        self.o["props"]["列表预览图"]=vision.encode_image(np.zeros((66,120,3),np.uint8))
        self.assertRaisesRegex(ob.ObjError,"缺少可识别特征",self.inline_choose,current)
        self.click.assert_called_once()

    def test_inline_not_used_to_bypass_window_validation(self):
        self.inline_setup()
        self.o["props"]["展开列表范围"]["separate"]=True
        current=self.blank.copy()
        current[54:120,158:278]=self.inline_sample()
        with patch.object(vision,"locate_inline_menu") as locate:
            self.assertRaisesRegex(ob.ObjError,"独立列表窗口",self.inline_choose,current)
            locate.assert_not_called()
        self.click.assert_called_once()

    def test_inline_dropdown_interrupt_before_ocr(self):
        self.inline_setup()
        current=self.blank.copy()
        current[142:208,158:278]=self.inline_sample()
        events=[]
        self.ctx.menu_pending=lambda:True
        self.ctx.menu_dispatch=lambda:events.append("monitor")
        self.keys.side_effect=lambda *a:events.append("escape")
        with patch.object(window,"window_rect",return_value=(*self.origin,520,280)),              patch.object(inputq.win32gui,"GetForegroundWindow",return_value=3),              patch.object(capture,"grab_region",side_effect=[self.inline_sample(),self.blank[142:208,158:278],self.blank[142:208,158:278]]),              patch.object(vision,"ocr_boxes") as ocr,self.assertRaises(ob.RefreshInput):
            self.inline_choose(current)
        self.assertEqual(events,["escape","monitor"])
        self.assertFalse(self.ctx.menu_state.overlays)
        self.assertFalse(self.ctx.menu_state.blocked)
        self.click.assert_called_once()
        ocr.assert_not_called()

    def test_popup_dropdown_guard_and_failed_dismiss(self):
        self.menu_setup()
        self.o["props"]["展开列表范围"]["separate"]=True
        stamp=inputq.MenuStamp((21,1,"Popup",1.2),(140,230,101,50),3)
        image=self.image[:50,:101]
        self.o["props"]["列表预览图"]=vision.encode_image(image)
        reader=self.ctx.monitor_copy()
        def handler():
            with self.assertRaisesRegex(ob.ObjError,"禁止键鼠"):
                self.ctx.write_input(self.o,self.i,"10")
            self.assertTrue(reader._is_panel(7))
        self.ctx.menu_dispatch=MagicMock(side_effect=handler)
        self.ctx.menu_pending=lambda:True
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp}]),patch.object(inputq,"popup_stamp",return_value=stamp),              patch.object(window,"window_rect",return_value=(100,200,160,120)),patch.object(inputq.win32gui,"GetForegroundWindow",return_value=99),              patch.object(capture,"grab_window",return_value=(image,stamp.rect,False)),self.assertRaisesRegex(ob.ObjError,"禁止重复"):
            c.dropdown(self.ctx,self.o,self.i,3,(190,216),"10",(140,205,101,22))
        self.keys.assert_not_called()
        self.click.assert_called_once()
        self.ctx.menu_dispatch.assert_called_once()

    def test_dropdown_pending_at_commit_does_not_send_selection(self):
        self.inline_setup()
        current=self.blank.copy()
        current[142:208,158:278]=self.inline_sample()
        events=[]
        def click(h,x,y,**kw):
            if "before_commit" in kw:
                events.append("moved")
                kw["before_commit"]()
                events.append("selected")
            else:
                events.append("open")
        self.click.side_effect=click
        self.keys.side_effect=lambda *a:events.append("esc")
        self.ctx.menu_pending=lambda:events[-1:]==["moved"]
        self.ctx.menu_dispatch=lambda:events.append("interrupt")
        with patch.object(window,"window_rect",return_value=(*self.origin,520,280)),              patch.object(inputq.win32gui,"GetForegroundWindow",return_value=3),              patch.object(capture,"grab_region",side_effect=[self.inline_sample(),self.blank[142:208,158:278],self.blank[142:208,158:278]]),              patch.object(vision,"ocr_boxes",return_value=[("136",(9,25,30,14),.99)]),self.assertRaises(ob.RefreshInput):
            self.inline_choose(current)
        self.assertEqual(events,["open","moved","esc","interrupt"])

    def test_menu_transition_during_ocr_and_cached_graph(self):
        from velo.menus import Overlay
        reader = self.ctx.monitor_copy()
        self.o["props"]["框位置_offset"] = dict(dx=32, dy=0, w=101, h=22)
        state = self.ctx.menu_state
        def transition(handle):
            state.set_overlay(handle, Overlay(self.image, (), True))
            state.set_overlay(handle, None)

        def read(*args):
            transition(3)
            return {"ok":True, "value":123}
        with patch.object(vision,"read_box",read), self.assertRaises(ob.MenuOccluded):
            c.read_once(reader, self.o, self.i)
        with patch.object(vision,"read_box",return_value={"ok":True,"value":12}):
            self.assertEqual(c.read_once(reader, self.o, self.i),12)

        cache = {}
        def grab(h):
            transition(h)
            return self.image, (100,200)
        with patch.object(window,"window_rect",return_value=(100,200,160,120)):
            reader.graph_frame(self.o,self.i,cache)
            with patch.object(reader,"grab",grab), self.assertRaises(ob.MenuOccluded):
                reader.graph_frame(self.o,self.i,cache)
            # 另一窗口切换不得使当前窗口的读数失效。
            with patch.object(reader,"grab",lambda h:grab(4)):
                reader.graph_frame(self.o,self.i,cache)

    def test_dropdown_ocr(self):
        after=self.menu_setup()
        def ocr(image, scale):
            np.testing.assert_array_equal(image,after[30:80,40:141])
            return [("10",(1,2,20,10),.95),("100",(1,20,20,10),.95)]
        with patch.object(inputq,"visible_menus",return_value={}),patch.object(vision,"ocr_boxes",side_effect=ocr), \
             patch.object(capture,"grab_window",side_effect=[
                 (img,(100,200,160,120),True) for img in (after,after,self.image)]):
            c.dropdown(self.ctx,self.o,self.i,3,(190,216),"10",(140,205,101,22))
        self.assertEqual(self.click.call_count,2)
        self.click.assert_called_with(3,151,237,menu=None,stamp=None,before_commit=ANY)
        self.assertEqual(c.menu_bounds(self.o,(12,9,202,44)),(12,59,202,100))

    def test_popup_menu(self):
        self.menu_setup()
        self.o["props"]["展开列表范围"]["separate"]=True
        stamp = inputq.MenuStamp((21,1,"Popup",1.2),(130,230,111,90),3)
        with patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp},{7:stamp}]),patch.object(inputq,"popup_stamp",return_value=stamp), \
             patch.object(window,"window_rect",return_value=(130,230,111,90)), \
             patch.object(capture,"grab_window",return_value=(self.image[:90,:111],(130,230,111,90),False)) as grab, \
             patch.object(vision,"ocr_boxes",return_value=[("10",(0,0,20,10),.99)]) as ocr:
            c.dropdown(self.ctx,self.o,self.i,3,(190,216),"10",(140,205,101,22))
            np.testing.assert_array_equal(ocr.call_args.args[0],self.image[:50,10:111])
            self.click.assert_called_with(3,150,235,menu=7,stamp=stamp,before_commit=ANY)
            grab.assert_called_with(7,activate=False)

    def simulate_detached(self, *, other_pid=False, owner=0, existing=False,
                          moved=False, covered=False, separate=False, caption=False,
                          labview=False, late=False, different_owner=False, owner_changed=False):
        """用报告中的屏幕坐标跑完整的打开、识别和点击校验，不向系统注入事件。"""
        after = self.menu_setup()
        # 1.2.9 实测的 LVMenuWnd 由另一窗口持有，选项在展开按钮的左上方。
        org = (1285, 228) if labview else (1286, 249)
        bounds = (*org, 160, 120)
        box = (1325, 266, 31, 18) if labview else (1326, 254, 101, 22)
        menu = (org[0]+38, org[1]+28, 106, 62)
        if labview:
            self.o["props"]["展开列表范围"].update(dy=-8,refW=31,refH=18)
        main_class = "LVDChild" if labview else "TestPanel"
        popup_class = "LVMenuWnd" if labview else "TestCustomPopup"
        value = "123" if labview else "10"
        self.ctx.grab.return_value = (self.image.copy(), org)
        self.sent, self.cursor = [], []
        if separate:
            self.o["props"]["展开列表范围"].update(separate=True, menuX=2, menuY=2)
        gui, api = inputq.win32gui, inputq.win32api
        con = inputq.win32con

        def stub(module, name, **kw):
            patcher = patch.object(module, name, **kw)
            self.addCleanup(patcher.stop)
            return patcher.start()

        def enum(callback, arg):
            callback(3, arg)
            if existing or (self.sent and not late):
                callback(7, arg)

        def hit(point):
            if point == (1370, 275):
                return 3
            self.assertEqual(point, (1336, 265) if labview else (1337, 286))
            return 9 if covered and len(self.cursor) == 2 else 71

        def grab(target, activate):
            self.assertFalse(activate)
            if target == 7:
                return after[28:90, 38:144], menu, False
            return after, bounds, True

        stub(gui, "EnumWindows", side_effect=enum)
        stub(gui, "GetAncestor", side_effect=lambda h, _: 7 if h == 71 else h)
        stub(gui, "IsWindow", return_value=True)
        stub(gui, "IsWindowVisible", side_effect=lambda h: h != 8 and not (h == 7 and len(self.sent) == 2))
        def current_owner(h, _):
            if h != 7:
                return 0
            return 5 if owner_changed and len(self.cursor) == 2 else owner

        stub(gui, "GetWindow", side_effect=current_owner)
        stub(gui, "GetWindowLong", return_value=(0x96000000 if labview else con.WS_POPUP) | (con.WS_CAPTION if caption else 0))
        stub(gui, "GetClassName", side_effect=lambda h: popup_class if h == 7 else main_class)
        stub(gui, "GetForegroundWindow", return_value=3)
        stub(gui, "WindowFromPoint", side_effect=hit)
        stub(window, "_cloaked", return_value=False)
        stub(window, "identity", return_value=(21, 1, popup_class, 1.2))
        stub(window, "window_rect", side_effect=lambda h: (1350,277,106,62) if moved and len(self.cursor)==2 else menu)
        stub(inputq, "_pid", side_effect=lambda h: 31 if h == 9 or other_pid and h in (7,71)
             or different_owner and h == owner else 21)
        stub(api, "SetCursorPos", side_effect=self.cursor.append)
        stub(api, "GetCursorPos", side_effect=lambda: self.cursor[-1])
        stub(inputq, "_send", side_effect=lambda *args: self.sent.append(self.cursor[-1]))
        stub(inputq.time, "sleep")
        stub(capture, "grab_window", side_effect=grab)
        stub(vision, "ocr_boxes", return_value=[(value, (1, 2, 20, 10), .95)])
        with patch.object(inputq, "click", real_click):
            c.dropdown(self.ctx, self.o, self.i, 3, (1370,275), value, box)

    def test_labview_shared_menu_owner(self):
        self.simulate_detached(labview=True, owner=4)
        self.assertEqual(self.sent, [(1370,275), (1336,265)])

    def test_labview_late_menu_at_option(self):
        self.simulate_detached(labview=True, owner=4, late=True)
        self.assertEqual(self.sent, [(1370,275), (1336,265)])

    def test_labview_separate_calibration(self):
        self.simulate_detached(labview=True, owner=4, separate=True)
        self.assertEqual(self.sent, [(1370,275), (1336,265)])

    def test_labview_menu_other_process(self):
        self.assertRaises(inputq.InputError, self.simulate_detached, labview=True, owner=4, other_pid=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_labview_menu_wrong_owner_process(self):
        self.assertRaisesRegex(inputq.InputError, "未确认", self.simulate_detached, labview=True, owner=4, different_owner=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_labview_menu_preexisting(self):
        self.assertRaises(inputq.InputError, self.simulate_detached, labview=True, owner=4, existing=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_labview_menu_owner_changed(self):
        self.assertRaisesRegex(inputq.InputError, "目标发生变化", self.simulate_detached,
                               labview=True, owner=4, owner_changed=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_labview_menu_blocked_after_hover(self):
        self.assertRaises(inputq.InputError, self.simulate_detached, labview=True, owner=4, covered=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_custom_menu_old_calibration(self):
        self.simulate_detached()
        self.assertEqual(self.sent, [(1370,275), (1337,286)])

    def test_custom_menu_hidden_owner_new_calibration(self):
        self.simulate_detached(owner=8, separate=True)
        self.assertEqual(self.sent, [(1370,275), (1337,286)])

    def test_custom_menu_reject_other_process(self):
        self.assertRaisesRegex(inputq.InputError, "其它程序", self.simulate_detached, other_pid=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_custom_menu_reject_existing_window(self):
        self.assertRaisesRegex(inputq.InputError, "未确认", self.simulate_detached, existing=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_custom_menu_shared_owner(self):
        self.simulate_detached(owner=4)
        self.assertEqual(self.sent, [(1370,275), (1337,286)])

    def test_custom_menu_late_shared_owner(self):
        self.simulate_detached(owner=4, late=True)
        self.assertEqual(self.sent, [(1370,275), (1337,286)])

    def test_custom_menu_reject_other_panel(self):
        self.assertRaisesRegex(inputq.InputError, "未确认", self.simulate_detached, owner=4, caption=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_custom_menu_reject_captioned_window(self):
        self.assertRaisesRegex(inputq.InputError, "未确认", self.simulate_detached, caption=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_custom_menu_recheck_after_mouse_move(self):
        self.assertRaisesRegex(inputq.InputError, "目标发生变化", self.simulate_detached, moved=True)
        self.assertEqual(self.sent, [(1370,275)])

    def test_custom_menu_reject_covered_point(self):
        # 点击点被遮挡不是鼠标被移开，不原地重试。全程只发出展开的那一下。
        with patch.object(inputq, "wait_quiet") as quiet:
            self.assertRaisesRegex(inputq.InputError, "目标发生变化", self.simulate_detached, covered=True)
        quiet.assert_not_called()
        self.assertEqual(self.sent, [(1370,275)])

    def test_dropdown_no_fallback(self):
        after=self.menu_setup()
        for items in ([],[("100",(1,2,20,10),.95)],[("10",(1,2,20,10),.95)]*2):
            self.click.reset_mock()
            with patch.object(inputq,"visible_menus",return_value={}),patch.object(vision,"ocr_boxes",return_value=items) as ocr, \
                 patch.object(capture,"grab_window",return_value=(after,(100,200,160,120),True)):
                self.assertRaises(ob.ObjError,c.dropdown,self.ctx,self.o,self.i,3,(190,216),"10",(140,205,101,22))
                self.click.assert_called_once()
                ocr.assert_called_once()
        self.assertRaises(ob.ObjError,c.restrict_menu,after,(100,200),(80,190,100,60))

    def test_dropdown_disappears(self):
        after=self.menu_setup()
        bounds=(100,200,160,120)
        with patch.object(inputq,"visible_menus",return_value={}), \
             patch.object(vision,"ocr_boxes",return_value=[("10",(1,2,20,10),.95)]), \
             patch.object(capture,"grab_window",side_effect=[(after,bounds,True),(self.image,bounds,True)]):
            self.assertRaisesRegex(ob.ObjError,"内容发生变化",c.dropdown,self.ctx,self.o,self.i,3,(190,216),"10",(140,205,101,22))
        self.click.assert_called_once()

    def test_menu_template(self):
        tpl=self.image[20:40,40:80]
        menu=self.image.copy()
        menu[75:95,40:80]=tpl
        self.assertRaises(ob.ObjError,c.option_rects,menu,tpl,"10",.8)
        roi,_=c.restrict_menu(menu,(200,300),(210,310,120,50))
        self.assertEqual(c.option_rects(roi,tpl,"10",.8),[(30,10,40,20)])

    def test_dropdown_trigger(self):
        self.menu_setup()
        self.o["props"].update(回读校验="否",输入框位置_rects=dict(
            box=dict(x=40,y=5,w=101,h=22),trigger=dict(x=143,y=8,w=10,h=10)))
        with patch.object(c,"dropdown") as select:
            self.ctx.write_input(self.o,self.i,"10")
            self.assertEqual(select.call_args.args[4],(248,213))
            self.assertEqual(select.call_args.args[6],(140,205,101,22))

    def test_dropdown_use_box_center(self):
        self.menu_setup()
        box = dict(x=40, y=5, w=103, h=23)
        rects = dict(box=box)
        self.o["props"]["输入框位置_offset"].update(w=103, h=23)
        self.o["props"].update(回读校验="否", 输入框位置_rects=rects)
        with patch.object(c, "dropdown") as select:
            self.ctx.write_input(self.o, self.i, "10")
            original = select.call_args.args[4]
            rects["trigger"] = box.copy()
            self.ctx.write_input(self.o, self.i, "10")
            self.assertEqual(select.call_args.args[4], original)
            self.assertEqual(original, (191, 216))

    def test_delayed_snapshot(self):
        # 主窗口位于负坐标显示器，独立列表越过窗口下边缘。
        frames=[(self.image,(-400,200,160,120),True),(self.image,(-360,230,160,120),False)]
        stamp = inputq.MenuStamp((21,1,"Popup",1.2),frames[1][1],3)
        with patch.object(window,"identity",return_value=(1,2,3)),patch.object(window,"window_rect",return_value=frames[0][1]), \
             patch.object(window.win32gui,"GetForegroundWindow",return_value=3),patch.object(window.win32gui,"IsWindow",return_value=True), \
             patch.object(inputq,"popup_stamp",return_value=stamp),patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp}]), \
             patch.object(capture,"grab_window",side_effect=frames) as grab,patch("time.sleep") as sleep:
            img,rect,menu_hwnd,anchor=capture.delayed_menu(3,5,lambda:False,self.one,self.o["props"]["输入框位置_offset"])
            self.assertEqual(menu_hwnd,7)
            self.assertEqual(anchor,[0,-25,101,22])
            self.assertEqual(grab.call_args_list[-1].kwargs,{"activate":False})
            sleep.assert_called_once_with(5)
            self.click.assert_not_called()

    def test_delayed_custom_menu(self):
        frames = [(self.image, (1286,249,160,120), True), (self.image, (1324,277,160,120), True)]
        stamp = inputq.MenuStamp((21,1,"TestCustomPopup",1.2),frames[1][1],0)
        with patch.object(window,"identity",return_value=(21,1,"VI",1.2)), \
                patch.object(window,"window_rect",return_value=frames[0][1]), \
                patch.object(window.win32gui,"GetForegroundWindow",return_value=7), \
                patch.object(window.win32gui,"IsWindow",return_value=True), \
                patch.object(inputq,"visible_menus",side_effect=[{},{7:stamp}]), \
                patch.object(inputq,"popup_stamp",return_value=stamp), \
                patch.object(capture,"grab_window",side_effect=frames) as grab, patch("time.sleep"):
            _, rect, menu, anchor = capture.delayed_menu(3,5,lambda:False,self.one,self.o["props"]["输入框位置_offset"])
            self.assertEqual((rect,menu,anchor),(frames[1][1],7,[2,-23,101,22]))
            grab.assert_called_with(7,activate=False)
            self.click.assert_not_called()

    def test_linked(self):
        self.o["props"].update(允许读取当前值="是",读取方式="单次读取")
        self.ctx.objs["o"]=(self.o,self.i,"input")
        with patch.object(c,"read_once",return_value=42):
            self.assertEqual(self.ctx.read_output(obj("y",回读来源="o"),self.i),42)
            self.o["props"]["允许读取当前值"]="否"
            self.assertRaises(ob.ObjError,self.ctx.read_output,obj("y",回读来源="o"),self.i)

    def test_linked_output_sampling(self):
        self.o["props"].update(允许读取当前值="是",数据类型="滑块",读取方式="连续一致")
        self.ctx.objs["o"]=(self.o,self.i,"input")
        out=obj("y",回读来源="o",采样方式="自动",读取方式="中位数",读取次数=3,稳定判据="范围校验",下限=.2,上限=.7)
        with patch.object(c,"read_once",side_effect=[.9,.3,.1]) as read:
            self.assertEqual(self.ctx.read_output(out,self.i),.3)
            read.assert_called_with(self.ctx,self.o,self.i,True)
        self.o["props"].update(数据类型="表格",行数=1,列数=2)
        out["props"].update(读取方式="单次读取",稳定判据="连续一致")
        with patch.object(c,"read_once",side_effect=[[[1,2]],[[1,2]]]):
            self.assertEqual(self.ctx.read_output(out,self.i),"1\t2")

    def test_shortcut(self):
        self.assertEqual(inputq.shortcut("Ctrl + Shift + F24"),"ctrl+shift+f24")
        for v in ("F25","f0","ctrl+shift","alt+a+b"):
            self.assertRaises(inputq.InputError,inputq.shortcut,v)
        cmd=obj("cmd",所在页面="r",点击方式="快捷键",快捷键="F1")
        self.keys.side_effect=inputq.InputError("stop")
        self.assertRaises(ob.ObjError,self.ctx.click_command,cmd,self.i)
        self.keys.assert_called_once_with(3,"f1")

    def test_button(self):
        for how in ("单击","双击","右键","长按"):
            o=obj("cmd",所在页面="r",点击方式=how,按钮标签图_label=self.one,按钮标签图_rects=dict(crop=dict(x=8,y=5,w=30,h=22)))
            self.ctx.click_command(o,self.i)
            self.click.assert_called_with(3,123,216,how,800)
        self.assertEqual(self.click.call_count,4)

    def test_decimal(self):
        self.o["props"].update(最小值="0.1",最大值="2",步进值="0.2",默认值="0.3")
        self.assertEqual(c.numeric_text(self.o,""),"0.3")
        for v, expected in (("0.2","0.3"),("2.1","1.9"),("-1","0.1")):
            self.assertEqual(c.numeric_text(self.o,v),expected)
        for v in ("inf","0.3 ms"):
            self.assertRaises(ob.ObjError,self.ctx.write_input,self.o,self.i,v)
        self.click.assert_not_called()
        self.o["props"]["显示格式"]="科学计数法"
        self.assertEqual(c.numeric_text(self.o,"0.3"),"3E-1")

    def test_readback(self):
        self.o["props"]["回读误差"]="0.01"
        with patch.object(c,"read_once",return_value=2.01) as read:
            self.ctx.write_input(self.o,self.i,"2")
            self.assertRaises(ob.ObjError,self.ctx.write_input,self.o,self.i,"3")
            self.o["props"]["回读校验"]="否"
            self.ctx.write_input(self.o,self.i,"3")
            self.assertEqual(read.call_count,2)
            self.assertEqual(self.type_text.call_count,3)

    def test_slider(self):
        self.o["props"].update(数据类型="滑块",回读校验="否")
        for value in (0,.5,1):
            self.ctx.write_input(self.o,self.i,value)
            self.click.assert_called_with(3,140+round(100*value),216)
        for value, x in ((1.01, 240), (-.01, 140)):
            self.ctx.write_input(self.o,self.i,value)
            self.click.assert_called_with(3,x,216)

    def table(self,verify="否"):
        self.o["props"].update(数据类型="表格",行数=2,列数=2,回读校验=verify)
        return self.o

    def test_table(self):
        o=self.table()
        self.assertEqual(c.table_cell((10,20,81,41),(2,2),1,1),(50,40,41,21))
        self.assertRaises(ob.ObjError,c.table_cell,(0,0,1,1),(2,2),0,0)
        self.assertEqual(c.table_values(o,'[["-2","3.14"],["1e2","3,2"]]'),[["-2","3.14"],["100","3.2"]])
        self.assertEqual(c.table_values(o,"1\t2\r\n3\t4"),[["1","2"],["3","4"]])
        for raw in ('1','[[1,2],[3]]','[[1,2],[3,null]]','[[1,2],[3,""]]','[[1,2],[3,"x"]]','[[1,2],[3,"1e999"]]'):
            with patch.object(self.ctx,"goto_page") as nav:
                self.assertRaises(ob.ObjError,self.ctx.write_input,o,self.i,raw)
                nav.assert_not_called()
        self.click.assert_not_called()

    def test_table_bulk(self):
        o=self.table()
        with patch.object(window,"window_rect",return_value=(0,0,160,120)),patch.object(inputq,"paste_table") as paste,patch.object(vision,"read_box") as read:
            self.ctx.write_input(o,self.i,'[["1","2"],["3","4"]]')
            paste.assert_called_once_with(3,"1\t2\r\n3\t4")
            self.click.assert_called_once_with(3,165,210)
            self.type_text.assert_not_called()
            read.assert_not_called()

    def test_table_verify_and_stop(self):
        o=self.table("是")
        o["props"]["回读误差"]="0.01"
        data="[[1,2],[3,4]]"
        with patch.object(window,"window_rect",return_value=(0,0,160,120)),patch.object(inputq,"paste_table") as paste, \
             patch.object(vision,"read_box",side_effect=[dict(ok=True,value=v) for v in [1,2,3.01,4,1,2,3,4.2]]) as ocr:
            self.ctx.write_input(o,self.i,data)
            self.assertEqual([m.args[1] for m in ocr.call_args_list],[(40,5,50,11),(90,5,51,11),(40,16,50,11),(90,16,51,11)])
            self.assertRaisesRegex(ob.ObjError,"第 2 行第 2 列",self.ctx.write_input,o,self.i,data)
            self.assertEqual(paste.call_count,2)
            self.assertEqual(self.click.call_count,2)

    def test_table_manual_mode(self):
        o=self.table()
        o["props"]["写入方式"]="逐格写入"
        with patch.object(window,"window_rect",return_value=(0,0,160,120)),patch.object(inputq,"paste_table") as paste:
            self.ctx.write_input(o,self.i,'[[1,2],[3,4]]')
            self.assertEqual([x.args for x in self.click.call_args_list],[(3,165,210),(3,215,210),(3,165,221),(3,215,221)])
            self.assertEqual([x.args[1] for x in self.type_text.call_args_list],list("1234"))
            paste.assert_not_called()

    def test_table_no_retry(self):
        o=self.table()
        with patch.object(window,"window_rect",return_value=(0,0,160,120)), \
             patch.object(inputq,"paste_table",side_effect=inputq.InputError("busy")) as paste:
            self.assertRaises(ob.ObjError,self.ctx.write_input,o,self.i,'[[1,2],[3,4]]')
            paste.assert_called_once()
            self.click.assert_called_once()
            self.type_text.assert_not_called()

    def test_table_series(self):
        o=self.table()
        o["props"].update(允许读取当前值="是",读取方式="多次平均")
        with patch.object(c,"read_once",side_effect=[[[1,2],[3,4]],[[3,4],[5,6]]]):
            self.assertEqual(self.ctx.read_input(o,self.i),"2\t3\r\n4\t5")

    def test_table_loop(self):
        from velo.engine import Engine
        from velo.validation import FlowCheck
        o=self.table()
        o["values"]=['[[1,2],[3,4]]','[[5,6],[7,8]]']
        self.ctx.objs["o"]=(o,self.i,"input")
        eng=Engine()
        eng.ctx=self.ctx
        loop=eng._new_loop("id",{"refs":["o"]})
        self.assertEqual(loop.total,2)
        eng.loops=[loop]
        for loop.i in range(2):
            self.assertEqual(eng._input_value({"src":"当前循环的列表值"},o),o["values"][loop.i])
        check=MagicMock()
        FlowCheck.input_list(check,"k",o)
        check.error.assert_not_called()
        o["values"].append('[[1,""],[2,3]]')
        FlowCheck.input_list(check,"k",o)
        self.assertIn("第 3 张表",check.error.call_args.args[1])

    def test_paste_restores_clipboard(self):
        for seq,restore in (([5,5,5],True),([5,5,6],False)):
            with patch.object(inputq,"clip") as clip,patch.object(inputq,"_copy_formats",return_value={}), \
                 patch.object(inputq,"_restore_formats") as put_back,patch.object(inputq.win32gui,"GetForegroundWindow",return_value=3):
                self.keys.reset_mock()
                clip.GetClipboardSequenceNumber.side_effect=seq
                inputq.paste_table(3,"1\t2\r\n3\t4")
                self.keys.assert_called_once_with(3,"ctrl+v")
                self.assertEqual(put_back.called,restore)

    def test_switch_legacy(self):
        for kind in ("复选","开关"):
            self.o["props"].update(数据类型=kind,回读校验="否")
            self.o["values"]=["开启","关闭","true","false","开","关","选中","未选中",1,0]
            c.validate_choice_list(self.o)
            self.assertEqual(c.kind_of(self.o,True),"开关")
            self.assertEqual([c.binary(v) for v in self.o["values"]],[1,0]*5)
            with patch.object(c,"state",return_value=1):
                self.click.reset_mock()
                self.ctx.write_input(self.o,self.i,"开启")
                self.click.assert_not_called()
                self.ctx.write_input(self.o,self.i,"关闭")
                self.click.assert_called_once()
        self.o["values"]=["1","invalid"]
        self.assertRaisesRegex(ob.ObjError,"第 2 行",c.validate_choice_list,self.o)

    def test_option_list(self):
        for kind in ("下拉","单选"):
            self.o["props"].update(数据类型=kind,选项=" 低 \n\n中\n高 ")
            self.o["values"]=["中","高","低","中"]
            c.validate_choice_list(self.o)
            self.o["props"]["选项"]="中\n低"
            self.assertRaisesRegex(ob.ObjError,"第 2 行",c.validate_choice_list,self.o)
            self.o["props"]["选项"]="中\n低\n中"
            self.assertRaisesRegex(ob.ObjError,"重复",c.validate_choice_list,self.o)
            self.o["props"]["选项"]=""
            self.assertRaisesRegex(ob.ObjError,"第 1 行",c.validate_choice_list,self.o)

    def test_vertical_radio(self):
        self.o["props"].update(数据类型="单选",选项="低\n中\n高",排列="纵向",回读校验="否",
                               输入框位置_offset=dict(dx=32,dy=0,w=22,h=90),
                               选中标记图=vision.encode_image(self.image[41:57,43:59]))
        self.ctx.write_input(self.o,self.i,"中")
        self.click.assert_not_called()
        self.ctx.write_input(self.o,self.i,"高")
        self.click.assert_called_once_with(3,151,280)

    def test_toggle(self):
        crop=self.image[5:27,40:141]
        self.o["props"].update(数据类型="开关",开启图=vision.encode_image(crop),关闭图=vision.encode_image(255-crop),回读校验="否")
        self.ctx.write_input(self.o,self.i,"开")
        self.click.assert_not_called()
        self.ctx.write_input(self.o,self.i,"关")
        self.click.assert_called_once()
        self.assertRaises(ob.ObjError,c.state,self.ctx,self.o,np.zeros_like(crop))

    def test_progress(self):
        crop=np.zeros((20,100,3),np.uint8)
        crop[:,:27,2]=255
        o=obj("p",填充颜色="#ff0000")
        self.assertEqual(c.progress(self.ctx,o,crop),.27)
        o["props"].update(识别方式="滑块图形",滑块图=self.one)
        self.assertAlmostEqual(c.progress(self.ctx,o,self.image),8/130)

    def test_readings(self):
        for key,result in (("多次平均",2),("中位数",1),("多数表决",1),("容差内一致",4)):
            o=obj("x",读取方式=key,读取次数=3,读取容差=3)
            with patch.object(c,"read_once",side_effect=[1,1,4]):
                self.assertEqual(c.read_series(self.ctx,o,self.i),result)
        with patch.object(c,"read_once",side_effect=[1,1.01,1,1.01]):
            o=obj("x",允许误差=.01)
            self.assertEqual(c.read_series(self.ctx,o,self.i),1.01)
            o["props"]["采样方式"]="流程"
            self.assertEqual(c.read_series(self.ctx,o,self.i),1)

    def test_independent_sampling(self):
        o=obj("x",读取方式="多次平均",读取次数=3,稳定判据="容差内一致",稳定次数=2,允许误差=.1,
              **{"采样间隔(ms)":450,"读取间隔(ms)":70})
        with patch.object(c,"read_once",side_effect=[0,1,2,0,1,2.3]),patch.object(inputq,"sleep") as pause:
            self.assertAlmostEqual(c.read_series(self.ctx,o,self.i),1.1)
            self.assertEqual([x.args[0] for x in pause.call_args_list],[.07,.07,.45,.07,.07])
        o["props"].update(稳定判据="连续一致",允许误差=999)
        with patch.object(c,"read_once",side_effect=[0,1,2,0,1,3]):
            self.assertRaises(ob.ObjError,c.read_series,self.ctx,o,self.i)
        o["props"].update(采样方式="流程",稳定次数=-1)
        with patch.object(c,"read_once",side_effect=[0,2,4]):
            self.assertEqual(c.read_series(self.ctx,o,self.i),2)

    def test_range_after_aggregation(self):
        for form in ["输出框","进度条"]:
            o=obj("x",形式=form,读取方式="多次平均",读取次数=2,稳定判据="范围校验",下限=.4,上限=.6)
            with patch.object(c,"read_once",side_effect=[0,.8,.2,1,.5,.9]):
                self.assertEqual(c.read_series(self.ctx,o,self.i),.4)
                self.assertEqual(c.read_series(self.ctx,o,self.i),.6)
                self.assertRaises(ob.ObjError,c.read_series,self.ctx,o,self.i)
            o["props"].update(采样方式="流程",上限=-1)
            with patch.object(c,"read_once",side_effect=[.5,.9]):
                self.assertEqual(c.read_series(self.ctx,o,self.i),.7)
        legacy=obj("x",读取方式="范围校验",下限=0,上限=1)
        with patch.object(c,"read_once",return_value=2):
            self.assertRaises(ob.ObjError,c.read_series,self.ctx,legacy,self.i)
            legacy["props"]["采样方式"]="流程"
            self.assertEqual(c.read_series(self.ctx,legacy,self.i),2)

    def test_discrete_sampling(self):
        for form in ["输出框","指示灯","下拉框当前值","开关","图像特征","页面状态"]:
            o=obj("x",形式=form,数据类型="文本",读取方式="多数表决",读取次数=3,稳定判据="连续一致")
            with patch.object(c,"read_once",side_effect=["A","B","A","B","B","A"]):
                self.assertRaises(ob.ObjError,c.read_series,self.ctx,o,self.i)
            o["props"]["采样方式"]="流程"
            with patch.object(c,"read_once",side_effect=["A","B","A"]):
                self.assertEqual(c.read_series(self.ctx,o,self.i),"A")

    def test_long_press_abort(self):
        # 模拟在按下之后立即急停，验证释放鼠标不受急停锁存阻止。
        with patch.object(inputq, "_send") as send, patch.object(inputq, "_ensure_front"), \
                patch.object(inputq, "_same_app",return_value=True), \
                patch.object(inputq.win32gui,"WindowFromPoint",return_value=3), \
                patch.object(inputq.win32gui,"GetForegroundWindow",return_value=3), \
                patch.object(inputq.win32api,"SetCursorPos"), \
                patch.object(inputq.win32api,"GetCursorPos",return_value=(2,2)), \
                patch.object(inputq,"check",side_effect=[None,None,inputq.Aborted()]):
            self.assertRaises(inputq.Aborted, real_click,3,2,2,"长按",100)
            self.assertEqual(send.call_count,2)
            self.assertEqual(send.call_args.kwargs,{"release":True})
            self.assertEqual(send.call_args.args[0].u.mi.dwFlags,4)

    def test_feature_and_page(self):
        o=obj("s",所在页面="r",形式="页面状态",读取方式="单次读取")
        self.assertEqual(self.ctx.read_output(o,self.i),1)
        o["props"].update(形式="图像特征",目标图=self.one,标签图=self.one,框位置_offset=dict(dx=0,dy=0,w=31,h=23))
        self.assertEqual(self.ctx.read_output(o,self.i),1)
        o["props"]["目标图"]=self.two
        self.ctx._img.clear()
        self.assertEqual(self.ctx.read_output(o,self.i),0)

    def test_graph(self):
        cache={}
        o=obj("g",排除区域=[dict(x=0,y=0,w=.5,h=1)],必须先发生变化="是")
        pixels=np.zeros((10,10,3),np.uint8)
        frame=lambda:ob.GraphFrame(pixels.copy(),o,cache)
        a=frame()
        self.assertTrue(ob.frames_differ(a,frame()))
        pixels[:,:5]=200
        self.assertTrue(ob.frames_differ(a,frame()))
        self.assertFalse(cache.get("changed"))
        pixels[0,6,0]=1
        self.assertTrue(ob.frames_differ(a,frame()))
        self.assertFalse(ob.frames_differ(frame(),frame()))
        o["props"]["变化像素比例"]=.02
        self.assertFalse(ob.frames_differ(a,frame()))
        pixels[0,7,0]=1
        self.assertTrue(ob.frames_differ(a,frame()))


if __name__=="__main__":
    unittest.main(verbosity=2)
