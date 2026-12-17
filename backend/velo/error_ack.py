# SPDX-License-Identifier: GPL-3.0-only
"""报错确认只由执行线程调用。监控队列仅传递弹窗身份，不传可直接点击的坐标。"""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass

import cv2
import numpy as np
import win32gui

from . import capture, inputq, vision, window
from .errwatch import ErrWatch, popup_key
from .objects import ObjError, P


@dataclass(frozen=True)
class ErrorEvent:
    reason: str
    ref: str
    popup: tuple | None  # 主窗口图形、无响应、崩溃都没有可确认的弹窗


def _label(text):
    # 常见的按钮助记键写成“确定(&O)”或“&OK”。保留其它标点，禁止子串匹配。
    text = unicodedata.normalize("NFKC", text).casefold().strip()
    text = re.sub(r"\(\s*&?[a-z0-9]\s*\)$", "", text)
    return "".join(text.removeprefix("&").split())


def keywords(err):
    typ = P(err, "触发类型", "弹窗关键字")
    if typ not in ("弹窗关键字", "❌图标", "报错图形"):
        raise ObjError("只有弹窗类型的报错支持报错确认")
    if P(err, "自动点击") != "是":
        raise ObjError("请先在报错对象中开启「自动点击」")
    raw = P(err, "错误确认关键字")
    labels = {_label(v) for v in re.split("[,，]", raw)} if isinstance(raw, str) else set()
    labels.discard("")
    if not labels:
        raise ObjError("请填写「错误确认关键字」，例如“确定”或“取消”")
    if typ == "报错图形" and not (P(err, "报错图形") or P(err, "报错图形_label")):
        raise ObjError("缺少报错图形")
    return labels


def _client(hwnd):
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, width, height = win32gui.GetClientRect(hwnd)
    return left, top, width, height


def _button(watch, popup, img, labels):
    """在报错弹窗截图里用 OCR 找确认按钮，要求关键字只命中一处。返回 (文字, 点击点, 按钮区域)。"""
    left, top, width, height = popup["rect"]
    if img.shape[:2] != (height, width):
        raise ObjError("弹窗截图大小已改变")
    x0, y0, w0, h0 = _client(popup["hwnd"])
    regions = watch.regions(popup, img)
    # 小按钮原始分辨率下可能漏检。放大识别时仍使用原图坐标，并排除菜单遮挡。
    for attempt in range(2):
        hits = []
        for text, area, score in regions:
            if not area or _label(text) not in labels:
                continue
            x, y, w, h = area
            cx, cy = left + x + w // 2, top + y + h // 2
            if w > 0 and h > 0 and x0 <= cx < x0 + w0 and y0 <= cy < y0 + h0:
                hits.append((text, score, (cx, cy), (left + x, top + y, w, h)))
        if hits or attempt or max(width, height) > 1200:
            break
        overlay = watch.ctx.menu_state.frame_overlay(popup["hwnd"], popup["_menu_snapshot"], img)
        regions = [r for r in vision.ocr_boxes(img, upscale=2) if r[1] and not (overlay and overlay.covers(r[1]))]
    if not hits:
        raise ObjError("报错弹窗内未找到完整按钮文字「" + " / ".join(sorted(labels)) + "」")
    if len(hits) != 1:
        raise ObjError(f"错误确认关键字匹配到 {len(hits)} 处，请只保留要点击的按钮文字")
    text, score, point, area = hits[0]
    if not .80 <= score <= 1:
        raise ObjError(f"按钮「{text}」识别置信度过低")
    return text, point, area


def _check_control(hwnd, point):
    """原生控件可排除静态说明、输入框及禁用按钮。自绘界面仍按 OCR 坐标操作。"""
    child = win32gui.ChildWindowFromPointEx(hwnd, win32gui.ScreenToClient(hwnd, point), 1)
    if not child or not win32gui.IsWindowEnabled(hwnd) or not win32gui.IsWindowEnabled(child):
        raise ObjError("报错按钮不可用")
    if win32gui.GetClassName(child).lower() in ("static", "edit", "combobox", "listbox"):
        raise ObjError("错误确认关键字位于非按钮控件上")


