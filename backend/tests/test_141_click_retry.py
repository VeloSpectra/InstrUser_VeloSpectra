"""1.4.1：点击在发出前被取消时，重新定位并重试，不再直接让流程失败。"""
import ctypes
import time
import unittest
from unittest import mock

from velo import controls, inputq, objects


class CancelledClassificationTest(unittest.TestCase):
    def _click(self, inner, **kw):
        with mock.patch.object(inputq, "_click", side_effect=inner):
            inputq.click(1, 10, 10, **kw)

    def test_failure_before_any_event_is_cancelled(self):
        def inner(*a):
            raise inputq.InputError("点击前目标发生变化，已取消点击")
        with self.assertRaises(inputq.Cancelled):
            self._click(inner)

    def test_failure_after_first_event_is_not_cancelled(self):
        def inner(hwnd, x, y, how, hold, menu, stamp, before, sent):
            sent.append(0)
            raise inputq.InputError("长按期间目标改变")
        with self.assertRaises(inputq.InputError) as caught:
            self._click(inner)
        self.assertNotIsInstance(caught.exception, inputq.Cancelled)

    def test_menu_click_is_never_cancelled(self):
        def inner(*a):
            raise inputq.InputError("下拉菜单已关闭或目标改变")
        with self.assertRaises(inputq.InputError) as caught:
            self._click(inner, menu=5)
        self.assertNotIsInstance(caught.exception, inputq.Cancelled)


def make_ctx(retries=3):
    ctx = objects.Ctx.__new__(objects.Ctx)
    ctx.retries = retries
    ctx.say = mock.Mock()
    ctx.trace = None
    ctx.require_action = mock.Mock()
    ctx.is_menu = mock.Mock(return_value=False)
    ctx.action_checkpoint = mock.Mock(return_value=False)
    ctx.check_target = mock.Mock()
    ctx.command_target = mock.Mock(return_value=(7, (100, 200, "单击", 800)))
    ctx.page_of = mock.Mock(return_value=None)
    return ctx


class CommandRetryTest(unittest.TestCase):
    def test_cancelled_click_is_relocated_and_retried(self):
        ctx = make_ctx()
        clicks = mock.Mock(side_effect=[inputq.Cancelled("点击前目标发生变化，已取消点击"), None])
        with mock.patch.object(inputq, "click", clicks), mock.patch.object(inputq, "move_away"), \
                mock.patch.object(inputq, "wait_quiet") as sleep:
            ctx.click_command({"id": "c", "name": "开始"}, {"id": "i", "name": "仪器"})
        self.assertEqual(clicks.call_count, 2)
        self.assertEqual(ctx.command_target.call_count, 2)   # 重试前重新定位按钮
        sleep.assert_called_once_with(objects.CANCEL_WAIT, objects.CANCEL_LIMIT)
        self.assertEqual([c.args[0] for c in ctx.say.call_args_list], ["warn", "info"])

    def test_gives_up_after_global_retries(self):
        ctx = make_ctx(retries=2)
        clicks = mock.Mock(side_effect=inputq.Cancelled("点击前目标发生变化，已取消点击"))
        with mock.patch.object(inputq, "click", clicks), mock.patch.object(inputq, "move_away"), \
                mock.patch.object(inputq, "wait_quiet"):
            with self.assertRaises(objects.ObjError):
                ctx.click_command({"id": "c", "name": "开始"}, {"id": "i", "name": "仪器"})
        self.assertEqual(clicks.call_count, 3)

    def test_click_that_was_partly_sent_is_not_retried(self):
        ctx = make_ctx()
        clicks = mock.Mock(side_effect=inputq.InputError("长按期间目标改变"))
        with mock.patch.object(inputq, "click", clicks), mock.patch.object(inputq, "move_away"), \
                mock.patch.object(inputq, "wait_quiet"):
            with self.assertRaises(objects.ObjError):
                ctx.click_command({"id": "c", "name": "开始"}, {"id": "i", "name": "仪器"})
        self.assertEqual(clicks.call_count, 1)


