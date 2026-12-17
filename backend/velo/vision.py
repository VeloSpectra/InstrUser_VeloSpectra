# SPDX-License-Identifier: GPL-3.0-only
"""识别：模板匹配、标签→值框定位、OCR 读数。

所有矩形都是 (x, y, w, h)，相对仪器窗口左上角，单位为物理像素。
"""
from __future__ import annotations

import base64
import math
import re
import threading
import queue
from contextlib import contextmanager

from .monitoring import sampling, check_sampling

import cv2
import numpy as np

DEFAULT_THRESHOLD = 0.80

# ---------------------------------------------------------------- 图片编解码

def decode_image(data: str | bytes) -> np.ndarray:
    """dataURL / base64 / 原始字节 → BGR 图像。"""
    if isinstance(data, str):
        if data.startswith("data:"):
            data = data.split(",", 1)[1]
        data = base64.b64decode(data)
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解码图片")
    return img


def png_bytes(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("无法编码图片")
    return buf.tobytes()


def encode_image(img: np.ndarray, fmt: str = ".png", quality: int = 85) -> str:
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if fmt == ".jpg" else []
    ok, buf = cv2.imencode(fmt, img, params)
    if not ok:
        raise ValueError("无法编码图片")
    mime = "image/jpeg" if fmt == ".jpg" else "image/png"
    return f"data:{mime};base64," + base64.b64encode(buf.tobytes()).decode()


def thumbnail(img: np.ndarray, width: int = 240) -> str:
    h, w = img.shape[:2]
    if w > width:
        img = cv2.resize(img, (width, max(1, round(h * width / w))), interpolation=cv2.INTER_AREA)
    return encode_image(img, ".jpg", 80)

# ---------------------------------------------------------------- 模板匹配

def same_page_rendering(current, original):
    """未标定标签时只放行轻微色差和孤立噪点。小块文字或图案改变也不能被整页平均值掩盖。"""
    if current.shape != original.shape or current.dtype != original.dtype:
        return False
    if min(current.shape[:2]) < 16 or current.ndim != 3:
        return False
    delta = cv2.absdiff(current, original)
    if max(cv2.mean(delta)[:3]) > 3:
        return False
    # 不允许空白页、纯色闪屏通过近似匹配。
    if cv2.meanStdDev(original)[1].max() < 8:
        return False
    changed = cv2.inRange(delta, (0, 0, 0), (12, 12, 12)) == 0
    count = int(changed.sum())
    if not count:
        return True
    if count > max(2, changed.size // 1000):
        return False
    # 8×8 滑动窗口中最多两个异常点，跨分块边界的字形变化也会被识别。
    spread = cv2.boxFilter(changed.astype(np.uint8), -1, (8, 8), normalize=False,
                           borderType=cv2.BORDER_CONSTANT)
    return bool(spread.max() <= 2)


def same_content(current, original):
    """对比同位置文字和图案。逐行归一化横向梯度，容许整行反色，不容许增删字符。"""
    if current.shape != original.shape:
        return False
    if np.array_equal(current, original):
        return True
    def strokes(img):
        lum = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        delta = np.abs(np.diff(lum, axis=1))
        if delta.shape[1] > 8:
            delta = delta[:, 3:-3]  # 忽略列表左右边框
        maximum = delta.max(axis=1, keepdims=True)
        return delta > np.maximum(14, maximum * .24)
    if min(original.shape[:2]) < 3:
        return False
    a, b = strokes(current), strokes(original)
    if not b.any():
        return False
    # 每个小区块单独限制差异，长列表也不能掩盖一行内新增的数字。
    def blocks(mask):
        return np.add.reduceat(np.add.reduceat(mask.astype(np.int32),
            np.arange(0, mask.shape[0], 16), axis=0), np.arange(0, mask.shape[1], 16), axis=1)
    return bool(np.all(blocks(a ^ b) <= np.maximum(2, blocks(a | b) * .20)))


def exact_patch(screen, tpl, ref):
    """只用本帧验证标定位置。缺少坐标、越界或有任一像素变化均回到全图定位。"""
    if not isinstance(ref, dict) or tpl is None:
        return None
    x, y = ref.get("x"), ref.get("y")
    if type(x) is not int or type(y) is not int or min(x, y) < 0:
        return None
    h, w = tpl.shape[:2]
    if not w or not h or not np.array_equal(screen[y:y+h, x:x+w], tpl):
        return None
    return x, y, w, h


def framed_patch(screen, tpl, rect):
    """同一位置只多出或少了一圈细线（键盘焦点框、默认按钮边框）时仍是原按钮，其余像素必须与模板一致。"""
    x, y, w, h = rect
    if min(x, y) < 0 or min(w, h) < 8 or tpl.shape[:2] != (h, w):
        return False
    current = screen[y:y+h, x:x+w]
    if current.shape != tpl.shape:
        return False
    changed = cv2.absdiff(current, tpl).max(axis=2) > 12
    if not changed.any():
        return True
    ys, xs = np.nonzero(changed)
    l, r, t, b = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    if r - l < w * .5 or b - t < h * .5:
        return False
    frame = np.zeros_like(changed)
    frame[t:t+2, l:r+1] = frame[max(t, b-1):b+1, l:r+1] = True
    frame[t:b+1, l:l+2] = frame[t:b+1, max(l, r-1):r+1] = True
    if (changed & ~frame).any():
        return False
    # 四条边都要有线，单独一行或一角的变化不算焦点框。
    sides = (changed[t:t+2, l:r+1].any(axis=0), changed[max(t, b-1):b+1, l:r+1].any(axis=0),
             changed[t:b+1, l:l+2].any(axis=1), changed[t:b+1, max(l, r-1):r+1].any(axis=1))
    return all(side.mean() >= .25 for side in sides)


def focus_variant(screen, tpl, threshold, *refs):
    """图像匹配失败后的补充定位：按钮带焦点框时，在原尺寸最佳位置、内部图案位置和标定位置上逐一复核。"""
    h, w = tpl.shape[:2]
    candidates = [match_template(screen, tpl)[1]]
    margin = max(3, min(w, h) // 4)
    if min(w, h) - 2*margin >= 8:
        inner = tpl[margin:h-margin, margin:w-margin]
        if cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY).std() >= 1:
            score, rect = match_template(screen, inner)
            if rect is not None and score >= threshold:
                candidates.append((rect[0]-margin, rect[1]-margin, w, h))
    for ref in refs:
        if isinstance(ref, dict) and type(ref.get("x")) is int and type(ref.get("y")) is int:
            candidates.append((ref["x"], ref["y"], w, h))
    for rect in candidates:
        if rect is not None and framed_patch(screen, tpl, rect):
            return tuple(int(v) for v in rect)
    return None


def match_template(screen: np.ndarray, tpl: np.ndarray, region=None) -> tuple[float, tuple[int, int, int, int] | None]:
    """在 screen（或其中 region 区域）里找 tpl，返回 (相似度 0–1, 匹配矩形)。

    用灰度 + 归一化相关系数（TM_CCOEFF_NORMED），对轻微的颜色和抗锯齿差异有一定容忍度。
    模板是纯色（无纹理）时相关系数无意义，改用平方差。
    """
    ox = oy = 0
    if region:
        x, y, w, h = clip(region, screen.shape)
        screen, ox, oy = screen[y:y + h, x:x + w], x, y
    th, tw = tpl.shape[:2]
    if th > screen.shape[0] or tw > screen.shape[1] or th == 0 or tw == 0:
        return 0.0, None
    s = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY) if screen.ndim == 3 else screen
    t = cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY)
    if t.std() < 1:
        res = cv2.matchTemplate(s, t, cv2.TM_SQDIFF_NORMED)
        mn, _, loc, _ = cv2.minMaxLoc(res)
        score = 1 - mn
    else:
        res = cv2.matchTemplate(s, t, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
    return float(score), (loc[0] + ox, loc[1] + oy, tw, th)


def clip(rect, shape) -> tuple[int, int, int, int]:
    H, W = shape[:2]
    x, y, w, h = (int(round(v)) for v in rect)
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def locate_inline_menu(before, after, preview, box, trigger, size, threshold=DEFAULT_THRESHOLD, *, cascade=False):
    """在控件附近定位新画出的列表。所有坐标相对同一窗口，返回框选大小不变的选区。"""
    w, h = size
    if before.shape != after.shape or not (3 <= w <= after.shape[1] and 3 <= h <= after.shape[0]):
        raise ValueError("页面尺寸已改变或列表框选尺寸无效，请重新标定")
    bx, by, bw, bh = box
    tx, ty = trigger
    # 允许菜单上下翻转、覆盖当前值或向左右偏移一个列表宽度。仅搜索完整落在窗口内的选区。
    x0 = max(0, min(bx, tx) - w - bh)
    y0 = max(0, min(by, ty) - h - bh)
    x1 = min(after.shape[1], max(bx + bw, tx) + w + bh)
    y1 = min(after.shape[0], max(by + bh, ty) + h + bh)
    if x1-x0 < w or y1-y0 < h:
        raise ValueError("值框附近没有能容纳展开列表的可见区域")
    old = before[y0:y1, x0:x1]
    new = after[y0:y1, x0:x1]
    delta = (cv2.absdiff(old, new).max(axis=2) >= 8).astype(np.uint8)
    if not delta.any():
        raise ValueError("值框附近未检测到展开列表的画面变化")

    def features(image):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        # 只取横向亮度梯度的绝对值。切换高亮行会改变底色和文字极性，但保留文字轮廓。
        edges = cv2.convertScaleAbs(cv2.Sobel(gray, cv2.CV_16S, 1, 0))
        return gray, edges

    sample = cv2.resize(preview, (w,h), interpolation=cv2.INTER_AREA if w < preview.shape[1] else cv2.INTER_LINEAR)
    gray, edges = features(sample)
    detail = (edges >= 32).astype(np.uint8)
    count = cv2.countNonZero(detail)
    if count < 8 or gray.std() < 1:
        raise ValueError("列表预览缺少可识别特征，请在第四步框住多行候选项")

    def similarity(image):
        pixels, contours = features(image)
        raw = cv2.matchTemplate(pixels, gray, cv2.TM_CCOEFF_NORMED)
        # 不让宽色带的灰度相关性压过字形。忽略裁剪边缘引入的左右一列梯度。
        shape = cv2.matchTemplate(contours[:, 1:-1], edges[:, 1:-1], cv2.TM_CCOEFF_NORMED)
        return np.maximum(shape, 0.7 * shape + 0.3 * raw)

    # 用变化触及的轮廓比例过滤静态同名文字，避免整块白底列表因变化像素稀少而被漏掉。
    changed = cv2.dilate(delta, np.ones((3,3),np.uint8))
    support = cv2.matchTemplate(changed, detail, cv2.TM_CCORR)
    scores = similarity(new)
    minimum = max(DEFAULT_THRESHOLD, threshold)
    scores[(support < count * 0.25) | (similarity(old) >= minimum)] = -1
    # 长距离分离的展开按钮和值框之间也可能有动态读数，仅保留贴近其中一处的候选。
    ys, xs = np.ogrid[y0:y0+scores.shape[0], x0:x0+scores.shape[1]]
    near_box = (xs < bx+bw) & (xs+w > bx) & (ys <= by+2*bh) & (ys+h >= by-bh)
    near_arrow = (xs <= tx+bh) & (xs+w >= tx-bh) & (ys <= ty+bh) & (ys+h >= ty-bh)
    if cascade:
        # 子菜单可能贴在父行左右边缘，间隙由行高限定。
        near_box |= ((xs <= bx+bw+bh) & (xs+w >= bx-bh) &
                     (ys <= by+2*bh) & (ys+h >= by-bh))
    scores[~(near_box | near_arrow)] = -1
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < minimum:
        raise ValueError(f"未找到与预览图匹配的新列表，请重新延时截取并框选候选项（要求 {minimum:.0%}）")
    # 合并同一匹配峰周围的微小像素偏差，保留不同列表或相邻行造成的歧义。
    radius = max(1, min(5, bh//4, w//4, h//4))
    scores[max(0,y-radius):y+radius+1, max(0,x-radius):x+radius+1] = -1
    if scores.max() >= minimum:
        raise ValueError("值框附近匹配到多个新列表位置，已停止选择")
    return (x0+x, y0+y, w, h), score


def box_from_label(label_rect, offset: dict, scale: float = 1.0) -> tuple[int, int, int, int]:
    """offset 是前端存的 {dx, dy, w, h}：值框左上角相对标签左上角的位移和值框尺寸。
    标签按 scale 倍缩放后找到时，偏移和值框尺寸也按同样比例缩放。"""
    x, y, _, _ = label_rect
    s = scale
    return (round(x + offset["dx"] * s), round(y + offset["dy"] * s),
            round(offset["w"] * s), round(offset["h"] * s))


SCALES = [s / 100 for s in range(70, 131, 5) if s != 100]   # 0.70 … 1.30
SCALED_THRESHOLD = 0.85  # 缩放后匹配更容易误中，门槛提高


def match_multiscale(screen: np.ndarray, tpl: np.ndarray, threshold: float = DEFAULT_THRESHOLD):
    """先按原尺寸找；找不到再把模板缩放到 0.7–1.3 倍去找。返回 (相似度, 矩形, 倍数)。"""
    # 同一张图的所有缩放级别共用灰度图，模板仍先缩放再转灰度。
    gray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
    score, rect = match_template(gray, tpl)
    if rect is not None and score >= threshold:
        return score, rect, 1.0
    best = (score, rect, 1.0)
    need = max(threshold, SCALED_THRESHOLD)
    for s in SCALES:
        h, w = tpl.shape[:2]
        nw, nh = round(w * s), round(h * s)
        if nw < 4 or nh < 4:
            continue
        t = cv2.resize(tpl, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
        sc, r = match_template(gray, t)
        if r is not None and sc >= need and sc > (best[0] if best[2] != 1.0 else 0):
            best = (sc, r, s)
    return best


def _norm(t: str, keep_case: bool = False) -> str:
    """去掉空白和标点；keep_case=True 时区分大小写（按文字找标签时用）。"""
    t = re.sub(r"[\s:：_\-.,，。()（）\[\]]", "", t)
    return t if keep_case else t.lower()


_tpl_text_cache: dict[bytes, tuple[str, tuple] | None] = {}


def template_text(tpl: np.ndarray):
    """OCR 标签图本身，取最长的一行文字和它在标签图里的位置；纯图标返回 None。结果按图片缓存。"""
    key = cv2.imencode(".png", tpl)[1].tobytes()
    if key in _tpl_text_cache:
        return _tpl_text_cache[key]
    pad = 16
    img = cv2.copyMakeBorder(tpl, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    out = None
    for t, (x, y, w, h), sc in ocr_boxes(img, 2.0 if img.shape[0] < 60 else 1.0):
        if len(_norm(t)) >= 2 and sc >= 0.6 and (out is None or len(_norm(t)) > len(_norm(out[0]))):
            out = (t, (x - pad, y - pad, w, h))
    _tpl_text_cache[key] = out
    return out


def match_by_text(screen: np.ndarray, tpl: np.ndarray, ref: dict | None = None):
    """按文字找标签：OCR 整个窗口，找与标签文字相同（或包含它）的文字框，按字高换算标签位置和缩放倍数。

    同一个词出现多处时，选离原截图中标签相对位置（ref）最近的；没有 ref 时选最靠左上的。
    返回 (标签矩形, 倍数, 标签文字, 匹配处数) 或 None。
    """
    tt = template_text(tpl)
    if not tt:
        return None
    text, (tx, ty, _, th) = tt
    key = _norm(text, True)   # 区分大小写：“SETTINGS”不会匹配到“Settings”按钮
    boxes = ocr_boxes(screen)
    exact = [b for b in boxes if _norm(b[0], True) == key]
    cands = exact or [b for b in boxes if key in _norm(b[0], True)]
    if not cands:
        return None
    H, W = screen.shape[:2]

    def dist(b):
        x, y = b[1][0], b[1][1]
        if ref and ref.get("W") and ref.get("H"):
            return ((x / W - ref["x"] / ref["W"]) ** 2 + (y / H - ref["y"] / ref["H"]) ** 2)
        return y * 10000 + x

    _, (bx, by, _, bh), _ = min(cands, key=dist)
    # 由字高估算缩放倍数；OCR 文字框高度有几像素误差，差别不到 15% 时按原尺寸处理（多数情况下界面没有缩放）
    s = bh / th if th else 1.0
    s = 1.0 if 0.85 <= s <= 1.15 else min(max(s, 0.5), 2.0)
    lh, lw = tpl.shape[:2]
    rect = (round(bx - tx * s), round(by - ty * s), round(lw * s), round(lh * s))
    return rect, s, text, len(cands)


def unique_label(region, text, *, details=None):
    """只识别传入的搜索范围。保留大小写、内部分隔及单位符号。"""
    def normalized(s):
        return " ".join(s.strip().split()).replace("：", ":")
    if not isinstance(text, str) or not normalized(text):
        raise ValueError("请填写标签文本")
    target = normalized(text)
    if min(region.shape[:2]) < 5:
        raise ValueError("标签搜索范围过小")
    factor = 2.0 if max(region.shape[:2]) <= 1200 else 1.0
    boxes = ocr_boxes(region, upscale=factor)
    matches = [(label, rect, score) for label, rect, score in boxes if normalized(label) == target]
    if not matches:
        raise ValueError(f"标签范围内未找到完整文字「{text}」")
    if len(matches) > 1:
        raise ValueError(f"标签范围内有 {len(matches)} 处「{text}」，请缩小范围")
    label, rect, score = matches[0]
    if details is not None:
        details.update(actual=label, score=round(float(score), 4))
    if score < .80:
        raise ValueError(f"「{text}」OCR 置信度过低（{score:.2f}），请检查标签范围")
    x, y, w, h = clip(rect, region.shape)
    if not w or not h:
        raise ValueError("OCR 标签位置无效")
    return (x, y, w, h), score


def check_ocr_offset(offset, text):
    try:
        cfg = offset["ocr"]
        ref, area, anchor = offset["ref"], cfg["area"], cfg["anchor"]
        if not isinstance(text, str) or not text.strip() or cfg["text"] != text.strip():
            raise ValueError
        for rect in (area, anchor):
            if not all(isinstance(rect[k], int) for k in ("x","y","w","h")) or min(rect["w"],rect["h"]) < 1:
                raise ValueError
        for pos, size, full in (("x", "w", "W"), ("y", "h", "H")):
            if not 0 <= area[pos] <= anchor[pos] < anchor[pos]+anchor[size] <= area[pos]+area[size] <= ref[full]:
                raise ValueError
        if not all(isinstance(offset[k], int) for k in ("dx", "dy", "w", "h")) or min(offset["w"], offset["h"]) < 1:
            raise ValueError
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError("请重新识别标签文字并框选值框") from exc


def locate_ocr(screen, offset):
    out = dict(found=False, score=0., method="区域 OCR", label_rect=None, box_rect=None, scale=1.)
    try:
        cfg = offset["ocr"]
        check_ocr_offset(offset, cfg.get("text") if isinstance(cfg, dict) else None)
        area, ref = cfg["area"], offset["ref"]
        height, width = screen.shape[:2]
        sx, sy = width/ref["W"], height/ref["H"]
        x, y = round(area["x"]*sx), round(area["y"]*sy)
        right, bottom = round((area["x"]+area["w"])*sx), round((area["y"]+area["h"])*sy)
        (bx, by, bw, bh), score = unique_label(screen[y:bottom, x:right], cfg["text"], details=out)
        rect = (x+bx, y+by, bw, bh)
        # 只有窗口和字形同时等比缩放才调整偏移，普通窗口拉伸保持像素距离。
        scale = 1.
        if abs(sx-sy) < .04 and abs(sx-1) > .05 and abs(bw/cfg["anchor"]["w"]-sx) < .12:
            scale = sx
        out.update(label_rect=rect, score=round(score, 4), scale=scale, text_matches=1)
        box = box_from_label(rect, offset, scale)
        if clip(box, screen.shape) != box or min(box[2:]) < 1:
            raise ValueError("OCR 定位后的值框超出窗口范围")
        out.update(found=True, box_rect=box)
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        out["error"] = str(exc)
    return out


def locate(screen: np.ndarray, label: np.ndarray, offset: dict | None,
           threshold: float = DEFAULT_THRESHOLD, use_text: bool = True) -> dict:
    """找标签并按偏移得到值框。依次尝试：原尺寸图像匹配 → 0.7–1.3 倍图像匹配 → 按 OCR 文字匹配。"""
    if offset and "ocr" in offset:
        return locate_ocr(screen, offset)
    ref = (offset or {}).get("ref")
    fixed = None
    if isinstance(ref, dict) and (ref.get("H"), ref.get("W")) == screen.shape[:2]:
        fixed = exact_patch(screen, label, ref)
    if fixed is not None and cv2.cvtColor(label, cv2.COLOR_BGR2GRAY).std() >= 1:
        score, lrect, scale = 1.0, fixed, 1.0
    else:
        score, lrect, scale = match_multiscale(screen, label, threshold)
    found = lrect is not None and score >= (threshold if scale == 1.0 else max(threshold, SCALED_THRESHOLD))
    out = {"found": found, "score": round(score, 4), "label_rect": lrect, "box_rect": None,
           "method": "图像" if scale == 1.0 else f"图像（缩放 {scale:.2f} 倍）", "scale": scale}
    if not found and use_text:
        m = match_by_text(screen, label, (offset or {}).get("ref"))
        if m:
            lrect, scale, text, n = m
            found = True
            out.update(found=True, label_rect=clip(lrect, screen.shape), scale=round(scale, 3),
                       method=f"文字「{text}」", text_matches=n)
            if n > 1:
                out["warning"] = f"按文字找到 {n} 处「{text}」，已选离原位置最近的一处；请确认绿框位置正确"
    if found and offset:
        box = clip(box_from_label(out["label_rect"], offset, out["scale"]), screen.shape)
        out["box_rect"] = box if box[2] > 0 and box[3] > 0 else None
        if out["box_rect"] is None:
            out["found"] = False
            out["error"] = "值框超出窗口范围"
    elif not found:
        out["error"] = f"找不到（图像相似度 {score:.2f}，阈值 {threshold:.2f}；按文字也没找到）"
        lh, lw = label.shape[:2]
        if lh * lw > 0.5 * screen.shape[0] * screen.shape[1] or lh > screen.shape[0] or lw > screen.shape[1]:
            out["error"] += "。模板图太大（接近整个窗口），请框选一小块固定区域并裁剪"
    return out


def annotate(screen: np.ndarray, res: dict) -> np.ndarray:
    img = screen.copy()
    if res.get("label_rect"):
        x, y, w, h = res["label_rect"]
        color = (96, 174, 39) if res.get("found") else (0, 0, 220)  # 绿=找到，红=低于阈值
        cv2.rectangle(img, (x, y), (x + w - 1, y + h - 1), color, 2)
    if res.get("box_rect"):
        x, y, w, h = res["box_rect"]
        cv2.rectangle(img, (x, y), (x + w - 1, y + h - 1), (226, 122, 42), 2)  # 蓝=值框
    return img

# ---------------------------------------------------------------- OCR

_ocr = None
_ocr_lock = threading.Lock()


def _new_ocr():
    from rapidocr import RapidOCR
    return RapidOCR(params={"Global.log_level": "warning", "Global.text_score": 0.3})


def _engine():
    global _ocr
    if _ocr is None:
        _ocr = _new_ocr()
    return _ocr


# 监控 OCR 独立于前台。按需建立最多两个实例，同一实例不能并行使用。
_background_ocr = queue.LifoQueue(2)
for _ in range(2):
    _background_ocr.put(None)


@contextmanager
def _ocr_session():
    if not sampling():
        with _ocr_lock:
            yield _engine()
        return
    while True:
        check_sampling()
        try:
            eng = _background_ocr.get(timeout=.05)
            break
        except queue.Empty:
            continue
    try:
        check_sampling()
        if eng is None:
            eng = _new_ocr()
        check_sampling()
        yield eng
    finally:
        _background_ocr.put_nowait(eng)


def warm_up():
    with _ocr_lock:
        _engine()(np.full((48, 160, 3), 255, np.uint8), use_det=False, use_cls=False, use_rec=True)


def prepare(crop: np.ndarray, scale: float = 3.0) -> np.ndarray:
    """值框图像预处理：放大、灰度、深色背景反相为白底黑字、四周补白边。"""
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if np.median(g) < 128:
        g = 255 - g
    g = cv2.copyMakeBorder(g, 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)


def ocr(img: np.ndarray, single_line: bool = True) -> tuple[str, float]:
    """返回 (文字, 置信度)。单行值框先只做识别（快、对短数字更准），置信度低再做检测+识别。"""
    with _ocr_session() as eng:
        text, score = "", 0.0
        if single_line:
            r = eng(img, use_det=False, use_cls=False, use_rec=True)
            if r.txts:
                text, score = "".join(r.txts).strip(), float(min(r.scores))
        if not text or score < 0.6:
            # 注意：RapidOCR 会沿用上一次调用传入的 use_det 等参数，所以每次都要显式给全
            check_sampling()
            r = eng(img, use_det=True, use_cls=True, use_rec=True)
            if getattr(r, "boxes", None) is not None and r.txts:
                # 检测框按从上到下、从左到右排序
                items = sorted(zip(r.boxes, r.txts, r.scores), key=lambda b: (round(b[0][0][1] / 20), b[0][0][0]))
                t2 = " ".join(t for _, t, _ in items).strip()
                s2 = float(min(s for _, _, s in items))
                if t2 and (s2 > score or not text):
                    text, score = t2, s2
    return text, round(score, 4)


def ocr_boxes(img: np.ndarray, upscale: float = 1.0) -> list[tuple[str, tuple[int, int, int, int], float]]:
    """检测 + 识别整张图，返回 [(文字, 外接矩形, 置信度)]，坐标为原图像素。小图可放大后再识别。"""
    src = cv2.resize(img, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC) if upscale != 1 else img
    with _ocr_session() as eng:
        r = eng(src, use_det=True, use_cls=True, use_rec=True)
    out = []
    if getattr(r, "boxes", None) is not None and r.txts:
        for box, t, s in zip(r.boxes, r.txts, r.scores):
            x, y, w, h = cv2.boundingRect(np.array(box, np.float32).astype(np.int32))
            out.append((t, (round(x / upscale), round(y / upscale), round(w / upscale), round(h / upscale)), float(s)))
    return out


_NUM_FIX =str.maketrans({"O": "0", "o": "0", "D": "0", "l": "1", "I": "1", "|": "1",
                          "S": "5", "B": "8", "—": "-", "–": "-", "−": "-", "，": ",", "。": "."})
_NUM_RE = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def parse_number(text: str) -> float | None:
    """从 OCR 文字里取第一个数。只在数字附近纠正常见混淆（O→0、l→1 等）。"""
    t = text.replace(" ", "")
    # 只在文字里大部分是数字时才做字母→数字纠正，免得把单位、标签字母改掉
    digits = sum(c.isdigit() for c in t)
    if digits and digits >= len(t) / 2:
        t = t.translate(_NUM_FIX)
    if "," in t:
        if "." in t or t.count(",") > 1:
            t = t.replace(",", "")          # 1,234.5 或 1,234,567：千分位
        else:
            t = t.replace(",", ".")         # 12,5：小数逗号
    m = _NUM_RE.search(t)
    if not m:
        return None
    try:
        return float(m.group())
    except ValueError:
        return None


# ------------------------------------------------------------ 谱图：坐标刻度和曲线

def axis_ticks(screen: np.ndarray, rect, axis: str, *, strict=False) -> list[tuple[float, float]]:
    """OCR 读一条刻度区（x 轴在图下方、y 轴在图左边），返回 [(像素位置, 数值)]，像素位置是整张截图里的坐标。
    先按空白把刻度文字分成一段一段（x 轴按列、y 轴按行），每段单独识别，位置取这段文字的中心。"""
    x, y, w, h = clip(rect, screen.shape)
    crop = screen[y:y + h, x:x + w]
    if crop.size == 0:
        return []
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if np.median(g) < 128:
        g = 255 - g
    ink = g < min(160, int(np.median(g)) - 40)
    # 去掉贯穿的直线（坐标轴、边框）：x 轴刻度区去掉几乎整行是墨的行，y 轴去掉几乎整列是墨的列
    if axis == "x":
        ink[ink.mean(axis=1) > 0.6, :] = False
        ink[:, ink.mean(axis=0) > 0.85] = False
    else:
        ink[:, ink.mean(axis=0) > 0.6] = False
        ink[ink.mean(axis=1) > 0.85, :] = False
    prof =ink.any(axis=0 if axis == "x" else 1)
    # 文字高度（x 轴）或宽度估计，用来决定多大的空白算分隔
    other = ink.any(axis=1 if axis == "x" else 0)
    th = max(4, int(other.sum()))
    gap = max(3, th // 2) if axis == "x" else 2
    segs, start, blank = [], None, 0
    for i, v in enumerate(list(prof) + [False] * (gap + 1)):
        if v:
            if start is None:
                start = i
            blank, end = 0, i
        elif start is not None:
            blank += 1
            if blank > gap:
                segs.append((start, end + 1))
                start = None
    out = []
    for s0, s1 in segs:
        if axis == "x":
            sub = ink[:, s0:s1]
            rows = np.nonzero(sub.any(axis=1))[0]
            piece = g[rows[0]:rows[-1] + 1, s0:s1]
        else:
            sub = ink[s0:s1, :]
            cols = np.nonzero(sub.any(axis=0))[0]
            piece = g[s0:s1, cols[0]:cols[-1] + 1]
        if piece.size == 0 or min(piece.shape) < 3:
            continue
        text, score = ocr(prepare(cv2.cvtColor(piece, cv2.COLOR_GRAY2BGR), 3.0))
        if strict:
            # 刻度参与写入时不得把残缺的数字当作有效端值。
            token = text.strip().translate(str.maketrans("−—–，。", "---,.")).replace(",", ".")
            token = token.removesuffix("%").strip()
            if score < .7 or not _NUM_RE.fullmatch(token):
                return []
            v = float(token)
        else:
            v = parse_number(text)
            if v is None or score < 0.5:
                continue
        out.append(((x + (s0 + s1) / 2) if axis == "x" else (y + (s0 + s1) / 2), v))
    return out


def fit_axis(ticks: list[tuple[float, float]], log: bool = False):
    """由刻度 [(像素, 数值)] 拟合 像素→数值 的线性关系（对数坐标拟合 log10）。去掉偏离最大的误读，至少要 2 个刻度。
    返回 (函数, 说明)。"""
    pts = [(p, math.log10(v)) if log else (p, v) for p, v in ticks if not log or v > 0]
    # 同一位置只留一个
    pts = sorted({round(p): (p, v) for p, v in pts}.values())
    if len(pts) < 2:
        raise ValueError(f"只读到 {len(pts)} 个刻度数字，至少要 2 个")
    # 任取两个刻度定一条线，看有几个刻度落在线上；取落在线上最多的那条（个别 OCR 读错的刻度被排除）
    P = np.array(pts, float)
    span = max(1e-12, P[:, 1].max() - P[:, 1].min())
    best = None
    for i in range(len(P)):
        for j in range(i + 1, len(P)):
            if P[j, 0] == P[i, 0]:
                continue
            a = (P[j, 1] - P[i, 1]) / (P[j, 0] - P[i, 0])
            b = P[i, 1] - a * P[i, 0]
            res = np.abs(P[:, 1] - (a * P[:, 0] + b))
            inl = res <= 0.015 * span
            key = (int(inl.sum()), -float(res[inl].sum()))
            if best is None or key > best[0]:
                best = (key, inl)
    inl = best[1]
    if inl.sum() < 2 or (len(P) >= 4 and inl.sum() < len(P) / 2):
        raise ValueError(f"刻度数字不成等差（读到 {[round(v, 6) for v in P[:, 1]]}）")
    a, b = np.polyfit(P[inl, 0], P[inl, 1], 1)
    pts = [tuple(x) for x in P[inl]]
    if abs(a) < 1e-15:
        raise ValueError("刻度数字都一样，无法定标")
    f = (lambda p: 10 ** (a * p + b)) if log else (lambda p: a * p + b)
    return f, f"{len(pts)} 个刻度"


def curve_points(screen: np.ndarray, box, color: str, tol: float = 40.0) -> list[tuple[float, float]]:
    """在图形区里找曲线颜色的像素，每一列取中位行，返回 [(像素 x, 像素 y)]（整张截图坐标）。"""
    x, y, w, h = clip(box, screen.shape)
    crop = screen[y:y + h, x:x + w]
    hx = str(color or "").lstrip("#")
    if len(hx) != 6:
        raise ValueError("没有设置曲线颜色")
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab[..., 0] *= 100 / 255
    lab[..., 1:] -= 128
    ref = _lab((int(hx[4:6], 16), int(hx[2:4], 16), int(hx[0:2], 16)))
    mask = np.linalg.norm(lab - ref.astype(np.float32), axis=2) <= tol
    pts = []
    for cx in range(w):
        rows = np.nonzero(mask[:, cx])[0]
        if rows.size:
            pts.append((x + cx, y + float(np.median(rows))))
    return pts


def curve_stats(xs: list[float], ys: list[float], qty: str, at: float | None = None) -> float:
    """曲线上的量：峰值 峰位 最小值 最小值位置 平均值 面积 半高宽 指定X处的Y。"""
    X, Y = np.asarray(xs, float), np.asarray(ys, float)
    if X.size < 2:
        raise ValueError("曲线上的点太少")
    i, j = int(Y.argmax()), int(Y.argmin())
    if qty == "峰值":
        return float(Y[i])
    if qty == "峰位":
        return float(X[i])
    if qty == "最小值":
        return float(Y[j])
    if qty == "最小值位置":
        return float(X[j])
    if qty == "平均值":
        return float(Y.mean())
    if qty == "面积":
        return float(np.trapezoid(Y, X) if hasattr(np, "trapezoid") else np.trapz(Y, X))
    if qty == "指定X处的Y":
        if at is None:
            raise ValueError("没有填写 X")
        if not X.min() <= at <= X.max():
            raise ValueError(f"X={at:g} 不在曲线范围 {X.min():g}~{X.max():g} 内")
        return float(np.interp(at, X, Y))
    if qty == "半高宽":   # 以最小值为基线，峰高一半处左右两个交点之间的距离（线性插值）
        half = Y[j] + (Y[i] - Y[j]) / 2
        l = i
        while l > 0 and Y[l] > half:
            l -= 1
        r = i
        while r < Y.size - 1 and Y[r] > half:
            r += 1
        if Y[l] > half or Y[r] > half:
            raise ValueError("峰的一侧没有降到半高，算不出半高宽")
        xl = X[l] + (half - Y[l]) * (X[l + 1] - X[l]) / (Y[l + 1] - Y[l])
        xr = X[r - 1] + (half - Y[r - 1]) * (X[r] - X[r - 1]) / (Y[r] - Y[r - 1])
        return float(xr - xl)
    raise ValueError(f"不认识的量：{qty}")


# ------------------------------------------------------------ 康托图（填色等高线图）：颜色 → 数值

def preset_colors(name: str, n: int = 256) -> np.ndarray:
    """预设色表，从低到高 n 个颜色（BGR，uint8）。"""
    t = np.linspace(0, 1, n)
    if name == "JET":   # 与 MATLAB / matplotlib 的 jet 相同：深蓝→蓝→青→黄→红→深红
        r = np.clip(1.5 - np.abs(4 * t - 3), 0, 1)
        g = np.clip(1.5 - np.abs(4 * t - 2), 0, 1)
        b = np.clip(1.5 - np.abs(4 * t - 1), 0, 1)
    elif name == "灰度（黑低白高）":
        r = g = b = t
    elif name == "灰度（白低黑高）":
        r = g = b = 1 - t
    else:
        raise ValueError(f"不认识的色表：{name}")
    return np.round(np.stack([b, g, r], 1) * 255).astype(np.uint8)


def colorbar_samples(screen: np.ndarray, rect) -> tuple[list[float], np.ndarray, bool]:
    """沿色条的长边逐像素取色（短边取中间一半的中位色）。返回 (各点在整张截图里的坐标, BGR 颜色, 是否竖放)。
    竖放的色条坐标是行号，横放的是列号；两端各去掉 1 像素（常是边框）。"""
    x, y, w, h = clip(rect, screen.shape)
    crop = screen[y:y + h, x:x + w]
    if crop.size == 0 or max(w, h) < 8:
        raise ValueError("色条框太小")
    vert = h >= w
    if vert:
        a, b = w // 4, max(w // 4 + 1, w - w // 4)
        cols = np.median(crop[:, a:b], axis=1)
        pos = [y + i for i in range(h)]
    else:
        a, b = h // 4, max(h // 4 + 1, h - h // 4)
        cols = np.median(crop[a:b, :], axis=0)
        pos = [x + i for i in range(w)]
    return pos[1:-1], cols[1:-1].astype(np.uint8), vert


def _lab_n(bgr: np.ndarray) -> np.ndarray:
    lab = cv2.cvtColor(bgr.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    lab[:, 0] *= 100 / 255
    lab[:, 1:] -= 128
    return lab


def contour_grid(screen: np.ndarray, box, colors: np.ndarray, zs, tol: float = 30.0) -> np.ndarray:
    """把绘图区每个像素的颜色换成数值：在色表 colors（BGR，与 zs 一一对应）里找人眼色差最小的颜色。
    色差超过 tol 的像素（网格线、等高线、文字、标记等）记为 NaN。返回 h×w 数组。"""
    x, y, w, h = clip(box, screen.shape)
    crop = np.ascontiguousarray(screen[y:y + h, x:x + w, :3])
    if crop.size == 0:
        raise ValueError("绘图区为空")
    flat = crop.reshape(-1, 3).astype(np.int32)
    packed = (flat[:, 0] << 16) | (flat[:, 1] << 8) | flat[:, 2]
    uniq, inv = np.unique(packed, return_inverse=True)   # 同色像素只算一次
    ucol = np.stack([(uniq >> 16) & 255, (uniq >> 8) & 255, uniq & 255], 1)
    ul, cl = _lab_n(ucol), _lab_n(np.asarray(colors))
    zs = np.asarray(zs, float)
    best = np.empty(len(uniq), np.int64)
    dist = np.empty(len(uniq), np.float32)
    for k in range(0, len(uniq), 4096):
        d = ((ul[k:k + 4096, None, :] - cl[None, :, :]) ** 2).sum(-1)
        best[k:k + 4096] = d.argmin(1)
        dist[k:k + 4096] = np.sqrt(d.min(1))
    z = zs[best]
    z[dist > tol] = np.nan
    return z[inv.reshape(-1)].reshape(h, w)


def contour_stats(xs, ys, Z: np.ndarray, qty: str, at: tuple | None = None, thr: float | None = None) -> float:
    """康托图上的量。xs：每列的 X，ys：每行的 Y，Z：h×w（NaN 为无效像素）。"""
    X, Y, Z = np.asarray(xs, float), np.asarray(ys, float), np.asarray(Z, float)
    ok = ~np.isnan(Z)
    if ok.sum() < 1:
        raise ValueError("绘图区里没有一个像素能对上色表（检查色表、色条和容差）")
    if qty in ("最大值", "最大值处X", "最大值处Y", "最小值", "最小值处X", "最小值处Y"):
        top = qty.startswith("最大")
        v = float(np.nanmax(Z) if top else np.nanmin(Z))
        if qty[-1] == "值":
            return v
        # 颜色是分级的，最大（小）值常是一小片同色像素：取这片里离全局极值点最近的连通区域的中心
        eps = 0.002 * (float(np.nanmax(Z)) - float(np.nanmin(Z)))
        mask = ((Z >= v - eps) if top else (Z <= v + eps)) & ~np.isnan(Z)
        _, lab = cv2.connectedComponents(mask.astype(np.uint8), connectivity=8)
        k = int(np.nanargmax(Z) if top else np.nanargmin(Z))
        rows, cols = np.nonzero(lab == lab[divmod(k, Z.shape[1])])
        return float(np.mean(X[cols]) if qty[-1] == "X" else np.mean(Y[rows]))
    if qty == "平均值":
        return float(np.nanmean(Z))
    if qty == "指定点的值":
        if not at or at[0] is None or at[1] is None:
            raise ValueError("没有填写指定点的 X、Y")
        if not (min(X[0], X[-1]) <= at[0] <= max(X[0], X[-1]) and min(Y[0], Y[-1]) <= at[1] <= max(Y[0], Y[-1])):
            raise ValueError(f"点 ({at[0]:g}, {at[1]:g}) 不在图的范围 X {X.min():g}~{X.max():g}、Y {Y.min():g}~{Y.max():g} 内")
        c, r = int(np.abs(X - at[0]).argmin()), int(np.abs(Y - at[1]).argmin())
        win = Z[max(0, r - 1):r + 2, max(0, c - 1):c + 2]   # 取附近 3×3 的有效像素平均，避开压在点上的网格线
        if np.isnan(win).all():
            raise ValueError(f"点 ({at[0]:g}, {at[1]:g}) 附近的颜色对不上色表（可能被网格线或标记盖住）")
        return float(np.nanmean(win))
    dx, dy = np.abs(np.gradient(X)), np.abs(np.gradient(Y))
    if qty == "超过阈值的面积":
        if thr is None:
            raise ValueError("没有填写阈值")
        return float(((np.nan_to_num(Z, nan=-np.inf) >= thr) * dy[:, None] * dx[None, :]).sum())
    if qty in ("质心X", "质心Y"):   # 以 Z 减去最小值为权重
        wgt = np.nan_to_num(Z - np.nanmin(Z), nan=0.0) * dy[:, None] * dx[None, :]
        tot = wgt.sum()
        if tot <= 0:
            raise ValueError("整张图的值都一样，算不出质心")
        return float((wgt * X[None, :]).sum() / tot if qty == "质心X" else (wgt * Y[:, None]).sum() / tot)
    raise ValueError(f"不认识的量：{qty}")


def _lab(bgr) -> np.ndarray:
    px = np.uint8([[list(bgr)]])
    L, a, b = cv2.cvtColor(px, cv2.COLOR_BGR2LAB)[0, 0].astype(float)
    return np.array([L * 100 / 255, a - 128, b - 128])   # OpenCV 8 位 Lab → 标准 Lab


def read_lamp(screen: np.ndarray, box, colors: list[dict], tol: float = 25.0) -> dict:
    """指示灯：取灯框内的中位颜色，按人眼色差（CIE76 ΔE）找颜色列表里最接近的一个；超过容差判为「其他」。
    colors: [{"label": "运行", "color": "#33cc33"}, …]"""
    x, y, w, h = clip(box, screen.shape)
    crop = screen[y:y + h, x:x + w]
    if crop.size == 0:
        return {"ok": False, "value": None, "text": "灯框为空"}
    med = np.median(crop.reshape(-1, 3), axis=0).astype(np.uint8)   # BGR
    hexc = "#%02x%02x%02x" % (med[2], med[1], med[0])
    lab = _lab(med)
    dists = []
    for c in colors:
        hx = str(c.get("color", "")).lstrip("#")
        if len(hx) != 6 or not c.get("label"):
            continue
        bgr = (int(hx[4:6], 16), int(hx[2:4], 16), int(hx[0:2], 16))
        dists.append({"label": c["label"], "color": "#" + hx, "de": round(float(np.linalg.norm(lab - _lab(bgr))), 1)})
    best = min(dists, key=lambda d: d["de"]) if dists else None
    value = best["label"] if best and best["de"] <= tol else "其他"
    return {"ok": True, "value": value, "text": f"{value}（{hexc}" + (f"，与「{best['label']}」色差 {best['de']}" if best else "") + "）",
            "color": hexc, "dists": dists, "ocr_score": None}


def read_text_lines(crop: np.ndarray, tail: int | None = None) -> dict:
    """按可见文字的排版分行。先合并同一行的时间戳和正文，再截取末尾行。"""
    # 小字号日志放大后再检测。大框限制放大倍数，避免整屏监控产生过大的临时图。
    scale = max(1., min(2., 2048 / max(crop.shape[:2])))
    # 日志的时间戳常紧贴左边缘，用背景色补边，避免裁掉首字符。
    background = np.median(crop[::4, ::4], axis=(0, 1)).tolist()
    padded = cv2.copyMakeBorder(crop, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=background)
    items = ocr_boxes(padded, scale)
    check_sampling()
    rows = []
    for text, (x, y, _, h), score in sorted(items, key=lambda item: item[1][1] + item[1][3] / 2):
        text = text.strip()
        if not text:
            continue
        center = y + h / 2
        # 行高随字体和 DPI 变化。以每行首个片段为基准，避免逐段漂移到下一行。
        if not rows or center - row_center > min(h, row_height) / 2:
            rows.append([])
            row_center, row_height = center, h
        rows[-1].append((x, text, score))
    if tail is not None:
        rows = rows[-tail:]
    value = "\n".join(" ".join(t for _, t, _ in sorted(row, key=lambda part: part[0])) for row in rows)
    confidence = min((s for row in rows for _, _, s in row), default=0.)
    return dict(ok=bool(rows), value=value, text=value, ocr_score=round(confidence, 4),
                line_count=len(rows))


def read_box(screen: np.ndarray, box, kind: str = "数字") -> dict:
    x, y, w, h = clip(box, screen.shape)
    crop = screen[y:y + h, x:x + w]
    text, score = ocr(prepare(crop))
    out = {"text": text, "ocr_score": score, "value": text, "ok": bool(text)}
    if kind == "数字":
        v = parse_number(text)
        out["value"], out["ok"] = v, v is not None
    return out


def label_match(screen, tpl, threshold):
    if (tpl is None or tpl.shape[0] > screen.shape[0]*1.5
            or tpl.shape[1] > screen.shape[1]*1.5):
        return dict(ok=False, rect=None, score=None)
    if np.max(np.std(tpl, axis=(0, 1))) < 1:
        h, w = tpl.shape[:2]
        if h > screen.shape[0] or w > screen.shape[1]:
            return dict(ok=False, rect=None, score=None)
        diff, _, (x,y), _ = cv2.minMaxLoc(cv2.matchTemplate(screen, tpl, cv2.TM_SQDIFF))
        rms = math.sqrt(max(0, diff)/(3*h*w))
        return dict(ok=rms <= 12, rect=(x,y,w,h), score=None, rms=round(rms, 2))
    score, rect, _ = match_multiscale(screen, tpl, threshold)
    return dict(ok=bool(rect and score >= threshold), rect=rect, score=round(float(score), 4))


def label_details(screen, labels, threshold=DEFAULT_THRESHOLD):
    return [label_match(screen, tpl, threshold) for tpl in labels]


def all_labels(screen, labels, threshold=DEFAULT_THRESHOLD):
    return bool(labels) and all(label_match(screen, t, threshold)["ok"] for t in labels)
