# SPDX-License-Identifier: GPL-3.0-only
"""报错检测：判断一个报错对象当前是否成立。只截图和查询窗口，不动鼠标键盘。

触发类型（前端报错对象的「触发类型」）：
  弹窗关键字  仪器的弹窗里有文字包含任一关键字（大小写不敏感）
  ❌图标      仪器的弹窗里有红底白叉图标（内置颜色判断），或匹配用户追加的「自定义图标」
  报错图形    仪器主窗口或弹窗里匹配到用户截取的「报错图形」
  崩溃        仪器进程退出或主窗口消失
  无响应      主窗口持续“未响应”超过「无响应超时(秒)」
弹窗截图用 PrintWindow（不切前台）；仅在窗口、标题和全部像素均未变化时复用 OCR 结果。
"""
from __future__ import annotations

import time
from itertools import chain

import cv2
import numpy as np

from . import capture, vision, window
from .objects import P, WindowGone, ObjError, num
from .monitoring import check_sampling


def popup_key(main, popup):
    """排队期间允许移动窗口，执行时重新定位，禁止转向另一个弹窗。"""
    return (getattr(main, "hwnd", None), *(popup.get(k) for k in ("hwnd", "pid", "cls", "title", "owned")))


class ErrWatch:
    def __init__(self, ctx):
        self.ctx = ctx
        self.matched_popup = None
        self._popup_cache = {}  # (hwnd, 标题) → 上一帧和 OCR 区域
        self._hung_since: dict[str, float] = {}

    def _main(self, inst):
        """仪器主窗口；找不到返回 None（崩溃判断另做）。"""
        try:
            return window.info(self.ctx.inst_hwnd(inst))
        except Exception:
            return None

    def _popup_imgs(self, main):
        """逐个产出仪器当前的报错候选弹窗及其后台截图，已确认是菜单的窗口不算。"""
        failed = False
        # 同一 HWND 可能从菜单切换为报错框。取得本帧后才能决定是否排除。
        state = self.ctx.menu_state
        popups = window.alert_popups(main)
        visible = {(p["hwnd"], p["title"]) for p in popups}
        for key in self._popup_cache.keys() - visible:
            del self._popup_cache[key]
        for p in popups:
            check_sampling()
            snapshot = state.snapshot(p["hwnd"])
            try:
                img = capture.print_window(p["hwnd"])
                if img is None or not img.size or img.max() < 10 or window.info(p["hwnd"]).pid != main.pid:
                    failed = True
                    continue
            except (RuntimeError, OSError, window.win32gui.error, capture.win32ui.error, ValueError):
                failed = True
                continue
            check_sampling()
            if not state.is_panel(p["hwnd"], getattr(main, "hwnd", None), img,
                                  self.ctx.threshold, title=p["title"]):
                yield dict(p, _menu_snapshot=snapshot), img
        if failed:
            raise ObjError("无法取得可信的弹窗后台截图")

    def _still_alert(self, main, popup, image):
        """耗时的识别结束时，窗口可能已关闭、被替换，或已经确认属于菜单。"""
        check_sampling()
        keys = ("hwnd", "pid", "cls", "title", "owned", "rect")
        if not any(all(now.get(k) == popup.get(k) for k in keys) for now in window.alert_popups(main)):
            return False
        self.ctx.menu_state.verify(popup["hwnd"], popup["_menu_snapshot"])
        return not self.ctx.menu_state.is_panel(popup["hwnd"], getattr(main, "hwnd", None),
                                                image, self.ctx.threshold, title=popup["title"])

    def _template(self, err, field):
        """采用编辑器预览的选区，未裁剪的模板沿用原图。"""
        crop = self.ctx.img(err, field + "_label")
        return crop if crop is not None else self.ctx.img(err, field)

    def check(self, err: dict, inst: dict) -> str | None:
        """成立时返回说明文字，否则返回 None。"""
        self.matched_popup = None
        typ = P(err, "触发类型", "弹窗关键字")
        if typ == "崩溃":
            return self._crashed(inst)
        main = self._main(inst)
        if main is None:
            self._popup_cache.clear()
            return None
        if typ == "无响应":
            if main.hung:
                t0 = self._hung_since.setdefault(inst["id"], time.monotonic())
                lim = num(P(err, "无响应超时(秒)"), num(self.ctx.settings.get("hang_s"), 30))
                if time.monotonic() - t0 >= lim:
                    return f"仪器窗口“未响应”已超过 {lim:g} 秒"
            else:
                self._hung_since.pop(inst["id"], None)
            return None
        for message, popup, _ in self.matches(err, main):
            if popup is not None:
                self.matched_popup = popup_key(main, popup)
            return message
        return None

    def regions(self, p, img):
        overlay = self.ctx.menu_state.frame_overlay(p["hwnd"], p["_menu_snapshot"], img)
        key = (p["hwnd"], p["title"])
        cached = self._popup_cache.get(key)
        if (cached is None or img.shape != cached[0].shape or img.dtype != cached[0].dtype
                or cv2.norm(img, cached[0], cv2.NORM_INF) != 0):
            regions = vision.ocr_boxes(img)
            check_sampling()
            self._popup_cache[key] = (img.copy(), regions)
        else:
            regions = cached[1]
        if overlay is not None:
            regions = [entry for entry in regions if entry[1] and not overlay.covers(entry[1])]
        return regions

    def matches(self, err, main, *, popup_only=False):
        """监控取首个命中。报错确认遍历所有弹窗，先排除歧义再定位按钮。"""
        images = self._popup_imgs(main)
        if not popup_only and P(err, "触发类型") == "报错图形":
            snapshot = self.ctx.menu_state.snapshot(main.hwnd)
            images = chain([(None, capture.print_window(main.hwnd))], images)
        else:
            snapshot = None
        yield from self.match_frames(err, main, images, snapshot)

    def match_frames(self, err, main, images, snapshot=None):
        """同一套识别规则用于监控和按键前的新帧复核。"""
        typ = P(err, "触发类型", "弹窗关键字")
        if typ == "弹窗关键字":
            kws = [k.strip().lower() for k in str(P(err, "关键字") or self.ctx.settings.get("keywords") or "Error, Failure")
                   .replace("，", ",").split(",") if k.strip()]
            for p, img in images:
                regions = self.regions(p, img)
                recognized = " ".join(t for t, _, _ in regions)
                text = p["title"] + " " + recognized
                hit = next((k for k in kws if k in text.lower()), None)
                if getattr(self.ctx, "trace", None):
                    self.ctx.trace.frame = img
                    self.ctx.trace.row("弹窗标题", p["title"])
                    self.ctx.trace.row("识别文字", recognized)
                    if hit:
                        for label, area, _ in regions:
                            if hit in label.lower():
                                self.ctx.trace.mark(area, "fail", "关键字")
                if hit and self._still_alert(main, p, img):
                    yield f"弹窗「{p['title']}」含关键字 {hit}：{recognized[:80]}", p, img
            return
        if typ == "❌图标":
            icon = self._template(err, "自定义图标")
            for p, img in images:
                overlay = self.ctx.menu_state.frame_overlay(p["hwnd"], p["_menu_snapshot"], img)
                trace = getattr(self.ctx, "trace", None)
                if trace:
                    trace.frame = img
                if icon is not None:
                    score, area, _ = vision.match_multiscale(img, icon, self.ctx.threshold)
                    if area and score >= self.ctx.threshold and not (overlay and overlay.covers(area)):
                        if not self._still_alert(main, p, img):
                            continue
                        if trace:
                            trace.mark(area, "fail", "报错图标")
                        yield f"弹窗「{p['title']}」里有自定义报错图标", p, img
                        continue
                if red_x(img, trace, overlay) and self._still_alert(main, p, img):
                    yield f"弹窗「{p['title']}」里有红色 ❌ 图标", p, img
            return
        if typ == "报错图形":
            tpl = self._template(err, "报错图形")
            if tpl is None:
                return
            state = self.ctx.menu_state
            for popup, img in images:
                where = f"弹窗「{popup['title']}」" if popup else "主窗口"
                if img is None or not img.size:
                    continue
                handle = popup["hwnd"] if popup else main.hwnd
                ticket = popup["_menu_snapshot"] if popup else snapshot
                overlay = state.frame_overlay(handle, ticket, img)
                score, area, _ = vision.match_multiscale(img, tpl, self.ctx.threshold)
                trace = getattr(self.ctx, "trace", None)
                if trace:
                    trace.frame = img
                    trace.row(where, f"图形相似度 {score:.1%}")
                if area and score >= self.ctx.threshold and not (overlay and overlay.covers(area)):
                    state.verify(handle, ticket)
                    if popup and not self._still_alert(main, popup, img):
                        continue
                    if trace:
                        trace.mark(area, "fail", "报错图形")
                    yield f"{where}里出现报错图形", popup, img
            return

    def _crashed(self, inst) -> str | None:
        try:
            self.ctx.bound_process(inst)
        except WindowGone as exc:
            return str(exc)
        return None


def red_x(img: np.ndarray, trace=None, overlay=None) -> bool:
    """内置 ❌ 判断：找一块近似圆形的红色区域（16–64 像素），中间有白色笔画。Windows 的错误图标就是这种样子。"""
    b, g, r = cv2.split(img.astype(np.int16))
    red = ((r > 170) & (g < 90) & (b < 90)).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(red, 8)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not (16 <= w <= 64 and 16 <= h <= 64 and 0.75 <= w / h <= 1.33):
            continue
        if area < 0.45 * w * h or (overlay and overlay.covers((x,y,w,h))):
            continue
        # 只看中间 60% 的区域（在圆内，不含四角的背景）：要有白色笔画，其余大多是红色
        x0, y0, x1, y1 = x + w // 5, y + h // 5, x + w - w // 5, y + h - h // 5
        roi = img[y0:y1, x0:x1].astype(np.int16)
        white = ((roi[..., 0] > 200) & (roi[..., 1] > 200) & (roi[..., 2] > 200)).mean()
        redin = red[y0:y1, x0:x1].mean()
        if 0.08 <= white <= 0.6 and redin >= 0.3:
            if trace:
                trace.mark((x,y,w,h), "fail", "错误图标")
            return True
    return False
