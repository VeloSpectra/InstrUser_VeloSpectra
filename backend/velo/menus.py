# SPDX-License-Identifier: GPL-3.0-only
"""逐级重放菜单路径。中间步骤只能展开，最终动作永不自动重发。"""
from dataclasses import dataclass
import contextlib
import math
import time

import cv2
import numpy as np
import win32gui

from . import capture, inputq, vision, window
from .objects import CANCEL_LIMIT, CANCEL_WAIT, MenuOccluded, ObjError, P
from .vision import same_content


ACTIONS = ("单击", "悬停", "右键", "双击")


def picture(obj, field):
    value = P(obj, field)
    if not isinstance(value, str) or not value.startswith("data:image/"):
        raise ObjError(f"请先框选{field.split('_')[0]}")
    try:
        image = vision.decode_image(value)
    except (ValueError, IndexError, cv2.error) as exc:
        raise ObjError("菜单图片损坏，请重新标定") from exc
    if min(image.shape[:2]) < 3 or gray(image).std() < 2:
        raise ObjError("框选区域缺少可识别的文字或图案")
    return image


def timing(cmd):
    try:
        timeout = float(P(cmd, "单级展开超时(秒)", 3))
        stable = float(P(cmd, "展开稳定时间(ms)", 150)) / 1000
    except (ValueError, TypeError, OverflowError) as exc:
        raise ObjError("菜单时间设置无效") from exc
    if not (math.isfinite(stable) and stable >= 0 and math.isfinite(timeout)):
        raise ObjError("展开稳定时间和单级展开超时必须是非负有限数")
    # 至少需要两帧（每次间隔 40 ms），另给截图和匹配预留时间。
    minimum = max(.2, stable + .1)
    if timeout < minimum and not math.isclose(timeout, minimum, rel_tol=1e-12):
        raise ObjError(f"单级展开超时至少 {minimum:g} 秒（最低 0.2 秒，且比稳定时间多 100 ms）")
    return timeout, stable


def validate(cmd, capture_index=None):
    """检查菜单命令的入口和每一级标定是否完整。标定第 capture_index 级时只检查它之前的层级。"""
    timing(cmd)
    if P(cmd, "点击方式", "单击") not in ACTIONS:
        raise ObjError("菜单入口操作无效")
    picture(cmd, "按钮标签图_label")
    steps = cmd.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ObjError("请添加菜单路径")
    if capture_index is not None:
        if type(capture_index) is not int or not 0 <= capture_index < len(steps):
            raise ObjError("待标定层级无效")
        steps = steps[:capture_index]
    for i, step in enumerate(steps, 1):
        try:
            if not isinstance(step, dict) or not isinstance(step.get("props"), dict):
                raise ObjError("缺少标定数据")
            if step.get("action") not in ACTIONS or step.get("method") not in ("图像匹配", "区域 OCR"):
                raise ObjError("操作或识别方式无效")
            if capture_index is None and i == len(steps) and step["action"] == "悬停":
                raise ObjError("末级必须是执行命令的点击操作")
            if type(step.get("separate")) is not bool:
                raise ObjError("请展开并截取菜单")
            if not step["separate"]:
                picture(step, "菜单范围_label")
            picture(step, "菜单项_label")
            if step["method"] == "区域 OCR" and (not isinstance(step.get("text"), str) or not step["text"].strip()):
                raise ObjError("缺少 OCR 目标文字")
        except ObjError as exc:
            raise ObjError(f"第 {i} 级：{exc}") from exc


def gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def edges(img):
    return cv2.convertScaleAbs(cv2.Sobel(gray(img), cv2.CV_16S, 1, 0))


def crop(img, rect):
    x, y, w, h = rect
    if min(w, h) < 1 or min(x, y) < 0 or y+h > img.shape[0] or x+w > img.shape[1]:
        raise ObjError("菜单项未完全显示")
    return img[y:y+h, x:x+w]


def check_contrast(image, template):
    if gray(image).std() < max(3, gray(template).std() * .48):
        raise ObjError("菜单项对比度过低，可能已禁用")


