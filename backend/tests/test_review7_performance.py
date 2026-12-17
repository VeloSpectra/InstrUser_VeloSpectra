"""七查05–07。仅使用合成图像，禁止真实点击、键盘或截取用户桌面。"""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from velo import capture, inputq, objects, vision, window


def instrument(key, frame):
    props = {"类型": "主页", "特征图": vision.encode_image(frame),
             "特征图_label": vision.encode_image(frame[8:24, 10:52]),
             "特征图_rects": {"crop": {"x": 10, "y": 8, "w": 42, "h": 16}}}
    return {"name": key, "id": key, "page": [{"name": key, "id": "p"+key, "props": props}]}


class FasterRecognition(unittest.TestCase):
    def setUp(self):
        self.a, self.b = np.random.default_rng(7).integers(0, 255, (2, 120, 160, 3), dtype=np.uint8)
        self.inst = instrument("a", self.a)
        self.page = self.inst["page"][0]
        self.ctx = objects.Ctx({"instruments": [self.inst, instrument("b", self.b)]})
        for inst in self.ctx.cfg["instruments"]:
            self.ctx.require_instrument(inst)
        self.frames = {1: self.b, 2: self.a}
        self.enterContext(patch.object(window, "process_windows", lambda: [
            SimpleNamespace(hwnd=h, pid=h+100) for h in self.frames]))
        self.enterContext(patch.object(window, "verify_owner"))
        self.enterContext(patch.object(window, "process_stamp", return_value=1))
        self.enterContext(patch.object(objects.os, "cpu_count", return_value=4))

    def test_all_candidates_but_one_capture_per_window_on_caller(self):
        caller = threading.get_ident()
        seen = []
        def frame(w):
            self.assertEqual(caller, threading.get_ident())
            seen.append(w.hwnd)
            return self.frames[w.hwnd]
        with patch.object(self.ctx, "_background", frame):
            self.ctx.bind_homes()
        self.assertEqual(seen, [1, 2])
        self.assertEqual(self.ctx._hwnd, {"a": 2, "b": 1})

    def test_late_duplicate_still_rejected_without_partial_commit(self):
        self.frames[3] = self.a.copy()
        with patch.object(self.ctx, "_background", lambda w: self.frames[w.hwnd]):
            with self.assertRaisesRegex(objects.ObjError, "多个窗口"):
                self.ctx.bind_homes()
        self.assertFalse(self.ctx._processes)
        self.assertFalse(self.ctx._hwnd)

    def test_exact_primary_still_needs_additional_tags(self):
        self.page["props"]["特征图_extras"] = [{"image": vision.encode_image(self.a[65:83, 30:75])}]
        frame = self.a.copy()
        frame[65:83, 30:75] = 0
        self.assertIsNone(self.ctx._match_page(self.page, frame))

    def test_exact_label_uses_current_pixels_then_falls_back_on_move(self):
        label = self.a[8:24, 10:52].copy()
        off = {"ref": {"W":160, "H":120, "x":10, "y":8}, "dx":1, "dy":30, "w":20, "h":9}
        with patch.object(vision, "match_multiscale", wraps=vision.match_multiscale) as full:
            self.assertEqual(vision.locate(self.a, label, off)["box_rect"], (11,38,20,9))
            full.assert_not_called()
            self.a[8:24, 10:52] = 0
            self.a[50:66, 60:102] = label
            self.assertEqual(vision.locate(self.a, label, off)["box_rect"], (61,80,20,9))
            full.assert_called_once()

    def test_no_shortcut_for_resized_screen_or_ocr(self):
        label = self.a[8:24, 10:52]
        with patch.object(vision, "match_multiscale", wraps=vision.match_multiscale) as full:
            vision.locate(self.a, label, {"ref":{"x":10,"y":8,"W":159,"H":120},
                                          "dx":0,"dy":1,"w":9,"h":3})
            full.assert_called_once()
        with patch.object(vision, "locate_ocr") as ocr:
            vision.locate(self.a, label, {"ocr":{}})
            ocr.assert_called_once()