class WriteRetryTest(unittest.TestCase):
    def test_first_click_cancel_becomes_action_cancelled(self):
        with mock.patch.object(inputq, "click", side_effect=inputq.Cancelled("已取消点击")):
            with self.assertRaises(objects.ActionCancelled):
                controls._first_click(1, (2, 3))

    def test_write_is_retried_only_for_action_cancelled(self):
        ctx = make_ctx()
        o, inst = {"id": "x", "name": "目标磁场"}, {"id": "i", "name": "仪器"}
        write = mock.Mock(side_effect=[objects.ActionCancelled("已取消点击"), "200"])
        with mock.patch.object(controls, "write_control", write), mock.patch.object(inputq, "wait_quiet"):
            self.assertEqual(ctx.write_input(o, inst, 200), "200")
        self.assertEqual(write.call_count, 2)
        write = mock.Mock(side_effect=objects.ObjError("回读 1 与期望值 2 不一致，未重复操作"))
        with mock.patch.object(controls, "write_control", write), mock.patch.object(inputq, "wait_quiet"):
            with self.assertRaises(objects.ObjError):
                ctx.write_input(o, inst, 200)
        self.assertEqual(write.call_count, 1)


class NewWindowRetryTest(unittest.TestCase):
    """流程运行中别的程序弹出窗口导致失败时，重新置前后重试。"""

    def _ctx(self, new):
        ctx = make_ctx()
        ctx._running = True
        ctx.desktop_mark = mock.Mock(return_value=(frozenset(), 0.0))
        ctx.intruders = mock.Mock(return_value=new)
        ctx.menu_blocked = mock.Mock(return_value=False)
        return ctx

    def test_write_is_redone_when_a_foreign_window_appeared(self):
        ctx = self._ctx(["系统通知"])
        write = mock.Mock(side_effect=[objects.ObjError("页面「主页」截图失败"), "200"])
        with mock.patch.object(controls, "write_control", write), mock.patch.object(inputq, "wait_quiet"):
            self.assertEqual(ctx.write_input({"id": "x", "name": "目标磁场"}, {"id": "i", "name": "仪器"}, 200), "200")
        self.assertEqual(write.call_count, 2)

    def test_write_is_not_redone_without_a_new_window(self):
        ctx = self._ctx([])
        write = mock.Mock(side_effect=objects.ObjError("回读 1 与期望值 2 不一致，未重复操作"))
        with mock.patch.object(controls, "write_control", write), mock.patch.object(inputq, "wait_quiet"):
            with self.assertRaises(objects.ObjError):
                ctx.write_input({"id": "x", "name": "目标磁场"}, {"id": "i", "name": "仪器"}, 200)
        self.assertEqual(write.call_count, 1)

    def test_failed_confirm_button_is_never_redone(self):
        ctx = self._ctx(["系统通知"])
        write = mock.Mock(side_effect=objects.ConfirmFailed("已写入，按钮确认失败"))
        with mock.patch.object(controls, "write_control", write), mock.patch.object(inputq, "wait_quiet"):
            with self.assertRaises(objects.ConfirmFailed):
                ctx.write_input({"id": "x", "name": "目标磁场"}, {"id": "i", "name": "仪器"}, 200)
        self.assertEqual(write.call_count, 1)

    def test_command_is_relocated_when_a_foreign_window_appeared_before_click(self):
        ctx = self._ctx(["系统通知"])
        ctx.command_target = mock.Mock(side_effect=[objects.ObjError("页面「主页」截图失败"), (7, (100, 200, "单击", 800))])
        with mock.patch.object(inputq, "click") as click, mock.patch.object(inputq, "move_away"), \
                mock.patch.object(inputq, "wait_quiet"):
            ctx.click_command({"id": "c", "name": "开始"}, {"id": "i", "name": "仪器"})
        click.assert_called_once()

    def test_intruders_ignores_instrument_windows_and_old_windows(self):
        from velo import window
        pids = {10: 111, 11: 222, 12: 222, 13: 333}       # 句柄 → 进程
        with mock.patch.object(window, "desktop_mark", return_value=frozenset({10, 11, 12, 13})), \
                mock.patch.object(window.win32process, "GetWindowThreadProcessId", side_effect=lambda h: (0, pids[h])), \
                mock.patch.object(window.win32gui, "IsWindowVisible", return_value=True), \
                mock.patch.object(window.win32gui, "IsIconic", return_value=False), \
                mock.patch.object(window, "_cloaked", return_value=False), \
                mock.patch.object(window.win32gui, "GetWindowRect", return_value=(0, 0, 300, 200)), \
                mock.patch.object(window.win32gui, "GetWindowText", side_effect=lambda h: f"窗口{h}"), \
                mock.patch.object(window.win32gui, "GetForegroundWindow", return_value=10):
            # 10 是仪器主窗口，11 是原有的别的程序，12 是它新弹出的窗口，13 是仪器进程 333 的新弹窗
            self.assertEqual(window.intruders(frozenset({10, 11}), {111, 333}), ["窗口12"])
            self.assertEqual(window.intruders(frozenset({10, 11, 12, 13}), {111, 333}), [])

    def test_short_lived_popup_is_remembered_by_foreground_log(self):
        from velo import desktopwatch
        w = desktopwatch.Watch()
        w.events.extend([(1.0, 500, "旧通知"), (5.0, 111, "仪器"), (6.0, 500, "系统通知")])
        self.assertEqual(w.since(4.0, {111}), ["系统通知"])
        self.assertEqual(w.since(7.0, {111}), [])

    def test_foreground_watch_records_real_switches(self):
        import win32con, win32gui
        from velo import desktopwatch
        w = desktopwatch.Watch()
        w.start()
        self.addCleanup(w.stop)
        start = time.monotonic()
        h = win32gui.CreateWindowEx(win32con.WS_EX_TOOLWINDOW, "STATIC", "前台记录测试", win32con.WS_POPUP | win32con.WS_VISIBLE,
                                    0, 0, 40, 20, 0, 0, 0, None)
        try:
            try:
                win32gui.SetForegroundWindow(h)
            except Exception:
                self.skipTest("当前桌面不允许切换前台")
            end = time.monotonic() + 1
            while time.monotonic() < end and not w.since(start, set()):
                win32gui.PumpWaitingMessages()
                time.sleep(0.02)
        finally:
            win32gui.DestroyWindow(h)
        if win32gui.GetForegroundWindow() != h and not w.since(start, set()):
            self.skipTest("当前桌面不允许切换前台")
        self.assertIn("前台记录测试", w.since(start, set()))

    def test_guard_is_forced_while_a_list_is_open(self):
        from velo import inputguard
        g = inputguard.Guard()
        self.addCleanup(g.stop)
        g.enabled = False
        self.assertFalse(g.acquire())
        g.release()
        self.assertTrue(g.acquire(5, force=True))
        self.assertGreater(g._deadline - g._started, 4)
        g.release()
        self.assertEqual(g._depth, 0)