def unique_match(image, template, threshold):
    """文字轮廓兼容高亮反色。不要在两个等价候选中猜测。"""
    h, w = template.shape[:2]
    if h > image.shape[0] or w > image.shape[1]:
        raise ObjError("菜单项超出当前菜单")
    a, b = edges(image), edges(template)
    raw = cv2.matchTemplate(gray(image), gray(template), cv2.TM_CCOEFF_NORMED)
    if w > 5 and b[:, 1:-1].std() >= 2:
        shape = cv2.matchTemplate(a[:, 1:-1], b[:, 1:-1], cv2.TM_CCOEFF_NORMED)
        raw = np.maximum(raw, shape)
    limit = max(.82, threshold)
    _, score, _, (x, y) = cv2.minMaxLoc(raw)
    if score < limit:
        raise ObjError(f"菜单图像未匹配（最高 {score:.1%}）")
    raw[max(0,y-h//2):y+h//2+1, max(0,x-w//2):x+w//2+1] = -1
    if raw.max() >= limit:
        raise ObjError("菜单中有多个相似目标，请扩大框选范围")
    rect = x, y, w, h
    check_contrast(crop(image, rect), template)
    return rect


def entry_rect(image, template, threshold):
    return unique_match(image, template, threshold)


def locate(step, image, threshold):
    tpl = picture(step, "菜单项_label")
    if step["method"] == "图像匹配":
        return unique_match(image, tpl, threshold)
    name = step["text"].strip()
    words = vision.ocr_boxes(image, 2.0)
    matches = [(r, score) for t, r, score in (vision.option_rows(words) if " " in name else words) if t.strip() == name]
    if len(matches) != 1 or matches[0][1] < .6:
        raise ObjError(f"OCR 未唯一确认「{name}」")
    rect = tuple(map(int, matches[0][0]))
    check_contrast(crop(image, rect), tpl)
    return rect


def stable_item(previous, current, step, threshold):
    """展开后只要求同一菜单项稳定。最终操作前仍用用户指定的方式唯一定位。"""
    if current.shape != previous.shape:
        return False
    if np.array_equal(current, previous):
        return True
    if current.ndim != 3 or not step:
        return False
    if same_content(current, previous):
        return True
    # 菜单其他行的读数可能持续变化。使用已标定项确认位置，不把另一项当成原目标。
    try:
        template = picture(step, "菜单项_label")
        rect = unique_match(previous, template, threshold)
        return (unique_match(current, template, threshold) == rect
                and same_content(crop(current, rect), crop(previous, rect)))
    except ObjError:
        return False


def nearby(rect, row):
    x, y, w, h = rect
    a, b, u, v = row
    gap = max(12, min(48, v))
    return x <= a+u+gap and x+w >= a-gap and y <= b+v+gap and y+h >= b-gap


def popup_candidates(before, after, row):
    return {h: stamp for h, stamp in after.items()
            if before.get(h) != stamp and nearby(stamp.rect, row)}


@dataclass(frozen=True)
class Opening:
    root: int
    old: dict
    row: tuple
    step: dict | None

    def accepts(self, handle, stamp):
        if self.step is not None:
            if not self.step["separate"]:
                return False
            cls = self.step.get("windowClass")
            if cls and cls != stamp.identity[2]:
                return False
        return (self.old.get(handle) != stamp and nearby(stamp.rect, self.row)
                and inputq.menu_valid(handle, self.root, stamp))

    def matches(self, handle, stamp, image, threshold):
        if not self.step or not self.accepts(handle, stamp):
            return False
        unique_match(image, picture(self.step, "菜单项_label"), threshold)
        return True


@dataclass(frozen=True)
class Overlay:
    before: np.ndarray
    areas: tuple
    opening: bool
    residual: tuple = ()

    def for_frame(self, img):
        if not self.residual:
            return self
        # 只屏蔽本帧仍能确认的残留菜单，后台采样线程不改写共享状态。
        areas = tuple(rect for rect, old in self.residual
                      if vision.clip(rect, img.shape) == rect and same_content(crop(img, rect), old))
        return Overlay(self.before, areas, False) if areas else None

    def covers(self, rect):
        if self.opening:
            return True
        x,y,w,h = rect
        return any(x < l+u and l < x+w and y < t+v and t < y+h for l,t,u,v in self.areas)


class MenuState:
    """只由执行线程更新。后台读取快照，不等待菜单，也不操作窗口。"""
    def __init__(self):
        self.windows = {}
        self.roots = {}
        self.references = {}
        self.revisions = {}
        self.overlays = {}
        self.opening = None
        self.blocked = set()

    def set_overlay(self, handle, overlay):
        if overlay is None:
            self.overlays.pop(handle, None)
        else:
            self.overlays[handle] = overlay
        self.revisions[handle] = self.revisions.get(handle, 0) + 1

    def snapshot(self, handle):
        return self.revisions.get(handle, 0), self.overlays.get(handle)

    def verify(self, handle, snapshot):
        revision, overlay = snapshot
        if self.revisions.get(handle, 0) != revision or self.overlays.get(handle) is not overlay:
            raise MenuOccluded("截图期间菜单状态改变，已丢弃本帧")

    def frame_overlay(self, handle, snapshot, image):
        self.verify(handle, snapshot)
        overlay = snapshot[1]
        return overlay.for_frame(image) if overlay is not None else None

    def is_panel(self, handle, root=None, image=None, threshold=None, *, title=None):
        stamp = self.windows.get(handle)
        if stamp is not None and inputq.menu_valid(handle, self.roots.get(handle, root), stamp):
            reference = self.references.get(handle)
            if reference is None:
                # 页面候选先排除已登记的窗口。报错采样有截图时，缺少参照图不能排除。
                return image is None
            old_title, original = reference
            if old_title is not None and title is not None and old_title != title:
                return False
            return image is None or same_content(image, original)
        # 展开后到首轮截图之间也可能发生采样。仅凭同进程或窗口类型不能屏蔽报警。
        opening = self.opening
        if not opening or handle == opening.root or image is None:
            return False
        stamp = inputq.popup_stamp(handle, opening.root)
        try:
            return bool(stamp and opening.matches(handle, stamp, image, threshold))
        except (ObjError, ValueError, cv2.error):
            return False


@dataclass
class Panel:
    handle: int
    bounds: tuple
    image: np.ndarray
    stamp: object = None
    # 内嵌菜单的展开前画面只用于确认变化和收起。
    previous: object = None


class Interrupted(Exception):
    pass


class PanelSession:
    """菜单命令与下拉输入共用的身份登记、收起验证和中断处理。"""
    def __init__(self, ctx, cmd, inst):
        self.ctx, self.cmd, self.inst = ctx, cmd, inst
        self.stack = []
        self.level = 0
        self.sent = False
        self.waiting = False
        self.dismissed = False
        self.initial_windows = None
        self.final_started = False
        self.confirmed = set()
        self.registered = set()
        self.opening = None
        self.hover_target = None
        self.overlay = None
        self.blocked = False

    def register(self, handle, stamp, image):
        self.registered.add(handle)
        try:
            title = win32gui.GetWindowText(handle)
        except win32gui.error:
            title = None
        self.ctx.menu_state.references[handle] = (title, image.copy())
        self.ctx.menu_state.roots[handle] = self.hwnd
        self.ctx.menu_windows[handle] = stamp
        if self.ctx.menu_state.opening is self.opening:
            self.ctx.menu_state.opening = None

    def release(self):
        state = self.ctx.menu_state
        if self.opening is not None and state.opening is self.opening:
            state.opening = None
        if not self.blocked:
            for handle in self.registered:
                state.windows.pop(handle, None)
                state.roots.pop(handle, None)
                state.references.pop(handle, None)
            self.registered.clear()
        if self.overlay is not None and state.overlays.get(self.hwnd) is self.overlay:
            # 未确认展开时没有可信的遮挡区域。保留输入禁令，但不能让整窗永久免检。
            residual = None
            if self.blocked:
                known = tuple(((p.bounds[0]-self.root[0], p.bounds[1]-self.root[1], *p.bounds[2:]), p.image)
                              for p in self.stack if not p.handle and id(p) in self.confirmed)
                if known:
                    residual = Overlay(self.overlay.before, tuple(r for r, _ in known), False, known)
            state.set_overlay(self.hwnd, residual)

    def block(self):
        self.blocked = True
        self.ctx.block_menu(self.inst, self.cmd.get("name", "下拉列表"))

    def confirm_closed(self):
        """末次点击可能已生效。只观察原菜单，绝不重发点击或向新窗口发 Esc。"""
        until = time.monotonic() + .45
        while True:
            inputq.check()
            self.ctx.check_target(self.inst, self.hwnd)
            if self.ctx.trace and hasattr(self.ctx.trace, "check"):
                self.ctx.trace.check()
            if self._panels_gone():
                return
            if time.monotonic() >= until:
                raise ObjError("末次点击已发送，无法确认菜单已收起，禁止重复操作")
            inputq.sleep(.03)

    def _panels_gone(self):
        """只读确认已展开的各级菜单都已消失。任何一级无法证明已收起就返回 False。"""
        frame = None
        for panel in reversed(self.stack):
            if panel.handle:
                # 窗口移动、内容变化或复用时仍不能证明原菜单已收起。
                if win32gui.IsWindow(panel.handle) and win32gui.IsWindowVisible(panel.handle):
                    return False
                continue
            if frame is None:
                frame, bounds, foreground = capture.grab_window(self.hwnd, activate=False)
                if bounds != self.root:
                    return False
                if not foreground:
                    frame = capture.print_window(self.hwnd)
                    if frame is None or not frame.size or frame.max() < 10:
                        return False
            x, y, w, h = panel.bounds
            current = crop(frame, (x-self.root[0], y-self.root[1], w, h))
            if same_content(current, panel.image):
                return False
            # 只在展开时确实改变过的像素上核对背景恢复，允许值框读数更新。
            changed = np.any(cv2.absdiff(panel.previous, panel.image) > 16, axis=2)
            remaining = np.any(cv2.absdiff(panel.previous, current) > 16, axis=2)
            if not changed.any() or remaining[changed].mean() > .35:
                return False
        return True

    def interrupt(self):
        try:
            closed = self.dismiss()
        except (ObjError, inputq.InputError, win32gui.error, OSError, RuntimeError, cv2.error):
            closed = False
        if not closed:
            self.block()
        self.release()
        self.ctx.menu_dispatch()
        if not closed:
            raise ObjError("中断后无法确认菜单已收起，禁止重复操作")

    def dismiss(self, *, verify_content=False):
        """只对能复核的菜单发送 Esc。菜单已整体关闭时不再按键。"""
        if self.sent or self.waiting or self.dismissed:
            return False
        self.dismissed = True
        while self.stack:
            inputq.check()
            self.ctx.check_target(self.inst, self.hwnd)
            if self.ctx.trace:
                self.ctx.trace.check()
            if window.window_rect(self.hwnd) != self.root:
                return False
            p = self.stack[-1]
            def open_now():
                if p.handle:
                    if inputq.menu_valid(p.handle, self.hwnd, p.stamp):
                        return True
                    if win32gui.IsWindow(p.handle) and win32gui.IsWindowVisible(p.handle):
                        raise ObjError("原菜单仍然可见但位置或身份改变，禁止重放")
                    return False
                if verify_content:
                    # 单层内嵌列表须确认展开前的背景已恢复，不能把其它内容当作收起。
                    return not self._panels_gone()
                image = capture.grab_region(*p.bounds)
                changed = np.any(cv2.absdiff(p.previous, p.image) > 16, axis=2)
                if not changed.any():
                    return False
                return np.mean(np.any(cv2.absdiff(p.previous, image) > 16, axis=2)[changed]) > .65
            if open_now():
                if id(p) not in self.confirmed:
                    return False
                if verify_content:
                    # 失败收尾时，原窗口可能已被复用为提示或报错，不能对它按 Esc。
                    if p.handle:
                        image, bounds, _ = capture.grab_window(p.handle, activate=False)
                        if bounds != p.bounds or not inputq.menu_valid(p.handle, self.hwnd, p.stamp):
                            return False
                    else:
                        frame, bounds, focused = capture.grab_window(self.hwnd, activate=False)
                        if not focused or bounds != self.root:
                            return False
                        x, y, w, h = p.bounds
                        image = crop(frame, (x-bounds[0], y-bounds[1], w, h))
                    if not same_content(image, p.image):
                        return False
                fg = win32gui.GetForegroundWindow()
                if fg != self.hwnd and not any(q.handle == fg and inputq.menu_valid(fg, self.hwnd, q.stamp)
                                                for q in self.stack):
                    return False
                inputq.keys(fg, "esc")
                until = time.monotonic()+.45
                while open_now() and time.monotonic() < until:
                    inputq.sleep(.03)
                if open_now():
                    return False
            self.stack.pop()
        if self.initial_windows is not None:
            current = inputq.visible_menus(self.hwnd)
            if any(self.initial_windows.get(h) != stamp for h, stamp in current.items()):
                return False
        return True


class Session(PanelSession):
    def __init__(self, ctx, cmd, inst):
        super().__init__(ctx, cmd, inst)
        self.timeout, self.stable = timing(cmd)

    def check(self, interrupt=True, *, hovering=False):
        inputq.check()
        if self.ctx.trace:
            self.ctx.trace.check()
        self.ctx.check_target(self.inst, self.hwnd)
        if window.window_rect(self.hwnd) != self.root:
            raise ObjError("仪器窗口移动或尺寸改变")
        allowed = {self.hwnd}
        for panel in self.stack:
            if panel.stamp:
                if not inputq.menu_valid(panel.handle, self.hwnd, panel.stamp):
                    raise ObjError("上级菜单已关闭或位置改变")
                allowed.add(panel.handle)
        fg = win32gui.GetForegroundWindow()
        if not self.waiting and fg not in allowed:
            if not hovering or not self.opening:
                raise ObjError("菜单失去焦点")
            candidates = popup_candidates(self.opening.old, inputq.visible_menus(self.hwnd), self.opening.row)
            if (len(candidates) != 1 or fg not in candidates or not self.opening.accepts(fg, candidates[fg])
                    or self.hover_target not in (None, (fg, candidates[fg]))):
                raise ObjError("悬停期间菜单失去焦点，未确认唯一子菜单")
            self.hover_target = (fg, candidates[fg])
        if interrupt and not self.waiting and getattr(self.ctx, "menu_pending", lambda: False)():
            raise Interrupted()

    def report(self, panel, rect, started, action):
        line = f"第 {self.level} 级 · {action} · {round((time.monotonic()-started)*1000)} ms"
        self.ctx.say("info", f"菜单「{self.cmd['name']}」{line}")
        if self.ctx.trace:
            self.ctx.trace.row("菜单路径", line, True)
            marked = panel.image.copy()
            x, y, w, h = rect
            cv2.rectangle(marked, (x,y), (x+w-1,y+h-1), (0,140,255), 2)
            from .diagnostics import thumbnail
            self.ctx.trace.data.setdefault("menus", []).append(dict(title=line, image=thumbnail(marked)))

    def perform(self, panel, rect, action, final=False):
        """对菜单项执行悬停或点击，返回屏幕坐标。动作提交前复核该项的位置和图像未变。"""
        x, y, w, h = rect
        left, top = panel.bounds[:2]
        point = (left+x+w//2, top+y+h//2)
        reference = crop(panel.image, rect)
        def guard():
            current = capture.grab_region(left+x, top+y, w, h)
            check_contrast(current, reference)
            if not np.array_equal(current, reference):
                # 悬停可能反色。只允许同一位置、同一轮廓。
                unique_match(current, reference, self.ctx.threshold)
        waypoint = None
        if len(self.stack) > 1:
            # 先沿上一行横移，避免经过相邻项。
            parent = self.stack[-2]
            px, py = inputq.win32api.GetCursorPos()
            l, t, pw, ph = parent.bounds
            if l <= px < l+pw and t <= py < t+ph and not l <= point[0] < l+pw:
                waypoint = (l+pw-3 if point[0] > px else l+2, py)
                if not inputq._click_target(win32gui.WindowFromPoint(waypoint), self.hwnd, parent.handle):
                    waypoint = None
        self.check()
        self.final_started = final
        dispatched = []
        try:
            inputq.menu_action(self.hwnd, point, action, panel.handle, guard, self.check, waypoint,
                               on_commit=lambda: dispatched.append(1))
        except BaseException:
            if final and not dispatched:
                self.final_started = False      # 末级点击没有发出，菜单确认收起后可以从入口重来
            raise
        self.sent = final
        return point

    def expand(self, parent, rect, action, step):
        """操作上一级的菜单项并等待下一级出现且稳定，返回新面板。step 为 None 表示正在标定这一级。"""
        x, y, w, h = rect
        l, t, pw, _ = parent.bounds
        point = (l+x+w//2, t+y+h//2)
        row = (l, t+y, pw, h) if self.stack else (l+x, t+y, w, h)
        old = inputq.visible_menus(self.hwnd)
        if self.initial_windows is None:
            self.initial_windows = old
        before, bounds, _ = capture.grab_window(self.hwnd, activate=False)
        self.opening = Opening(self.hwnd, old, row, step)
        self.hover_target = None
        self.ctx.menu_state.opening = self.opening
        if step and not step["separate"]:
            self.overlay = Overlay(self.overlay.before if self.overlay else before,
                                   self.overlay.areas if self.overlay else (), True)
            self.ctx.menu_state.set_overlay(self.hwnd, self.overlay)
        self.perform(parent, rect, action)
        self.waiting = True
        last = since = None
        deadline = time.monotonic() + self.timeout
        why = "菜单未展开"
        while time.monotonic() < deadline:
            inputq.sleep(.04)
            self.check(False)
            current = inputq.visible_menus(self.hwnd)
            candidates = popup_candidates(old, current, row)
            if self.hover_target and candidates.get(self.hover_target[0]) != self.hover_target[1]:
                raise ObjError("悬停后子菜单已关闭或身份改变")
            # 用户暂停时先等当前菜单可以确认，期间不发送下一次操作。
            pending = (getattr(self.ctx, "menu_pending", lambda: False)()
                       and not getattr(self.ctx, "menu_paused", lambda: False)())
            # 未确认菜单时不能盲发 Esc 或重放。若有稳定候选，先验证身份再交出执行权。
            if pending and not candidates and step and step["separate"]:
                raise Interrupted()
            if len(candidates) > 1:
                raise ObjError("有多个新窗口，不能唯一确认子菜单")
            fg = win32gui.GetForegroundWindow()
            if fg not in {self.hwnd, *candidates, *(p.handle for p in self.stack)}:
                raise ObjError("展开期间窗口失去焦点")
            if candidates:
                handle, stamp = next(iter(candidates.items()))
                if step and step.get("windowClass") and step["windowClass"] != stamp.identity[2]:
                    raise ObjError("弹窗类型与标定菜单不符")
                if step is not None and not step["separate"]:
                    raise ObjError("发现意外的独立菜单或弹窗，已停止")
                img, area, _ = capture.grab_window(handle, activate=False)
                if area != stamp.rect or not inputq.menu_valid(handle, self.hwnd, stamp):
                    if pending:
                        raise Interrupted()
                    last = None
                    continue
                panel = Panel(handle, area, img, stamp)
                # 已标定窗口类型和菜单项均已确认，稳定计时期间也不作为报错弹窗。
                if (step and step.get("windowClass") and handle not in self.ctx.menu_windows):
                    try:
                        unique_match(img, picture(step, "菜单项_label"), self.ctx.threshold)
                    except ObjError:
                        pass
                    else:
                        self.register(handle, stamp, img)
                compare = img
            elif step is None or not step["separate"]:
                img, area, _ = capture.grab_window(self.hwnd, activate=False)
                if area != bounds:
                    raise ObjError("菜单展开期间窗口移动")
                ox, oy = area[:2]
                if step is None:
                    # 标定时先返回原始画面，操作者在其中框选本级范围。
                    diff = cv2.absdiff(gray(img), gray(before))
                    ry = row[1]-oy
                    diff[max(0,ry-2):max(0,ry+h+2)] = 0
                    if cv2.countNonZero((diff > 16).astype(np.uint8)) < 64:
                        last = None
                        continue
                    panel = Panel(None, bounds, img, previous=before)
                    compare = diff
                else:
                    preview = picture(step, "菜单范围_label")
                    try:
                        found, _ = vision.locate_inline_menu(before, img, preview,
                            (row[0]-ox,row[1]-oy,row[2],h), (point[0]-ox,point[1]-oy),
                            preview.shape[:2][::-1], self.ctx.threshold, cascade=True)
                    except ValueError as exc:
                        if pending:
                            raise Interrupted() from exc
                        why, last = str(exc), None
                        continue
                    u,v,bw,bh = found
                    compare = crop(img,found)
                    panel = Panel(None, (ox+u,oy+v,bw,bh), compare, previous=crop(before,found))
            else:
                last = None
                continue
            key = (panel.handle, panel.bounds, panel.stamp)
            if last is None or last[0] != key or not stable_item(last[1], compare, step, self.ctx.threshold):
                if pending and last is not None:
                    raise Interrupted()
                last, since = (key, compare), time.monotonic()
                continue
            if (pending or time.monotonic()-since >= self.stable) and time.monotonic() < deadline:
                self.stack.append(panel)
                if step and not step["separate"]:
                    self.overlay = Overlay(self.overlay.before, self.overlay.areas + (found,), False)
                    self.ctx.menu_state.set_overlay(self.hwnd, self.overlay)
                self.waiting = False
                self.check(False)
                return panel
        raise ObjError(f"展开超时（{self.timeout:g} 秒），{why}")

    def execute(self, navigate, mode, capture_index):
        """从入口开始逐级展开菜单。按 mode 截取标定图（capture）、只定位末级（preview）或点击末级（run）。"""
        self.hwnd, action = self.ctx.command_target(self.cmd, self.inst, navigate)
        self.root = window.window_rect(self.hwnd)
        if self.ctx.trace:
            self.ctx.trace.before_send(self.hwnd)
        image, bounds, _ = capture.grab_window(self.hwnd, activate=False)
        rect = entry_rect(image, picture(self.cmd, "按钮标签图_label"), self.ctx.threshold)
        if (bounds[0]+rect[0]+rect[2]//2, bounds[1]+rect[1]+rect[3]//2) != action[:2]:
            raise ObjError("菜单入口位置改变")
        panel = Panel(None, bounds, image)
        how = action[2]
        steps = self.cmd["steps"]
        for index, step in enumerate(steps):
            self.level = index+1
            started = time.monotonic()
            saving = mode == "capture" and index == capture_index
            panel = self.expand(panel, rect, how, None if saving else step)
            if saving:
                if panel.handle:
                    self.confirmed.add(id(panel))
                return dict(image=vision.encode_image(panel.image), separate=bool(panel.handle),
                            windowClass=panel.stamp.identity[2] if panel.handle else "")
            # 只有已核实身份的菜单才可收起、交出执行权并从入口重放。
            # OCR 若尚未开始，先尝试用已标定的菜单项图像确认弹窗。
            if getattr(self.ctx, "menu_pending", lambda: False)():
                if not panel.handle or self.ctx.menu_windows.get(panel.handle) == panel.stamp:
                    self.confirmed.add(id(panel))
                elif step["method"] == "区域 OCR":
                    try:
                        unique_match(panel.image, picture(step, "菜单项_label"), self.ctx.threshold)
                    except ObjError:
                        pass
                    else:
                        self.confirmed.add(id(panel))
                if id(panel) in self.confirmed:
                    self.check()
            rect = locate(step, panel.image, self.ctx.threshold)
            self.confirmed.add(id(panel))
            if panel.handle:
                self.register(panel.handle, panel.stamp, panel.image)
            if panel.previous is not None and np.array_equal(crop(panel.image, rect), crop(panel.previous, rect)):
                raise ObjError("菜单项在展开前就存在，拒绝点击背景")
            self.check()
            how = step["action"]
            last = index+1 == len(steps)
            self.report(panel, rect, started, "仅定位" if last and mode == "preview" else how)
            if last and mode == "run":
                self.perform(panel, rect, how, final=True)
                self.confirm_closed()
                self.ctx.say("info", f"已发送菜单命令「{self.cmd['name']}」")
        return None


def manual_capture(ctx, cmd, inst, delay):
    """由用户展开并指向本级。只取图，不操作入口、菜单项或 Esc。"""
    page = ctx.page_of(cmd)
    hit = ctx.find_page(page, inst) if page else None
    if not hit or hit[0] != ctx.trace.expected[0]:
        raise ObjError("仪器页面已变化，请重新开始手动标定")
    hwnd = hit[0]
    ctx.check_target(inst, hwnd)
    root = window.window_rect(hwnd)
    old = inputq.visible_menus(hwnd)
    before, bounds, _ = capture.grab_window(hwnd, activate=False)
    ctx.trace.wait(delay)
    ctx.check_target(inst, hwnd)
    if bounds != root or window.window_rect(hwnd) != root:
        raise ObjError("标定期间仪器窗口已移动或改变尺寸")
    point = inputq.win32api.GetCursorPos()
    at = win32gui.WindowFromPoint(point)
    new = {h: s for h, s in inputq.visible_menus(hwnd).items() if old.get(h) != s}
    if win32gui.GetForegroundWindow() not in {hwnd, *new}:
        raise ObjError("仪器已失去焦点，请重新标定")
    matches = [h for h in new if inputq._click_target(at, hwnd, h)]
    if len(matches) == 1:
        handle = matches[0]
        stamp = new[handle]
        img, area, _ = capture.grab_window(handle, activate=False)
        if area != stamp.rect or not inputq.menu_valid(handle, hwnd, stamp):
            raise ObjError("截取时菜单已关闭或移动")
        cls = stamp.identity[2]
    elif not matches and inputq._click_target(at, hwnd, None):
        img, area, _ = capture.grab_window(hwnd, activate=False)
        if area != bounds or img.shape != before.shape or np.array_equal(img, before):
            raise ObjError("未确认窗口内画面变化，请展开目标菜单并将鼠标停在本级")
        cls = ""
    else:
        raise ObjError("请将鼠标停在目标仪器新展开的菜单上")
    ctx.trace.check()
    ctx.check_target(inst, hwnd)
    if win32gui.WindowFromPoint(point) != at or inputq.win32api.GetCursorPos() != point:
        raise ObjError("截取期间鼠标或目标窗口已变化")
    return dict(image=vision.encode_image(img), separate=bool(matches), windowClass=cls,
                warning="请确认截取的是本级菜单，标定后手动收起菜单。")


def gone_after_intrusion(ctx, session, hwnd, mark):
    """别的程序弹出窗口把菜单顶掉后，确认独立菜单窗口确实都不在了。

    只在期间确有别的程序的窗口出现、且末级点击没有发出时使用。窗口内嵌的菜单无法这样确认。
    """
    if session.sent or session.final_started or session.initial_windows is None or not hwnd:
        return False
    if not (hasattr(ctx, "intruders") and ctx.intruders(mark)):
        return False
    if any(not panel.handle for panel in session.stack):
        return False
    def gone():
        current = inputq.visible_menus(hwnd)
        return all(session.initial_windows.get(handle) == stamp for handle, stamp in current.items())

    errors = (ObjError, inputq.InputError, win32gui.error, capture.win32ui.error, OSError, RuntimeError, cv2.error)
    # 抢前台的窗口可能还没走。最多等约 3 秒，前台回到仪器后再复核。
    for wait in (.3, .5, .7, .7, .7):
        try:
            inputq.sleep(wait)
            if gone():
                return True
            if win32gui.GetForegroundWindow() != hwnd and not window.activate(hwnd):
                continue
            inputq.sleep(.3)
            if gone():
                return True
            # 第一次收尾时前台不在仪器上，没能复核。现在前台已回到仪器，按原有规则再复核一次：
            # 只有确认还是自己展开的那个菜单、内容没变，才对它按 Esc。
            session.dismissed = False
            if session.dismiss(verify_content=True) and gone():
                return True
        except inputq.Aborted:
            raise
        except errors:
            continue
    return False


def run(ctx, cmd, inst, navigate=True, *, mode="run", capture_index=None):
    """执行或测试一条菜单命令。被监控或暂停打断时收起菜单并从入口重来，失败时确认菜单是否已收起。"""
    if mode not in ("capture", "run", "preview") or (mode == "capture") != (capture_index is not None):
        raise ObjError("菜单操作请求无效")
    validate(cmd, capture_index)
    attempt = 0
    while True:
        mark = ctx.desktop_mark() if mode == "run" and hasattr(ctx, "desktop_mark") else None
        session = Session(ctx, cmd, inst)
        try:
            try:
                # 菜单展开期间用户点别处会把菜单关掉，执行时始终屏蔽用户输入，不受设置开关影响。
                with inputq.guarded(inputq.inputguard.OPEN_LIMIT, force=True) if mode == "run" else contextlib.nullcontext():
                    result = session.execute(navigate, mode, capture_index)
                if mode == "capture" and not result["separate"]:
                    # 未标定的内嵌选区尚不能证明点击后出现的是菜单，交还焦点，不盲发 Esc。
                    result["warning"] = "若菜单未随焦点切换收起，请在下次截取前手动关闭。"
                elif mode != "run" and not session.dismiss():
                    if mode == "capture":
                        result["warning"] = "请确认菜单已收起后再进行下一次标定"
                    else:
                        raise ObjError("已定位末级，无法确认菜单收起，请手动关闭")
                return result
            except Interrupted:
                session.interrupt()
                ctx.say("info", "监控或暂停结束，重新定位菜单入口")
        except (ObjError, inputq.InputError, win32gui.error, capture.win32ui.error, OSError, RuntimeError,
                ValueError, cv2.error) as exc:
            closed = mode == "run" and not session.blocked and session.initial_windows is None   # 菜单从未展开
            if mode == "run" and not session.blocked and session.initial_windows is not None:
                try:
                    closed = not session.final_started and session.dismiss()
                except (ObjError, inputq.InputError, win32gui.error, OSError, RuntimeError, cv2.error):
                    closed = False
                if not closed and all(step.get("separate") for step in cmd.get("steps") or [{}]) \
                        and gone_after_intrusion(ctx, session, getattr(session, "hwnd", 0), mark):
                    closed = True
                if not closed:
                    session.block()
            retries = max(0, int(getattr(ctx, "retries", 0)))
            new = ctx.intruders(mark) if closed and mark is not None and attempt < retries else []
            if closed and not session.final_started and (isinstance(exc, inputq.InputError) or new) and attempt < retries:
                # 键鼠被打断或被新窗口顶掉，末级点击没有发出，菜单已确认收起：等鼠标静止后从入口重来。
                attempt += 1
                ctx.say("warn", f"菜单「{cmd['name']}」{'出现新窗口「' + new[0] + '」，' if new else ''}{exc}，等鼠标静止后重试（第 {attempt} 次）")
                inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)
                continue
            elif mode != "run" and not session.waiting and session.stack and not session.dismissed:
                try:
                    session.dismiss()
                except (ObjError, inputq.InputError, win32gui.error, OSError, RuntimeError):
                    pass
            pos = f"第 {session.level} 级" if session.level else "入口"
            raise ObjError(f"菜单「{cmd['name']}」{pos}：{exc}") from exc
        finally:
            session.release()