class ScreenGuard(unittest.TestCase):
    def setUp(self):
        self.bounds = (-80, 10, 160, 120)
        self.fg = self.enterContext(patch.object(window.win32gui, "GetForegroundWindow", return_value=11))
        self.rect = self.enterContext(patch.object(window, "window_rect", return_value=self.bounds))
        self.wait = self.enterContext(patch.object(inputq, "sleep"))
        self.pixels = self.enterContext(patch.object(capture, "grab_region"))

    def grab(self):
        return capture._guarded_frame(11, self.bounds, self.bounds)

    def test_ignore_hidden_and_nonoverlapping_windows(self):
        self.rect.side_effect = [(80,10,35,25), (-10,15,100,30)]
        with patch.object(window.win32gui, "GetWindow", side_effect=[1,2,3,0]), \
                patch.object(window.win32gui, "IsWindowVisible", side_effect=[False,True,True]), \
                patch.object(window.win32gui, "IsIconic", return_value=False), \
                patch.object(window, "_cloaked", return_value=False):
            self.assertEqual(window.covering_window(11, self.bounds), 3)

    def test_transient_occlusion_discards_first_frame(self):
        self.pixels.side_effect = ["bad","fresh"]
        with patch.object(window, "covering_window", side_effect=[None,88,None,None]):
            self.assertEqual(self.grab(), "fresh")
            self.wait.assert_called_once()

    def test_focus_changed_after_capture(self):
        self.fg.side_effect = [11,12]
        with patch.object(window, "covering_window", return_value=None), \
                self.assertRaisesRegex(capture.DesktopChanged, "焦点"):
            self.grab()

    def test_switch_checks_focus_after_desktop_composition(self):
        self.fg.side_effect = [3, 11, 3]
        with patch.object(window.win32gui, "IsIconic", return_value=False), \
                patch.object(window.ctypes.windll.user32, "SetForegroundWindow"), \
                patch.object(window.time, "sleep") as delay, \
                patch.object(window._dwmapi, "DwmFlush", return_value=0):
            self.assertFalse(window.activate(11))
            delay.assert_called_once_with(.04)

    def test_failed_composition_retains_longer_wait(self):
        self.fg.side_effect = [3, 11, 11]
        with patch.object(window.win32gui, "IsIconic", return_value=False), \
                patch.object(window.ctypes.windll.user32, "SetForegroundWindow"), \
                patch.object(window.time, "sleep") as delay, \
                patch.object(window._dwmapi, "DwmFlush", return_value=-1):
            self.assertTrue(window.activate(11))
            self.assertEqual(delay.call_count, 2)

    def test_cancel_while_waiting_for_overlay(self):
        self.wait.side_effect = inputq.Aborted()
        with patch.object(window, "covering_window", return_value=88), self.assertRaises(inputq.Aborted):
            self.grab()
        self.pixels.assert_not_called()

    def test_persistent_cover_is_not_a_screen_sample(self):
        with patch.object(window, "covering_window", return_value=88), \
                patch.object(window.win32process, "GetWindowThreadProcessId", lambda h: (5, h)), \
                self.assertRaises(capture.Covered) as failure:
            self.grab()
        self.assertTrue(failure.exception.external)
        self.pixels.assert_not_called()


class OutputRecovery(unittest.TestCase):
    def setUp(self):
        self.img = np.random.default_rng(39).integers(0,255,(120,160,3),dtype=np.uint8)
        self.inst = instrument("i", self.img)
        self.page = self.inst["page"][0]
        self.ctx = objects.Ctx({"instruments":[self.inst]})
        self.bounds = (1,2,160,120)
        self.handles = self.enterContext(patch.object(self.ctx, "_windows_for", return_value=[11]))
        self.enterContext(patch.object(self.ctx, "check_target"))
        self.enterContext(patch.object(window.win32gui, "GetForegroundWindow", return_value=11))
        self.enterContext(patch.object(window, "info", return_value=SimpleNamespace(
            hwnd=11, rect=self.bounds, hung=False, minimized=False)))
        self.enterContext(patch.object(window, "window_rect", return_value=self.bounds))
        self.screen = self.enterContext(patch.object(capture, "grab_window",
                                                     side_effect=capture.Covered(self.bounds, True)))
        self.bg = self.enterContext(patch.object(capture, "print_window", return_value=self.img))

    def read(self):
        return self.ctx.find_page(self.page, self.inst, output=True)

    def test_fresh_output_recovered_and_page_rechecked(self):
        self.assertIs(self.read()[1], self.img)
        self.bg.return_value = np.full_like(self.img, 220)
        self.assertIsNone(self.read())
        self.assertEqual(self.bg.call_count, 2)

    def test_no_background_action_or_false_disappearance(self):
        with self.assertRaises(objects.ObjError):
            self.ctx.find_page(self.page, self.inst)
        with self.assertRaises(objects.DesktopOccluded):
            self.ctx.page_status(self.page, self.inst)
        self.bg.assert_not_called()

    def test_no_recovery_for_dialog_menu_or_new_sibling(self):
        self.screen.side_effect = capture.Covered(self.bounds, False)
        with self.assertRaises(objects.ObjError):
            self.read()
        self.screen.side_effect = capture.Covered(self.bounds, True)
        self.ctx.menu_state.windows[12] = object()
        with self.assertRaises(objects.ObjError):
            self.read()
        self.ctx.menu_state.windows.clear()
        self.handles.side_effect = [[11],[11,22]]
        with self.assertRaises(objects.ObjError):
            self.read()
        self.bg.assert_not_called()

    def test_invalid_or_stale_background_rejected(self):
        for image in (None, np.zeros_like(self.img), self.img[:-3]):
            self.bg.return_value = image
            with self.assertRaises(objects.ObjError):
                self.read()
        def changed(_):
            self.ctx.menu_state.set_overlay(11, None)
            return self.img
        self.bg.side_effect = changed
        with self.assertRaisesRegex(objects.ObjError, "丢弃"):
            self.read()


