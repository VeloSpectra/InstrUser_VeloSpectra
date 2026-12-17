"""1.2.20 六查 01–07 回归。
只运行合成画面和流程事件，不向桌面发送输入。
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import test_menu_commands
import test_objects_phase2
from test_1219 import flow, nodes, node, started
from velo import inputq, menus, objects, controls, vision, capture, window, errwatch

def desktop():
    t = test_menu_commands.MenuDesktop()
    t.setUp()
    return t

def stuck():
    t = desktop()
    try:

        def send(*e):
            if t.depth == 2:
                t.actions.append('final; menu still visible')
            else:
                t.send(*e)
        with patch.object(inputq, '_send', send):
            with t.assertRaisesRegex(objects.ObjError, '末次点击已发送'):
                t.go()
        with t.assertRaisesRegex(objects.ObjError, '禁止键鼠'):
            t.ctx.require_action(t.inst)
        assert t.depth == 2 and t.actions == ['open', 'hover', 'final; menu still visible']
    finally:
        t.doCleanups()

def moving():
    t = test_objects_phase2.ObjectTests()
    t.setUp()
    try:
        after = t.menu_setup()
        after[30:80, 40:141] = 245
        b = (100, 200, 160, 120)
        shown = ['10']
        sends = []

        def cursor(p):
            pos[0] = p
            if p != (190, 216):
                shown[0] = '100'
                after[30:50, 40:141] = 100
        pos = [()]

        def send(*_):
            sends.append((pos[0], shown[0]))
        t.click.side_effect = test_objects_phase2.real_click
        with patch.object(inputq, 'visible_menus', return_value={}), patch.object(vision, 'ocr_boxes', return_value=[('10', (1, 2, 20, 10), 0.95)]), patch.object(capture, 'grab_window', side_effect=lambda *a, **k: (after.copy(), b, True)), patch.object(inputq, '_send', send), patch.object(inputq, '_ensure_front'), patch.object(inputq, '_click_target', return_value=True), patch.object(window.win32gui, 'GetForegroundWindow', return_value=3), patch.object(window.win32gui, 'WindowFromPoint', return_value=3), patch.object(inputq.win32api, 'GetCursorPos', lambda: pos[0]), patch.object(inputq.win32api, 'SetCursorPos', cursor):
            with t.assertRaisesRegex(objects.ObjError, '鼠标移入后下拉列表内容发生变化'):
                controls.dropdown(t.ctx, t.o, t.i, 3, (190, 216), '10', (140, 205, 101, 22))
            assert shown == ['100'] and sends == [((190,216), '10')], sends
    finally:
        t.doCleanups()

def masked():
    t = test_objects_phase2.ObjectTests()
    t.setUp()
    try:
        t.o['props']['框位置_offset'] = dict(dx=32, dy=0, w=101, h=22)
        img = t.image.copy()
        img[5:27, 40:141] = 222
        t.ctx.menu_state.overlays[3] = menus.Overlay(t.image, ((40, 5, 101, 22),), False)
        reader = t.ctx.monitor_copy()
        reader.grab.return_value = (img, (100, 200))
        locate = vision.locate

        def finished(*a, **kw):
            result = locate(*a, **kw)
            t.ctx.menu_state.overlays.clear()
            return result
        with patch.object(vision, 'locate', finished):
            with t.assertRaises(objects.MenuOccluded):
                controls.locate(reader, t.o, t.i, False)
        # 连续两次切换前后都是 None，仍须按版本号丢弃该帧。
        def switch(*a, **kw):
            t.ctx.menu_state.set_overlay(3, menus.Overlay(t.image, (), True))
            t.ctx.menu_state.set_overlay(3, None)
            return locate(*a, **kw)
        with patch.object(vision, 'locate', switch), t.assertRaises(objects.MenuOccluded):
            controls.locate(reader, t.o, t.i, False)
        reader.grab.return_value = (t.image, (100, 200))
        assert controls.locate(reader, t.o, t.i, False)[4].shape == (22, 101, 3)
    finally:
        t.doCleanups()

def false_lock():
    t = desktop()
    try:
        t.inline = True
        t.cmd['steps'][0].update(separate=False, props={'菜单范围_label': vision.encode_image(t.a), '菜单项_label': t.cmd['steps'][0]['props']['菜单项_label']})
        t.ctx.menu_pending = lambda: t.depth == 1
        t.ctx.menu_dispatch = lambda: None
        with patch.object(vision, 'locate_inline_menu', side_effect=ValueError('not yet')):
            with t.assertRaisesRegex(objects.ObjError, '禁止重复'):
                t.go()
        t.depth = 0
        watch = errwatch.ErrWatch(t.ctx.monitor_copy())
        main = SimpleNamespace(hwnd=1, pid=5)
        err = {'id': 'error', 'props': {'触发类型': '报错图形', '报错图形': vision.encode_image(t.a)}}
        img = t.home.copy()
        img[320:410, 450:618] = t.a
        with patch.object(watch, '_main', return_value=main), patch.object(window, 'popups', return_value=[]), patch.object(capture, 'print_window', return_value=img):
            assert watch.check(err, t.inst)
            with t.assertRaisesRegex(objects.ObjError, '禁止键鼠'):
                t.ctx.require_action(t.inst)
            # 另测曾经定位成功的残留菜单，遮挡区域在人工收起后也应恢复识别。
            rect = (450,320,168,90)
            t.ctx.menu_state.set_overlay(1, menus.Overlay(t.home,(rect,),False,((rect,t.b),)))
            assert watch.check(err, t.inst)
            t.ctx.menu_state.set_overlay(1, menus.Overlay(t.home,(rect,),False,((rect,t.a),)))
            assert watch.check(err, t.inst) is None
    finally:
        t.doCleanups()

def mixed():
    cfg = flow(0)
    ns = nodes(cfg)
    ns['5']['data']['cond'] = {'logic': '且', 'items': [dict(ref='o', cmp='=', value='1'), dict(ref='r', cmp='=', value='52')]}
    ns['3'] = node('reg_set', 4, ref='r', src='固定值', value='52', errmon='errorFlow')
    e = started(cfg)
    ready = threading.Event()
    release = threading.Event()
    log = []

    def sample(*_):
        ready.set()
        assert release.wait(2)
        log.append(('sample', e.regs['r']))
        return 1
    execute = e._exec

    def action(k, *args):
        if k == '2':
            assert ready.wait(1)
        res = execute(k, *args)
        log.append((k, e.regs['r']))
        if k == '3':
            release.set()
            with e._hub.cv:
                assert e._hub.cv.wait_for(lambda: not e._hub.jobs or e._hub.requests, timeout=2)
        return res
    with patch.object(controls, 'read_once', sample), patch.object(e, '_exec', action):
        e._run_chain('1')
    assert log.count(('sample', 52.0)) == 2, log
    assert log.index(('sample', 52.0)) > log.index(('3', 52.0)), log
    assert e.regs['r'] == 52 and not e.mons[0]['count'], log
    assert not any(k == '6' for k, _ in log), log

def reused():
    t = desktop()
    try:
        t.depth = 1
        t.ctx.menu_windows[2] = t.stamps[2]
        t.ctx.menu_state.roots[2] = 1
        watch = errwatch.ErrWatch(t.ctx.monitor_copy())
        main = SimpleNamespace(hwnd=1, pid=5)
        err = dict(id='err', props={'触发类型': '弹窗关键字', '关键字': 'Error'})
        pop = dict(hwnd=2, title='Settings')
        state = t.ctx.menu_state
        state.references[2] = (pop['title'], t.a.copy())
        with patch.object(watch, '_main', return_value=main), patch.object(window, 'popups', return_value=[pop]), \
             patch.object(window, 'info', return_value=main), patch.object(capture, 'print_window', return_value=t.a) as grab, \
             patch.object(vision, 'ocr_boxes', return_value=[('Error 5001', (0, 0, 110, 27), 0.99)]) as ocr:
            assert watch.check(err, t.inst) is None
            grab.return_value = 255 - t.a
            assert watch.check(err, t.inst) is None
            ocr.assert_not_called()
            grab.return_value = t.b
            assert '5001' in watch.check(err, t.inst)
            pop['title'] = 'Error 5001'
            grab.return_value = t.a
            assert '5001' in watch.check(err, t.inst)
            state.references.clear()
            assert '5001' in watch.check(err, t.inst)
    finally:
        t.doCleanups()
def indicator():
    with patch.object(window.win32gui, 'GetWindow', return_value=0) as owner, \
         patch.object(window.win32gui, 'GetWindowText', return_value='') as title:
        for cls in ('UAC_InputIndicatorOverlayWnd', 'UAC Input Indicator'):
            assert window.input_indicator(2, cls)
            owner.return_value = 1
            assert not window.input_indicator(2, cls)
            owner.return_value = 0
            title.return_value = 'Error 5001'
            assert not window.input_indicator(2, cls)
            title.return_value = ''
        assert not window.input_indicator(2, 'InstrumentPopup')


class MenuAndMonitorRegression(unittest.TestCase):
    def setUp(self):
        if not __debug__:
            self.fail("回归测试必须启用断言")

    def test_dropdown_option_moves(self):
        moving()

    def test_menu_stays_open(self):
        stuck()

    def test_occluded_read(self):
        masked()

    def test_error_after_manual_close(self):
        false_lock()

    def test_monitor_sampling_boundary(self):
        mixed()

    def test_reused_menu_window(self):
        reused()

    def test_input_indicator(self):
        indicator()


if __name__ == "__main__":
    unittest.main()