class WaitQuietTest(unittest.TestCase):
    def test_returns_after_cursor_stays_still(self):
        moves = iter([(0, 0), (5, 5), (5, 5), (5, 5), (5, 5)])
        clock = iter(x / 10 for x in range(1000))
        with mock.patch.object(inputq.win32api, "GetCursorPos", side_effect=lambda: next(moves, (5, 5))), \
                mock.patch.object(inputq.time, "monotonic", side_effect=lambda: next(clock)), \
                mock.patch.object(inputq, "sleep") as sleep:
            inputq.wait_quiet(0.5, 20)
        self.assertGreaterEqual(sleep.call_count, 2)
        self.assertLess(sleep.call_count, 20)

    def test_gives_up_at_limit_when_cursor_keeps_moving(self):
        pos = iter((i, i) for i in range(10000))
        clock = iter(x / 10 for x in range(100000))
        with mock.patch.object(inputq.win32api, "GetCursorPos", side_effect=lambda: next(pos)), \
                mock.patch.object(inputq.time, "monotonic", side_effect=lambda: next(clock)), \
                mock.patch.object(inputq, "sleep") as sleep:
            inputq.wait_quiet(1.0, 3.0)
        self.assertLess(sleep.call_count, 40)


class DragAndKeysTest(unittest.TestCase):
    def test_drag_cancelled_before_press_can_be_retried(self):
        def inner(hwnd, start, end, before, pressed):
            raise inputq.InputError("拖动时鼠标位置发生变化")
        with mock.patch.object(inputq, "_drag", side_effect=inner):
            with self.assertRaises(inputq.Cancelled):
                inputq.drag(1, (0, 0), (5, 0), before_press=lambda: None)

    def test_drag_failure_after_press_is_final(self):
        def inner(hwnd, start, end, before, pressed):
            pressed.append(1)
            raise inputq.InputError("拖动时鼠标位置发生变化")
        with mock.patch.object(inputq, "_drag", side_effect=inner):
            with self.assertRaises(inputq.InputError) as caught:
                inputq.drag(1, (0, 0), (5, 0), before_press=lambda: None)
        self.assertNotIsInstance(caught.exception, inputq.Cancelled)

    def test_keys_report_focus_loss_before_sending(self):
        with mock.patch.object(inputq.win32gui, "GetForegroundWindow", return_value=99), \
                mock.patch.object(inputq, "_send") as send, \
                mock.patch.object(inputq.inputguard.guard, "acquire", return_value=False):
            with self.assertRaises(inputq.FocusLost):
                inputq.keys(1, "enter")
            with self.assertRaises(inputq.FocusLost):
                inputq.type_text(1, "12")
        send.assert_not_called()

    def test_shortcut_command_is_retried_after_focus_loss(self):
        ctx = make_ctx()
        ctx.command_target = mock.Mock(return_value=(7, "f5"))
        keys = mock.Mock(side_effect=[inputq.FocusLost("输入期间目标窗口失去焦点"), None])
        with mock.patch.object(inputq, "keys", keys), mock.patch.object(inputq, "wait_quiet"):
            ctx.click_command({"id": "c", "name": "刷新"}, {"id": "i", "name": "仪器"})
        self.assertEqual(keys.call_count, 2)