class LayeredWindows(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((40, 60, 3), 84, np.uint8)
        self.screen = self.frame.copy()
        self.bounds = (3, 7, 60, 40)
        self.enterContext(patch.object(capture, "_reported_covers", set()))
        self.pid = self.enterContext(patch.object(capture.win32process, "GetWindowThreadProcessId",
                                                   side_effect=lambda h: (1, h)))
        self.style = self.enterContext(patch.object(capture.win32gui, "GetWindowLong",
                                                     return_value=capture.win32con.WS_EX_LAYERED))
        self.enterContext(patch.object(capture.win32gui, "GetClassName", return_value="TestLayer"))
        self.enterContext(patch.object(window, "window_rect", return_value=self.bounds))
        self.ref = self.enterContext(patch.object(capture, "print_window", return_value=self.frame))
        self.pixels = self.enterContext(patch.object(capture, "grab_region", return_value=self.screen))

    def compare(self):
        return capture._compare_layer(11, 88, self.bounds, self.bounds)

    def test_local_difference_is_never_used_for_action(self):
        self.screen[20, 20, 2] = 99
        frame = self.compare()
        self.assertIsInstance(frame, capture.ComparedFrame)
        self.assertEqual(frame[20, 20, 2], 99)
        self.assertEqual(frame.reference[20, 20, 2], 84)
        objects.Ctx.verify_regions(frame, (5, 5, 10, 10))
        with self.assertRaises(objects.RegionChanged):
            objects.Ctx.verify_regions(frame, (5, 5, 10, 10), (20, 20, 1, 1))
        for rect in ((-1, 0, 2, 2), (0, 0, 0, 2), (59, 39, 2, 2)):
            with self.assertRaises(capture.Covered):
                capture.verify_region(frame, rect)

    def test_untrusted_or_unrelated_images_rejected(self):
        for image in (None, self.frame[:-1], np.zeros_like(self.frame), self.frame + 1):
            self.ref.return_value = image
            self.assertIsNone(self.compare())

    def test_no_exception_for_instrument_dialog_or_opaque_window(self):
        self.style.return_value = 0
        self.assertIsNone(self.compare())
        self.style.return_value = capture.win32con.WS_EX_TRANSPARENT
        self.pid.side_effect = lambda h: (2, 11)
        self.assertIsNone(self.compare())
        self.ref.assert_not_called()
        self.pixels.assert_not_called()

    def test_stale_frame_discarded_when_overlay_disappears(self):
        fresh = self.screen + 1
        self.pixels.side_effect = [self.screen, fresh]
        with patch.object(window, "covering_window", side_effect=[88, None, None, None]), \
                patch.object(capture.win32gui, "GetForegroundWindow", return_value=11), \
                patch.object(inputq, "sleep"):
            self.assertIs(capture._guarded_frame(11, self.bounds, self.bounds), fresh)


class RegionRecovery(unittest.TestCase):
    def setUp(self):
        self.ctx = objects.Ctx({"instruments": []})
        self.locate = self.enterContext(patch.object(self.ctx, "_locate_box_once"))
        self.sleep = self.enterContext(patch.object(inputq, "sleep"))

    def read(self):
        return self.ctx._locate_box({"name": "读回"}, {}, "值框")

    def test_only_resample_on_frame_change(self):
        self.locate.side_effect = [objects.RegionChanged("数值刷新"), "新图"]
        self.assertEqual(self.read(), "新图")
        self.assertEqual(self.locate.call_count, 2)
        self.sleep.assert_called_once_with(.04)

    def test_persistent_change_aborts(self):
        self.locate.side_effect = objects.RegionChanged("持续遮挡")
        with self.assertRaises(objects.RegionChanged):
            self.read()
        self.assertEqual(self.locate.call_count, 5)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [.04, .08, .16, .32])

    def test_monitor_or_unrelated_error_has_no_retry(self):
        self.locate.side_effect = objects.DesktopOccluded("失去焦点")
        with self.assertRaises(objects.DesktopOccluded):
            self.read()
        self.ctx._passive = True
        self.locate.side_effect = objects.RegionChanged("监控采样失效")
        with self.assertRaises(objects.RegionChanged):
            self.read()
        self.assertEqual(self.locate.call_count, 2)
        self.sleep.assert_not_called()

    def test_cancellable_between_samples(self):
        self.locate.side_effect = objects.RegionChanged("数值刷新")
        self.sleep.side_effect = inputq.Aborted()
        with self.assertRaises(inputq.Aborted):
            self.read()
        self.assertEqual(self.locate.call_count, 1)
