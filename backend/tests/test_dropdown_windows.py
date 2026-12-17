"""独立运行的 Windows 下拉追踪测试。只向本测试进程的窗口发送消息，不移动系统鼠标。"""
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import win32api as api
import win32con as con
import win32gui as gui
from PIL import Image, ImageDraw, ImageFont, ImageWin
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from velo.dpi import set_dpi_aware
from velo import capture, controls, inputq, objects, vision, window

VALUES = ("123", "456", "789")
POSITIONS = ((210, 236), (210, 80), (106, 135), (286, 176), (210, 116), (210, 196))
W, H, ROW = 154, 120, 40
BOX = (220, 200, 118, 36)
TRIGGER = (350, 218)


class DropdownPanel:
    def __init__(self):
        self.font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 22)
        self.active = 0
        self.opened = False
        self.popup = self.main = None
        self.separate = False
        self.pos = POSITIONS[0]
        wc = gui.WNDCLASS()
        wc.lpszClassName = "InstrUser_VeloSpectraDropdownTest"
        wc.lpfnWndProc = self.proc
        self.instance = wc.hInstance = api.GetModuleHandle(None)
        self.atom = gui.RegisterClass(wc)
        self.main = self.create(250, 155, 560, 450, 0)
        self.x, self.y = gui.ClientToScreen(self.main, (0, 0))

    def create(self, x, y, w, h, owner):
        return gui.CreateWindowEx(con.WS_EX_TOOLWINDOW | con.WS_EX_NOACTIVATE,
                                  self.atom, "InstrUser_VeloSpectra dropdown test", con.WS_POPUP,
                                  x, y, w, h, owner, 0, self.instance, None)

    def refresh(self):
        h = self.popup or self.main
        gui.ShowWindow(h, con.SW_SHOWNOACTIVATE)
        gui.InvalidateRect(h, None, True)
        gui.UpdateWindow(h)
        gui.PumpWaitingMessages()

    def close_list(self):
        self.opened = False
        if self.popup:
            gui.DestroyWindow(self.popup)
            self.popup = None
        self.refresh()

    def paint(self, h, dc):
        menu = Image.new("RGB", (W, H), "white")
        pen = ImageDraw.Draw(menu)
        for i, value in enumerate(VALUES):
            if i == self.active:
                pen.rectangle((0, ROW*i, W-1, ROW*(i+1)-1), "#1265bf")
            pen.text((20, ROW*i+6), value, "white" if i == self.active else "black", self.font)
        if h == self.main:
            image = Image.new("RGB", (560, 450), "#e9e9e9")
            pen = ImageDraw.Draw(image)
            pen.text((130, 204), "Mode", "black", self.font)
            pen.rectangle((220, 200, 365, 235), "white", "gray")
            pen.text((235, 204), VALUES[self.active], "black", self.font)
            pen.polygon([(342, 214), (358, 214), (350, 222)], "black")
            if self.opened and not self.separate:
                image.paste(menu, self.pos)
        else:
            image = menu
        ImageWin.Dib(image).draw(dc, (0, 0, *image.size))

    def proc(self, h, msg, w, l):
        if msg == con.WM_PAINT:
            dc, info = gui.BeginPaint(h)
            try:
                self.paint(h, dc)
            finally:
                gui.EndPaint(h, info)
            return 0
        if msg in (0x317, 0x318):  # WM_PRINT / WM_PRINTCLIENT
            self.paint(h, w)
            return 0
        if msg == con.WM_LBUTTONUP:
            x, y = l & 65535, (l >> 16) & 65535
            if not self.opened and h == self.main and 338 <= x < 366 and 200 <= y < 236:
                self.opened = True
                if self.separate:
                    self.popup = self.create(self.x+self.pos[0], self.y+self.pos[1], W, H, h)
                self.refresh()
            elif self.opened and h == (self.popup or self.main):
                if not self.popup:
                    x, y = x-self.pos[0], y-self.pos[1]
                if 0 <= x < W and 0 <= y < H:
                    self.active = y // ROW
                    self.close_list()
            return 0
        return gui.DefWindowProc(h, msg, w, l)

    def capture_region(self, *rect):
        for h in (self.main, self.popup):
            if h and window.window_rect(h) == rect:
                return capture.print_window(h)
        raise AssertionError(("unexpected capture", rect))

    def send(self, *events):
        # 仍然通过 Win32 命中测试。禁止给其他窗口发消息或向桌面注入输入。
        hit = gui.WindowFromPoint(self.cursor)
        if not hit or hit not in (self.main, self.popup):
            raise AssertionError(("unexpected window", hit))
        x, y = gui.ScreenToClient(hit, self.cursor)
        self.clicks.append(self.cursor)
        for event in events:
            msg = {2: con.WM_LBUTTONDOWN, 4: con.WM_LBUTTONUP}[event.u.mi.dwFlags]
            gui.SendMessage(hit, msg, int(msg == con.WM_LBUTTONDOWN), x | (y << 16))
        gui.PumpWaitingMessages()

    def exercise(self, separate):
        self.separate = separate
        self.pos = POSITIONS[0]
        self.active = 0
        self.clicks = []
        self.refresh()
        bx, by, bw, bh = BOX
        box = (bx+self.x, by+self.y, bw, bh)
        trigger = (TRIGGER[0]+self.x, TRIGGER[1]+self.y)
        # 每种方式只标定一次，后续更换高亮行和实际展开位置。
        label = vision.encode_image(capture.print_window(self.main)[200:236, 125:200])
        offset = dict(dx=bx-125, dy=by-200, w=bw, h=bh)

        def open_during_calibration():
            # 倒计时结束前模拟用户展开，给首次绘制留出时间。
            inputq.click(self.main, *trigger)
            inputq.sleep(0.25)
            gui.PumpWaitingMessages()
            return False

        image, bounds, menu, anchor = capture.delayed_menu(
            self.main, 0, open_during_calibration, label, offset)
        assert self.opened and bool(menu) == separate and menu == self.popup
        assert (bounds[0]+anchor[0], bounds[1]+anchor[1], *anchor[2:]) == box
        x, y = self.pos
        u, v = self.x+x-bounds[0], self.y+y-bounds[1]
        preview = image[v:v+H, u:u+W]
        assert preview.std() > 0, '标定图为空'
        rule = dict(dx=u-anchor[0], dy=v-anchor[1], w=W, h=H,
                    refW=anchor[2], refH=anchor[3], separate=bool(menu))
        if menu:
            rule.update(menuX=u, menuY=v, menuW=bounds[2], menuH=bounds[3])
        self.close_list()
        pid, _, _, created = window.identity(self.main)
        for i, self.pos in enumerate(POSITIONS * 2):
            use_template = i >= len(POSITIONS)
            target = 1 + i % 2 if use_template else (i + 1) % len(VALUES)
            assert target != self.active
            value = VALUES[target]
            props = {"列表预览图": vision.encode_image(preview), "展开列表范围": rule}
            mode = "OCR"
            if use_template:
                mode = "选项图"
                # 从标定时的非高亮行截图选择，覆盖高亮行换位情形。
                tile = preview[target*ROW+3:(target+1)*ROW-3, 13:70]
                props["选项图_"+value+"_label"] = vision.encode_image(tile)
            obj = dict(id="test-menu", props=props)
            ctx = objects.Ctx({})
            trace = {}
            ctx.trace = SimpleNamespace(row=lambda k, v, *args: trace.update({k:v}))
            # 测试面板在本进程，直接提供绑定信息，保留生产代码的 HWND 归属校验。
            ctx.bound_process = lambda inst: (pid, created)
            self.clicks.clear()
            controls.dropdown(ctx, obj, {}, self.main, trigger, value, box)
            assert trace["列表定位"].startswith("独立菜单窗口" if separate else "页面图像匹配"), trace
            dx, dy = self.pos[0]-x, self.pos[1]-y
            assert trace["列表位移"] == f"X {dx:+d} px，Y {dy:+d} px", trace
            assert len(self.clicks) == 2 and self.clicks[0] == trigger
            assert not self.opened and self.active == target, (value, self.active)
            frame = capture.print_window(self.main)
            assert np.array_equal(frame[by:by+bh, bx:bx+bw], self.expected[value])
            print(trace["列表定位"], trace["列表位移"], mode, value, "PASS")

    def run(self):
        try:
            self.refresh()
            inputq.sleep(0.25)
            self.expected = {}
            for i, value in enumerate(VALUES):
                self.active = i
                self.refresh()
                self.expected[value] = capture.print_window(self.main)[200:236, 220:338]
            assert all(im.std() > 0 for im in self.expected.values())
            assert len({im.tobytes() for im in self.expected.values()}) == len(VALUES)
            with ExitStack() as stack:
                for obj, key, fn in (
                    (api, "SetCursorPos", lambda p: setattr(self, "cursor", p)),
                    (api, "GetCursorPos", lambda: self.cursor),
                    (inputq, "_send", self.send),
                    (gui, "GetForegroundWindow", lambda: self.main),
                    (window, "activate", lambda h: h == self.main),
                    (capture, "grab_region", self.capture_region),
                ):
                    stack.enter_context(patch.object(obj, key, fn))
                for separate in (True, False):
                    self.exercise(separate)
        finally:
            gui.DestroyWindow(self.main)
            gui.UnregisterClass(self.atom, self.instance)


if __name__ == "__main__":
    set_dpi_aware()
    DropdownPanel().run()