class ConfirmationRetryTest(unittest.TestCase):
    def test_confirm_click_cancelled_before_send_is_repeated(self):
        ctx = make_ctx()
        ctx.menu_state = mock.Mock()
        ctx.menu_state.frame_overlay.return_value = None
        ctx._visible_match = mock.Mock(return_value=True)
        frame = mock.Mock(shape=(10, 10, 3))
        image = mock.Mock(shape=(10, 10, 3))
        clicks = mock.Mock(side_effect=[inputq.Cancelled("点击前目标发生变化，已取消点击"), None])
        with mock.patch.object(controls.capture, "grab_window", return_value=(frame, (0, 0, 10, 10), True)), \
                mock.patch.object(controls, "confirmation_rect", return_value=(1, 1, 4, 4)), \
                mock.patch.object(inputq, "click", clicks), mock.patch.object(inputq, "sleep"), \
                mock.patch.object(inputq, "wait_quiet") as quiet:
            controls.press_confirmation(ctx, {"id": "x", "name": "目标"}, {"id": "i"}, (5, image, (0, 0), (0, 0, 8, 8), None),
                                        (1, 1, 4, 4))
        self.assertEqual(clicks.call_count, 2)
        quiet.assert_called_once()


class MenuRetryTest(unittest.TestCase):
    def _run(self, session_factory, retries=3):
        from velo import menus
        ctx = make_ctx(retries)
        with mock.patch.object(menus, "validate"), mock.patch.object(menus, "Session", side_effect=session_factory), \
                mock.patch.object(inputq, "wait_quiet"):
            return ctx, menus.run(ctx, {"id": "m", "name": "导出"}, {"id": "i"})

    def _session(self, outcome, final_started=False, dismissed=True):
        s = mock.Mock(blocked=False, initial_windows={}, final_started=final_started, level=1, waiting=False, stack=[])
        s.execute.side_effect = outcome if isinstance(outcome, list) else [outcome]
        s.dismiss.return_value = dismissed
        return s

    def test_interrupted_menu_is_closed_and_restarted(self):
        sessions = [self._session(inputq.InputError("操作期间鼠标被移动")), self._session({"ok": True})]
        it = iter(sessions)
        ctx, result = self._run(lambda *a: next(it))
        self.assertEqual(result, {"ok": True})
        sessions[0].dismiss.assert_called_once()
        self.assertEqual(ctx.say.call_args_list[0].args[0], "warn")

    def test_menu_is_not_restarted_once_final_click_started(self):
        sessions = [self._session(inputq.InputError("操作期间鼠标被移动"), final_started=True)]
        it = iter(sessions)
        with self.assertRaises(objects.ObjError):
            self._run(lambda *a: next(it))
        sessions[0].block.assert_called_once()

    def test_menu_is_not_restarted_when_close_cannot_be_confirmed(self):
        sessions = [self._session(inputq.InputError("操作期间鼠标被移动"), dismissed=False)]
        it = iter(sessions)
        with self.assertRaises(objects.ObjError):
            self._run(lambda *a: next(it))

    def test_recognition_failure_is_not_retried(self):
        sessions = [self._session(objects.ObjError("未找到菜单项"))]
        it = iter(sessions)
        with self.assertRaises(objects.ObjError):
            self._run(lambda *a: next(it))


