"""1.4.1：弹窗关闭时的三处修复（已销毁句柄、关闭后静默读错、回读重试）。"""
import unittest
from unittest import mock

from velo import objects, window


class MonitorIndexTest(unittest.TestCase):
    def test_destroyed_window_raises_window_error(self):
        with mock.patch.object(window.win32api, "MonitorFromWindow", return_value=None):
            with self.assertRaises(window.win32gui.error):
                window._monitor_index(12345)

    def test_process_windows_skips_destroyed_window(self):
        def enum(cb, _):
            cb(1, None)
            cb(2, None)
        good = window.WinInfo(hwnd=1, title="a", process="p.exe", pid=7, cls="c", rect=(0, 0, 200, 100),
                              minimized=False, monitor=0, hung=False)

        def info(h):
            if h == 2:
                raise window.win32gui.error(1400, "MonitorFromWindow", "gone")
            return good
        with mock.patch.object(window.win32gui, "EnumWindows", side_effect=enum), \
                mock.patch.object(window.win32process, "GetWindowThreadProcessId", return_value=(1, 7)), \
                mock.patch.object(window.win32gui, "IsWindowVisible", return_value=True), \
                mock.patch.object(window, "_cloaked", return_value=False), \
                mock.patch.object(window.win32gui, "GetClassName", return_value="c"), \
                mock.patch.object(window, "input_indicator", return_value=False), \
                mock.patch.object(window, "info", side_effect=info):
            self.assertEqual([w.hwnd for w in window.process_windows(7)], [1])


class ReadbackRetryTest(unittest.TestCase):
    def test_readback_output_is_retried(self):
        ctx = objects.Ctx.__new__(objects.Ctx)
        ctx.retries = 2
        ctx.say = mock.Mock()
        src, inst = {"id": "in1", "name": "积分时间", "props": {}}, {"id": "S", "name": "光谱仪"}
        ctx.get = mock.Mock(return_value=(src, inst))
        calls = []

        def series(_ctx, o, i, source=None):
            calls.append(source)
            if len(calls) == 1:
                raise objects.ObjError("未匹配所在页面「主页」")
            return 100.0
            yield  # noqa: unreachable, makes this a generator

        out = {"id": "rb", "name": "积分时间 · 当前值", "props": {"回读来源": "in1"}}
        with mock.patch("velo.controls.series_steps", side_effect=series):
            gen = ctx.output_steps(out, inst)
            result = None
            try:
                while True:
                    next(gen)
            except StopIteration as stop:
                result = stop.value
        self.assertEqual(result, 100.0)
        self.assertEqual(calls, [src, src])
        ctx.say.assert_called_once()


class PopupSettleTest(unittest.TestCase):
    def test_popup_still_open_returns_without_error(self):
        # 按钮未关闭弹窗时不报错，最多等待 close_wait 秒后直接返回
        real = objects.Ctx.__new__(objects.Ctx)
        with mock.patch.object(window.win32gui, "IsWindow", return_value=True), \
                mock.patch.object(window.win32gui, "IsWindowVisible", return_value=True), \
                mock.patch.object(objects.inputq, "sleep"):
            self.assertIsNone(objects.Ctx._settle_after_popup(real, 5, {"id": "S"}, close_wait=0.01))


if __name__ == "__main__":
    unittest.main()
