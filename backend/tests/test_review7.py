"""七查回归。真实 Tk 弹窗和键盘布局另见 check_motion_dropdown.py。"""
import unittest
from unittest.mock import Mock, patch

import numpy as np

from test_phase1 import node, link, config
from velo import engine, input_language, inputq, menus, server


def pair(kind, **data):
    step = node(kind, None, errmon="errorFlow", **data)
    step["inputs"]["input_1"] = link(1, 1)
    return {"1": node("start", 2), "2": step}


class ManualChecks(unittest.TestCase):
    def check(self, nodes):
        ctx, _, _ = engine.Engine().preflight(config(nodes), "F", manual=True)
        self.assertFalse(ctx.flow_warnings)

    def test_manual_api_and_launch_preflight_are_separate(self):
        with patch.object(inputq.Hotkey, "set"):
            app = server.create_app("local-test", None)
        check = next(r.endpoint for r in app.routes if r.path == "/api/run/check")
        cfg = config(pair("time_op", op="启动计时器"))
        self.assertEqual(check(server.CheckReq(config=cfg, flow="F", manual=True)),
                         {"ok": True, "warnings": []})
        with self.assertRaises(server.HTTPException) as failure:
            check(server.CheckReq(config=cfg, flow="F"))
        self.assertIn("执行出口", str(failure.exception.detail))

    def test_unwired_outputs_across_node_types(self):
        condition = {"items": [{"ref": "r", "cmp": "=", "value": "0"}]}
        for kind, fields in [("wait", dict(sec=0)), ("branch", dict(cond=condition)),
                             ("loop", dict(mode="固定次数", n=2)), ("while", dict(cond=condition)),
                             ("reg_get", dict(ref="r")), ("reg_set", dict(ref="r", src="固定值", value=1))]:
            with self.subTest(kind=kind):
                self.check(pair(kind, **fields))
        self.check({"1": node("start"), "2": node("monitor", trig="流程触发", max=1)})

    def test_loop_with_only_done_connected(self):
        nodes = pair("loop", mode="固定次数", n=2)
        nodes["2"]["outputs"] = node("loop", None, 3)["outputs"]
        nodes["3"] = node("end")
        nodes["3"]["inputs"]["input_1"] = link(2, 2)
        self.check(nodes)
        with self.assertRaisesRegex(RuntimeError, "循环体和完成出口"):
            engine.Engine().preflight(config(nodes), "F")

    def test_execution_input_even_on_lazy_node(self):
        nodes = {"1": node("start"), "2": node("reg_get", ref="r")}
        with self.assertRaisesRegex(RuntimeError, "执行入口没有连线"):
            self.check(nodes)

    def test_enabled_data_inputs(self):
        self.check(pair("calc", a=0, b=2))
        nodes = pair("calc")
        with self.assertRaisesRegex(RuntimeError, "缺少B输入连线"):
            self.check(nodes)
        for idx in (3, 4):
            nodes[str(idx)] = node("const", value=str(idx))
            nodes["2"]["inputs"][f"input_{idx-1}"] = link(idx, 1)
            nodes[str(idx)]["outputs"]["output_1"] = {
                "connections": [{"node": "2", "output": f"input_{idx-1}"}]}
        self.check(nodes)

    def test_hidden_slots_preserve_numbering(self):
        nodes = pair("branch", nin=3, cond={"items": [{"ref": "@3", "cmp": "=", "value": "0"}]})
        with self.assertRaises(RuntimeError) as error:
            self.check(nodes)
        self.assertIn("缺少数据3输入连线", str(error.exception))
        self.assertNotIn("缺少数据1", str(error.exception))
        self.assertNotIn("缺少数据2", str(error.exception))


class InputLanguage(unittest.TestCase):
    def setUp(self):
        self.say = Mock()
        self.lang = input_language.EnglishInput({}, self.say)
        self.layout = 0x804
        self.identity = (11, 23, "Test", 47)
        def switch(hwnd, layout):
            self.layout = layout
        self.send = Mock(side_effect=switch)
        for obj, attr, fn in [
            (input_language.window, "identity", lambda _: self.identity),
            (input_language.win32api, "GetKeyboardLayout", lambda _: self.layout),
            (input_language, "english_layout", lambda: 0x409),
            (input_language, "request", self.send),
        ]:
            self.enterContext(patch.object(obj, attr, fn))

    def test_restore_once(self):
        self.lang.prepare(5, 11, 47)
        self.lang.prepare(5, 11, 47)
        self.assertEqual(self.layout, 0x409)
        self.lang.restore()
        self.lang.restore()
        self.assertEqual(self.layout, 0x804)
        self.assertEqual(self.send.call_count, 2)

    def test_user_change_or_replaced_process(self):
        self.lang.prepare(5, 11, 47)
        self.layout = 0x411
        self.lang.restore()
        self.assertEqual(self.layout, 0x411)
        self.lang.prepare(5, 11, 47)
        self.identity = (11, 23, "Test", 48)
        self.lang.restore()
        self.assertEqual(self.layout, 0x409)
        self.assertEqual(self.send.call_count, 2)

    def test_no_target_and_opt_out(self):
        input_language.EnglishInput({"english_input": "否"}, self.say).prepare(5, 11, 47)
        self.lang.prepare(5, 11, 48)
        self.say.assert_not_called()
        with patch.object(input_language, "english_layout", return_value=None):
            self.lang.prepare(5, 11, 47)
            self.lang.prepare(5, 11, 47)
        self.say.assert_called_once()
        self.send.assert_not_called()


class DropdownSafety(unittest.TestCase):
    def test_only_tk_popdown_of_same_thread(self):
        gui = inputq.win32gui
        tid = {1: 9, 2: 9}
        for obj, attr, result in [
            (gui, "IsWindow", True), (gui, "IsWindowVisible", True), (gui, "GetWindow", 0),
            (gui, "GetWindowLong", 0x56000008), (gui, "GetClassName", "TkTopLevel"),
            (gui, "GetWindowText", "popdown"), (inputq, "_same_app", True), (inputq, "_pid", 17),
            (inputq.window, "_cloaked", False), (inputq.window, "identity", (17, 9, "TkTopLevel", 45)),
            (inputq.window, "window_rect", (1, 1, 79, 112)), (inputq.window, "input_indicator", False),
        ]:
            self.enterContext(patch.object(obj, attr, return_value=result))
        with patch.object(inputq.win32process, "GetWindowThreadProcessId", lambda h: (tid[h], 17)):
            self.assertIsNotNone(inputq.popup_stamp(2, 1))
            with patch.object(gui, "GetWindowText", return_value="错误"):
                self.assertIsNone(inputq.popup_stamp(2, 1))
            tid[2] = 10
            self.assertIsNone(inputq.popup_stamp(2, 1))

    def test_never_escape_reused_error_window(self):
        ctx = Mock(trace=None)
        session = menus.PanelSession(ctx, {}, {})
        session.hwnd, session.root = 1, (0, 0, 200, 200)
        bounds = (10, 10, 79, 112)
        frame = np.zeros((112, 79, 3), np.uint8)
        panel = menus.Panel(2, bounds, frame, object())
        session.stack.append(panel)
        session.confirmed.add(id(panel))
        error = frame.copy()
        error[:, 15:38] = 255
        with patch.object(inputq, "check"), patch.object(inputq, "menu_valid", return_value=True), \
                patch.object(menus.window, "window_rect", return_value=session.root), \
                patch.object(menus.capture, "grab_window", return_value=(error, bounds, True)), \
                patch.object(inputq, "keys") as keys:
            self.assertFalse(session.dismiss(verify_content=True))
            keys.assert_not_called()