class InputGuardTest(unittest.TestCase):
    """真实安装低级钩子：用无标记的注入事件模拟用户输入。"""

    def setUp(self):
        from velo import inputguard
        self.g = inputguard.Guard()
        self.addCleanup(self.g.stop)

    def _user_move(self, n=5):
        import ctypes, time
        for _ in range(n):
            ctypes.windll.user32.mouse_event(1, 3, 0, 0, 0)
            time.sleep(0.01)
        time.sleep(0.05)

    def test_user_mouse_is_swallowed_only_while_blocked(self):
        import win32api
        start = win32api.GetCursorPos()
        self.addCleanup(win32api.SetCursorPos, start)
        self.assertTrue(self.g.acquire())
        self._user_move()
        blocked = win32api.GetCursorPos()
        self.g.release()
        self.assertEqual(blocked, start)
        self.assertGreaterEqual(self.g.swallowed, 5)
        self._user_move()
        self.assertNotEqual(win32api.GetCursorPos(), start)

    def test_block_lapses_at_time_limit(self):
        import time, win32api
        start = win32api.GetCursorPos()
        self.addCleanup(win32api.SetCursorPos, start)
        self.assertTrue(self.g.acquire(0.1))
        time.sleep(0.2)
        self._user_move()
        self.g.release()
        self.assertNotEqual(win32api.GetCursorPos(), start)

    def test_own_events_pass(self):
        import win32api
        start = win32api.GetCursorPos()
        self.addCleanup(win32api.SetCursorPos, start)
        self.assertTrue(self.g.acquire())
        win32api.SetCursorPos((start[0] + 7, start[1]))
        moved = win32api.GetCursorPos()
        self.g.release()
        self.assertEqual(moved, (start[0] + 7, start[1]))
        self.assertEqual(inputq._mouse(2).u.mi.dwExtraInfo, inputq.inputguard.MAGIC)

    def test_hotkey_is_recognised_while_blocked(self):
        import ctypes, threading, time
        fired = threading.Event()
        self.g.hotkey, self.g.on_hotkey = inputq.parse_hotkey("Ctrl+Shift+F9"), fired.set
        u = ctypes.windll.user32
        self.assertTrue(self.g.acquire())
        try:
            for vk in (0x11, 0x10, 0x78):
                u.keybd_event(vk, 0, 0, 0)
            self.assertTrue(fired.wait(1))
        finally:
            for vk in (0x78, 0x10, 0x11):
                u.keybd_event(vk, 0, 2, 0)
            time.sleep(0.05)
            self.g.release()

    def test_release_of_swallowed_press_is_swallowed_too(self):
        # 用户松开鼠标不能打断本程序正在进行的拖动；屏蔽前就按着的键松开时照常放行。
        from velo import inputguard as G
        info = G.MSLLHOOKSTRUCT()
        ptr = ctypes.cast(ctypes.pointer(info), ctypes.c_void_p).value
        self.g._depth, self.g._deadline = 1, time.monotonic() + 5
        with mock.patch.object(G.user32, "CallNextHookEx", return_value=0) as passed:
            self.assertEqual(self.g._mouse_proc(0, 0x202, ptr), 0)     # 屏蔽前按下的左键松开：放行
            self.assertEqual(passed.call_count, 1)
            self.assertEqual(self.g._mouse_proc(0, 0x201, ptr), 1)     # 屏蔽期间按下：吞掉
            self.assertEqual(self.g._mouse_proc(0, 0x202, ptr), 1)     # 对应的松开：吞掉
            self.assertEqual(passed.call_count, 1)
            info.dwExtraInfo = G.MAGIC
            self.assertEqual(self.g._mouse_proc(0, 0x201, ptr), 0)     # 本程序自己的事件：放行
        self.g._depth = 0

    def test_click_right_after_a_swallowed_move_is_swallowed(self):
        # 用户的移动被吞掉后光标还停在本程序留下的位置，紧接着的点击会点错地方。
        from velo import inputguard as G
        info = G.MSLLHOOKSTRUCT()
        ptr = ctypes.cast(ctypes.pointer(info), ctypes.c_void_p).value
        with mock.patch.object(G.user32, "CallNextHookEx", return_value=0):
            self.g._depth, self.g._deadline = 1, time.monotonic() + 5
            self.assertEqual(self.g._mouse_proc(0, 0x200, ptr), 1)
            self.g._depth = 0
            self.g._grace = time.monotonic() + 5                      # release() 在吞过移动时设置
            self.assertEqual(self.g._mouse_proc(0, 0x201, ptr), 1)     # 宽限期内的按下：吞掉
            self.assertEqual(self.g._mouse_proc(0, 0x202, ptr), 1)     # 及其松开
            self.assertEqual(self.g._mouse_proc(0, 0x200, ptr), 0)     # 用户重新移动：放行，宽限结束
            self.assertEqual(self.g._mouse_proc(0, 0x201, ptr), 0)     # 之后的点击是有意的

    def test_disabled_guard_does_nothing(self):
        self.g.enabled = False
        self.assertFalse(self.g.acquire())
        self.g.release()
        self.assertIsNone(self.g._thread)


if __name__ == "__main__":
    unittest.main()