@dataclass(frozen=True)
class _Target:
    main: window.WinInfo
    popup: dict
    text: str
    point: tuple
    box: tuple
    frame: np.ndarray

    @property
    def key(self):
        return popup_key(self.main, self.popup)

    def check_button(self, text, box):
        x, y, w, h = box
        if (_label(self.text) != _label(text) or not (x <= self.point[0] < x + w
                                                      and y <= self.point[1] < y + h)):
            raise ObjError("报错按钮已改变，已取消点击")

    def same_button_image(self, latest):
        x, y, w, h = self.box
        u, v = x - self.popup["rect"][0], y - self.popup["rect"][1]
        roi = (slice(v, v+h), slice(u, u+w))
        return (u >= 0 and v >= 0 and self.frame[roi].shape[:2] == (h, w)
                and vision.same_content(latest[roi], self.frame[roi]))


def _locate(watch, inst, err, labels, expected):
    inputq.check()
    ctx = watch.ctx
    ctx.require_action(inst)
    main = window.info(ctx.inst_hwnd(inst))
    hits = list(watch.matches(err, main, popup_only=True))
    if not hits:
        raise ObjError("未找到与报错对象匹配的弹窗")
    if len(hits) != 1:
        raise ObjError(f"匹配到 {len(hits)} 个报错弹窗，无法唯一确定点击目标")
    _, popup, img = hits[0]
    key = popup_key(main, popup)
    if expected is not None and key != expected:
        raise ObjError("原报错弹窗已关闭或被替换，已取消点击")
    text, point, area = _button(watch, popup, img, labels)
    ctx.check_target(inst, popup["hwnd"])
    if not watch._still_alert(main, popup, img):
        raise ObjError("识别期间弹窗已改变，已取消点击")
    return _Target(main, popup, text, point, area, img)


def acknowledge(ctx, err, inst, event=None):
    """点击报错弹窗上的确认按钮并等待弹窗关闭。点击前重新核对报错条件和按钮，最多点击一次。"""
    labels = keywords(err)
    if event is not None and (event.ref != err["id"] or event.popup is None):
        raise ObjError("只能确认本次监控触发的同一报错弹窗")
    watch = ErrWatch(ctx)
    expected = event.popup if event else None
    try:
        while True:
            ctx.action_checkpoint()
            target = _locate(watch, inst, err, labels, expected)
            if not ctx.action_checkpoint():
                break
            expected = target.key
        hwnd, text, point = target.popup["hwnd"], target.text, target.point

        def before_click():
            # 鼠标已移入。重新匹配报错条件和唯一按钮，保留原点击点，不追随移位的按钮。
            for attempt in range(2):
                current = _locate(watch, inst, err, labels, target.key)
                if current.popup["rect"] != target.popup["rect"]:
                    raise ObjError("报错弹窗位置已改变，已取消点击")
                target.check_button(current.text, current.box)
                # OCR 期间允许提示正文、标题栏和焦点边框重绘。只有像素完全未变才能跳过复核。
                latest = capture.print_window(hwnd)
                if latest is None or latest.shape != current.frame.shape or not latest.size or latest.max() < 10:
                    raise ObjError("无法复核报错按钮，已取消点击")
                ctx.menu_state.verify(hwnd, current.popup["_menu_snapshot"])
                if cv2.norm(latest, current.frame, cv2.NORM_INF) == 0:
                    break
                if not next(watch.match_frames(err, current.main, [(current.popup, latest)]), None):
                    raise ObjError("原报错条件已消失，已取消点击")
                label, _, box = _button(watch, current.popup, latest, labels)
                target.check_button(label, box)
                if current.same_button_image(latest):
                    break
                if attempt:
                    raise ObjError("报错按钮文字或位置不稳定，已取消点击")
                inputq.sleep(.12)
            ctx.check_target(inst, hwnd)
            if window.window_rect(hwnd) != target.popup["rect"]:
                raise ObjError("报错弹窗位置已改变，已取消点击")
            _check_control(hwnd, point)
            inputq.check()

        inputq.click(hwnd, *point, before_commit=before_click)
        deadline = time.monotonic() + 3
        while win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd):
            inputq.check()
            if time.monotonic() >= deadline:
                raise ObjError(f"已点击「{text}」，3 秒内未确认弹窗关闭，不会重复点击")
            inputq.sleep(.05)
        ctx.say("info", f"报错「{err['name']}」已点击「{text}」，弹窗已关闭")
    except (inputq.InputError, OSError, win32gui.error, capture.win32ui.error, ValueError,
            RuntimeError, cv2.error) as exc:
        raise ObjError(f"报错确认失败：{exc}") from exc
