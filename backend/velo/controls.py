# SPDX-License-Identifier: GPL-3.0-only
"""截图控件的读数、输入和回读，不包含流程分支。"""
import contextlib
import json
import logging
import math
import statistics
from collections import Counter
from decimal import Decimal, localcontext

import cv2
import numpy as np

from . import capture, inputq, vision, window
from .objects import ActionCancelled, CANCEL_LIMIT, CANCEL_WAIT, ConfirmFailed, ObjError, P, RefreshInput, numeric_input, num
from .monitoring import check_sampling


def number(v):
    if not numeric_input(v) or abs(Decimal(str(v).strip().replace(",", ".")).as_tuple().exponent) > 1000:
        raise ObjError(f"不是有效数值「{v}」")
    return Decimal(str(v).strip().replace(",", "."))


def integer(o, name, default=1, lower=1):
    n = number(P(o, name, default))
    if n != int(n) or not lower <= n <= 100000:
        raise ObjError(f"{name}必须是 {lower} 至 100000 的整数")
    return int(n)


def numeric_text(o, value):
    """按仪器范围和步进得到实际发送文本，预检和执行共用。"""
    if kind_of(o, True) == "滑块":
        return slider_text(value, scale_spec(o))
    x = number(P(o, "默认值") if value is None or value == "" else value)
    lo, hi, step = (number(P(o, k)) if P(o, k) is not None else None
                    for k in ("最小值", "最大值", "步进值"))
    if lo is not None and hi is not None and lo > hi:
        raise ObjError("最小值不能大于最大值")
    if lo is not None:
        x = max(x, lo)
    if hi is not None:
        x = min(x, hi)
    if step is not None:
        if step <= 0:
            raise ObjError("步进值必须大于零")
        # number 限制整数部分至 309 位、小数部分至 1000 位。用精确余数判断中点。
        with localcontext() as ctx:
            ctx.prec = 1320
            origin = lo if lo is not None else Decimal(0)
            distance = x - origin
            count, rem = divmod(distance, step)
            if rem:
                if abs(rem) * 2 >= step:
                    count += 1 if distance > 0 else -1
                x = origin + count * step
                if hi is not None and x > hi:
                    x -= step
    return format(x, "E" if P(o, "显示格式") == "科学计数法" else "f")


def radio_grid(o):
    """单选组用分号分列、换行分行。没有分号时沿用旧版每行一个选项。"""
    text = P(o, "选项", "")
    if P(o, "数据类型") != "单选" or not (";" in text or "；" in text):
        return None
    return [[cell.strip() for cell in row.replace("；", ";").split(";")]
            for row in text.strip().splitlines()]


def option_names(o):
    grid = radio_grid(o)
    if grid is None:
        names = [s.strip() for s in P(o, "选项", "").splitlines() if s.strip()]
    else:
        cols = integer(o, "列数", len(grid[0]))
        names = []
        for i, row in enumerate(grid, 1):
            if len(row) != cols:
                raise ObjError(f"单选组第 {i} 行应有 {cols} 列，实际 {len(row)} 列")
            for j, name in enumerate(row, 1):
                if not name:
                    raise ObjError(f"单选组第 {i} 行第 {j} 列未填写选项")
                names.append(name)
    if len(set(names)) != len(names):
        raise ObjError("选项名称重复")
    return names


def radio_shape(o):
    """老工程只存排列，新工程按从左到右、从上到下的顺序编号。"""
    names = option_names(o)
    props = o.get("props") or {}
    if "行数" not in props and "列数" not in props:
        grid = radio_grid(o)
        if grid is not None:
            rows, cols = len(grid), len(grid[0])
        else:
            rows, cols = (len(names), 1) if P(o, "排列") == "纵向" else (1, len(names))
    else:
        if P(o,"行数") is None or P(o,"列数") is None:
            raise ObjError("请填写单选组行数和列数")
        rows, cols = integer(o, "行数"), integer(o, "列数")
    if rows * cols > 100000:
        raise ObjError("单选组最多支持 100000 个选项")
    if not names or rows * cols != len(names):
        raise ObjError(f"单选组 {rows} 行 × {cols} 列，须填写 {rows * cols} 个不重复的选项，当前 {len(names)} 个")
    return rows, cols


def radio_cells(o, width, height):
    rows, cols = radio_shape(o)
    if rows > height or cols > width:
        raise ObjError("单选组范围小于行列数，请重新框选整组")
    # 坐标和识别区域使用相同的分界，避免宽高不能整除时出现重叠。
    for row in range(rows):
        for col in range(cols):
            yield (col * width // cols, row * height // rows,
                   (col + 1) * width // cols, (row + 1) * height // rows)


def scale_spec(o):
    """返回左右端读数。自动模式的端值只能在取得仪器截图后确定。"""
    mode = P(o, "数值模式", "比例")
    if mode == "比例":
        return Decimal(0), Decimal(1)
    if mode == "手动填写范围":
        left, right = (number(P(o, key)) for key in ("左端值", "右端值"))
        if left == right:
            raise ObjError("左端值与右端值不能相同")
        return left, right
    if mode != "自动读取刻度":
        raise ObjError("滑块与进度条数值模式无效")
    field = "输入框位置" if P(o, "数据类型") == "滑块" else "框位置"
    ticks = P(o, field + "_ticks", {})
    tick = ticks.get("scale") if isinstance(ticks, dict) else None
    off = P(o, field + "_offset")
    if not tick or not off:
        raise ObjError("请在行程上方或下方框选刻度数字，包含左右端值")
    for rect in (tick, off):
        if not isinstance(rect, dict) or any(type(rect.get(k)) not in (int, float) or
                not abs(rect[k]) <= 2**31-1 for k in ("dx", "dy", "w", "h")) or min(rect["w"], rect["h"]) <= 0:
            raise ObjError("刻度或行程区域无效，请重新框选")
    if tick["dy"] < off["dy"] + off["h"] and off["dy"] < tick["dy"] + tick["h"]:
        raise ObjError("刻度区应位于行程上方或下方，不要包含轨道")
    return None


def scale_rect(o, box):
    field = "输入框位置" if P(o, "数据类型") == "滑块" else "框位置"
    off, tick = P(o, field+"_offset"), P(o, field+"_ticks")["scale"]
    x, y, w, _ = box
    scale = w / off["w"]
    return (x + round((tick["dx"]-off["dx"])*scale), y + round((tick["dy"]-off["dy"])*scale),
            round(tick["w"]*scale), round(tick["h"]*scale))


def scale_limits(ctx, o, img, box):
    """返回滑块或进度条左右两端代表的数值。自动模式下读取刻度数字并校验它们与行程线性对应。"""
    ends = scale_spec(o)
    if ends is None:
        rect = scale_rect(o, box)
        if min(rect[2:]) < 1 or rect != vision.clip(rect, img.shape):
            raise ObjError("刻度数字超出截图范围")
        ctx.verify_regions(img, rect)
        ticks = vision.axis_ticks(img, rect, "x", strict=True)
        if len(ticks) < 2:
            raise ObjError("未读到完整的左右端刻度，请检查选区或手动填写范围")
        x, _, w, _ = box
        a, b = ticks[0][0], ticks[-1][0]
        margin = max(5, min(w * .12, rect[3] * 2))
        if b <= a or abs(a-x) > margin or abs(b-(x+w-1)) > margin:
            raise ObjError("左右端刻度与行程不对应，请检查选区或手动填写范围")
        left, right = number(ticks[0][1]), number(ticks[-1][1])
        if left == right:
            raise ObjError("左右端刻度不能相同")
        prev = Decimal(-1)
        for pos, val in ticks:
            fraction = (number(val)-left)/(right-left)
            if fraction <= prev or abs(float(fraction)-(pos-a)/(b-a)) > .05:
                raise ObjError("刻度数字与线性位置不一致，请核对数字、正负号和选区")
            prev = fraction
        ends = left, right
        if getattr(ctx, "trace", None):
            ctx.trace.mark(rect, "label", "刻度数字")
    if getattr(ctx, "trace", None) and P(o,"数值模式","比例") != "比例":
        ctx.trace.row("刻度范围", f"左端 {ends[0]}，右端 {ends[1]}")
    return ends


def slider_text(value, ends):
    n = number(value)
    if ends is not None:
        n = min(max(n, min(ends)), max(ends))
    return format(n, "f")


def binary(v):
    val = str(v).lower().strip()
    if val in ("1", "开", "开启", "是", "true", "on", "选中"):
        return 1
    if val in ("0", "关", "关闭", "否", "false", "off", "未选中"):
        return 0
    raise ObjError("开关只接受开启、关闭或对应的布尔值 1、0")


def list_rows(o, paired=False):
    """保留原行号，配对时禁止独立压缩各列。"""
    for row, raw in enumerate(o.get("values") or [], 1):
        value = "" if raw is None else str(raw).strip()
        if value:
            yield row, value
        elif paired:
            raise ObjError(f"配对列表第 {row} 行为空，请补齐或同步删除各列对应行")


def validate_choice_list(o):
    """先检查即将使用的整张值列表，防止中途才发现已删除的选项。"""
    kind = kind_of(o, True)
    if kind not in ("开关", "下拉", "单选"):
        return
    names = set(option_names(o)) if kind != "开关" else set()
    for row, value in list_rows(o):
        if kind == "开关":
            try:
                binary(value)
            except ObjError as exc:
                raise ObjError(f"值列表第 {row} 行需要选择开启或关闭") from exc
        elif value not in names:
            raise ObjError(f"值列表第 {row} 行的「{value}」不在选项中，请重新选择")


def sample(ctx, o, name):
    img = ctx.img(o, name + "_label")
    if img is None:
        img = ctx.img(o, name)
    if img is None:
        raise ObjError(f"请提供{name}")
    return img


def state(ctx, o, crop):
    # 使用颜色和像素差，避免纯色模板及仅颜色不同的按钮误判。
    errors = []
    for key in ("关闭图", "开启图"):
        ref = cv2.resize(sample(ctx, o, key), (crop.shape[1], crop.shape[0]))
        errors.append(float(np.sqrt(np.mean((ref.astype(np.float32) - crop) ** 2))))
    if min(errors) > 40 or abs(errors[0] - errors[1]) <= 1:
        raise ObjError("无法确定开关状态，请检查两张状态图和框选范围")
    return int(errors[1] < errors[0])


def slider_mode(o):
    mode = P(o, "输入方式", "点击")
    if mode not in ("点击", "拖动"):
        raise ObjError("滑块输入方式无效")
    if mode == "拖动" and not (P(o, "滑块图_label") or P(o, "滑块图")):
        raise ObjError("拖动前请框选滑块图")
    return mode


def match_control(ctx, crop, tpl, name, *, unique):
    score, rect, scale = vision.match_multiscale(crop, tpl, ctx.threshold)
    if not rect or score < ctx.threshold:
        raise ObjError(f"没有找到{name}，请检查框选区域")
    if unique:
        x, y, w, h = rect
        if scale != 1:
            tpl = cv2.resize(tpl, (w, h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
        # 仅检查与最佳结果不重叠的候选，避免同一控件的相邻响应。
        for part in (crop[:, :x], crop[:, x+w:], crop[:y], crop[y+h:]):
            if part.shape[0] >= h and part.shape[1] >= w:
                other, _ = vision.match_template(part, tpl)
                if other >= max(ctx.threshold, score - .04):
                    raise ObjError(f"匹配到多个{name}，请重新框选以区分目标")
    return rect


def slider_thumb(ctx, o, crop, *, unique):
    rect = match_control(ctx, crop, sample(ctx, o, "滑块图"), "滑块", unique=unique)
    if rect[2] >= crop.shape[1]:
        raise ObjError("滑块图不能覆盖整个行程")
    return rect


def progress(ctx, o, crop, img=None, box=None):
    ratio = _progress_fraction(ctx, o, crop)
    mode = P(o, "数值模式", "比例")
    if mode == "比例":
        return ratio
    if mode == "自动读取刻度" and (img is None or box is None):
        raise ObjError("读取刻度需要包含行程和刻度数字的完整截图")
    left, right = scale_limits(ctx, o, img, box)
    return float(left + Decimal(str(ratio)) * (right-left))


def _progress_fraction(ctx, o, crop):
    width = crop.shape[1]
    drag = P(o, "数据类型") == "滑块" and slider_mode(o) == "拖动"
    if drag or P(o, "识别方式") == "滑块图形":
        r = slider_thumb(ctx, o, crop, unique=drag)
        return r[0] / (width - r[2])
    try:
        color = np.array(list(bytes.fromhex(P(o, "填充颜色", "#0080ff").lstrip("#")))[::-1], dtype=float)
    except ValueError as exc:
        raise ObjError("填充颜色无效") from exc
    mask = np.linalg.norm(crop.astype(float) - color, axis=2) <= 30
    return float(np.count_nonzero(mask.mean(axis=0) >= 0.5) / width)


def table_shape(o):
    rows, cols = integer(o, "行数"), integer(o, "列数")
    if rows * cols > 100000:
        raise ObjError("表格超过 100000 个单元格")
    return rows, cols


def table_values(o, value):
    """每次列表迭代传一张表，接受二维 JSON、制表符文本和旧版 1×1 数字。"""
    rows, cols = table_shape(o)
    if isinstance(value, str) and value.lstrip().startswith("["):
        try:
            data = json.loads(value, parse_int=str, parse_float=str)
        except (ValueError, RecursionError) as exc:
            raise ObjError("表格的二维数组格式无效") from exc
    elif isinstance(value, list):
        data = value
    else:
        data = [row.split("\t") for row in str(value).splitlines()]
    if len(data) != rows or any(not isinstance(row, list) or len(row) != cols for row in data):
        raise ObjError(f"需要完整的 {rows} 行 × {cols} 列数值表，请检查值列表")
    result = []
    for r, row in enumerate(data, 1):
        converted = []
        for c, raw in enumerate(row, 1):
            try:
                converted.append(format(number(raw), "f"))
            except ObjError as exc:
                raise ObjError(f"表格第 {r} 行第 {c} 列需要有效数值") from exc
        result.append(converted)
    return result


def table_text(grid):
    return "\r\n".join("\t".join(str(x) for x in row) for row in grid)


def table_cell(box, shape, r, c):
    x, y, width, height = box
    rows, cols = shape
    if rows > height or cols > width:
        raise ObjError("表格框选范围过小，请框选完整的数据区")
    left, top = width*c//cols, height*r//rows
    return x+left, y+top, width*(c+1)//cols-left, height*(r+1)//rows-top


def read_table(o, img, box):
    shape = table_shape(o)
    result = []
    for r in range(shape[0]):
        row = []
        for c in range(shape[1]):
            inputq.check()
            rect = table_cell(box, shape, r, c)
            value = vision.read_box(img, rect, "数字")
            if not value["ok"] or not math.isfinite(value["value"]):
                raise ObjError(f"表格第 {r+1} 行第 {c+1} 列读数失败")
            row.append(value["value"])
        result.append(row)
    return result


def button_confirm(o):
    if kind_of(o, True) not in ("数字", "文本", "滑块", "表格") or P(o, "确认方式") != "按钮命令":
        return False
    if not P(o, "确认按钮_label"):
        raise ObjError("选择按钮命令后，请在所属页面框选确认按钮")
    return True


def confirmation_rect(ctx, o, frame, box, expected=None):
    """定位输入对象的确认按钮。给出 expected 时只在原位置复核，否则要求全图唯一匹配。"""
    template = ctx.img(o, "确认按钮_label")
    if template is None:
        raise ObjError("请重新框选确认按钮")
    if expected is not None:
        # 移入后可能高亮，只在已确认的位置复核，绝不重新搜索到另一个同名按钮。
        x, y, w, h = expected
        if template.shape[:2] != (h, w):
            template = cv2.resize(template, (w, h), interpolation=cv2.INTER_AREA if w < template.shape[1] else cv2.INTER_CUBIC)
        current = frame[y:y+h, x:x+w]
        score, region = vision.match_template(current, template)
        # 悬停高亮或反色时按原位置的文字轮廓复核，灰掉的按钮不能放行。
        if (region is None or cv2.cvtColor(current, cv2.COLOR_BGR2GRAY).std()
                < cv2.cvtColor(template, cv2.COLOR_BGR2GRAY).std() * .48
                or (score < ctx.threshold and not vision.same_content(current, template))):
            raise ObjError("确认按钮位置或图形发生变化")
        rect = expected
    else:
        ref = P(o, "确认按钮_rects", {}).get("crop")
        rect = vision.exact_patch(frame, template, ref)
        if rect is None:
            try:
                rect = match_control(ctx, frame, template, "确认按钮", unique=True)
            except ObjError:
                # 上次写入后确认按钮仍带键盘焦点框。
                rect = vision.focus_variant(frame, template, ctx.threshold, ref)
                if rect is None:
                    raise
    x, y, w, h = rect
    bx, by, bw, bh = box
    if bx <= x+w//2 < bx+bw and by <= y+h//2 < by+bh:
        raise ObjError("确认按钮中心落在输入框内，请重新框选")
    ctx.verify_regions(frame, rect)
    return rect


def _first_click(h, pos, **kw):
    """写入的第一下点击。发出前被取消时仪器尚未收到任何输入，交给上层重新定位后重试。"""
    try:
        inputq.click(h, *pos, **kw)
    except inputq.Cancelled as exc:
        raise ActionCancelled(str(exc)) from exc


def press_confirmation(ctx, o, inst, loc, target):
    """在写入窗口内重新识别按钮。确认过程不导航，不重发输入。"""
    hwnd, image, origin, box, _ = loc
    page = ctx.page_of(o)

    def recheck():
        inputq.check()
        ctx.require_action(inst)
        ctx.check_target(inst, hwnd)
        snapshot = ctx.menu_state.snapshot(hwnd)
        frame, bounds, front = capture.grab_window(hwnd, False, guard=True)
        if not front or bounds[:2] != origin[:2] or frame.shape != image.shape:
            raise ObjError("输入窗口发生变化")
        if not ctx._visible_match(page, hwnd, frame, snapshot):
            raise ObjError("输入页面已改变")
        rect = confirmation_rect(ctx, o, frame, box, target)
        overlay = ctx.menu_state.frame_overlay(hwnd, snapshot, frame)
        if overlay and overlay.covers(rect):
            raise ObjError("确认按钮被菜单遮挡")
        ctx.menu_state.verify(hwnd, snapshot)

    try:
        inputq.sleep(.08)
        x, y, w, h = target
        retries = max(0, int(getattr(ctx, "retries", 0)))
        for attempt in range(retries + 1):
            recheck()
            try:
                inputq.click(hwnd, origin[0]+x+w//2, origin[1]+y+h//2, before_commit=recheck)
                break
            except inputq.Cancelled as exc:
                # 确认按钮的点击没有发出。画面复核通过后再点一次，不会重复确认。
                if attempt >= retries:
                    raise
                ctx.say("warn", f"「{o['name']}」确认按钮{exc}，等鼠标静止后重试（第 {attempt + 1} 次）")
                inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)
        if getattr(ctx, "trace", None):
            ctx.trace.row("确认按钮", "已单击一次", True)
    except (ObjError, inputq.InputError, window.win32gui.error, capture.win32ui.error,
            RuntimeError, OSError, cv2.error) as exc:
        raise ConfirmFailed(f"已写入，按钮确认失败：{exc}。请核实实际状态，未自动重试") from exc


def write_table(ctx, o, inst, loc, data, verify, tolerance, button):
    """把二维数据写进表格（整表粘贴或逐格输入），按需点确认按钮并逐格回读校验。失败后不重试。"""
    h, _, org, box, _ = loc
    shape = table_shape(o)
    method = P(o, "写入方式", "整表粘贴")
    if method not in ("整表粘贴", "逐格写入"):
        raise ObjError("未知的表格写入方式")
    key = {"回车": "enter", "Tab": "tab"}.get(P(o, "确认方式", "回车"))
    r = c = 0
    try:
        initial = window.window_rect(h)
        def select_cell(row, col):
            inputq.check()
            ctx.check_target(inst, h)
            if window.window_rect(h) != initial:
                raise ObjError("仪器窗口移动，已停止写表")
            x, y, w, ht = table_cell(box, shape, row, col)
            inputq.click(h, org[0] + x + w//2, org[1] + y + ht//2)

        if method == "整表粘贴":
            select_cell(0, 0)
            inputq.paste_table(h, table_text(data))
        else:
            for r, row in enumerate(data):
                for c, value in enumerate(row):
                    select_cell(r, c)
                    inputq.keys(h, "end", "shift+home", "delete")
                    inputq.type_text(h, value)
                    if key:
                        inputq.keys(h, key)
        if button is not None:
            press_confirmation(ctx, o, inst, loc, button)
        inputq.move_away(h)
    except (inputq.InputError, window.win32gui.error, ObjError) as exc:
        where = f"第 {r+1} 行第 {c+1} 列" if method == "逐格写入" else ""
        raise ObjError(f"「{o['name']}」{method}{where}失败：{exc}。请检查实际表格，未重试") from exc

    if not verify:
        return
    inputq.sleep(.4)
    actual = read_once(ctx, o, inst, True)
    if getattr(ctx, "trace", None):
        ctx.trace.readback(actual)
    for r, row in enumerate(data):
        for c, expected in enumerate(row):
            got = actual[r][c]
            if abs(number(got) - number(expected)) > tolerance:
                raise ObjError(f"「{o['name']}」第 {r+1} 行第 {c+1} 列回读 {got}，"
                               f"期望值 {expected}，未重复写入")


def locate(ctx, o, inst, inp):
    h, img, org, box = ctx._locate_box(o, inst, "输入框位置" if inp else "框位置")
    x, y, w, ht = box
    if w < 1 or ht < 1 or tuple(box) != vision.clip(box, img.shape):
        raise ObjError("控件框超出截图范围")
    return h, img, org, box, img[y:y+ht, x:x+w]


def kind_of(o, inp):
    form = P(o, "形式", "输出框")
    kind = P(o, "数据类型", "数字") if inp or form == "输出框" else form
    return "开关" if kind == "复选" else kind  # 兼容 1.2.0 的旧对象


def text_settings(o):
    """独立文本框的读取范围。旧对象保持原来的单行识别。"""
    mode = P(o, "文本模式", "单行文本")
    if mode in ("单行文本", "多行文本"):
        return mode, None
    if mode == "最后一行":
        return mode, 1
    if mode != "最后 N 行":
        raise ObjError("不支持的文本模式")
    raw = str(P(o, "读取行数", 5)).strip()
    if not raw.isascii() or not raw.isdigit() or len(raw) > 12 or not 1 <= int(raw) <= 100000:
        raise ObjError("读取行数须为 1 至 100000 的整数")
    return mode, int(raw)


def read_once(ctx, o, inst, inp=False, location=None):
    kind = kind_of(o, inp)
    if kind == "页面状态":
        page = ctx.page_of(o)
        if not page:
            raise ObjError("未指定页面")
        return ctx.page_status(page, inst)
    h, img, _, box, crop = location or locate(ctx, o, inst, inp)
    snapshot = ctx.menu_state.snapshot(h)
    value = _read_crop(ctx, o, kind, img, box, crop, inp=inp)
    ctx.menu_state.verify(h, snapshot)
    return value


def _read_crop(ctx, o, kind, img, box, crop, *, inp=False):
    """按对象类型从已定位的值框读出当前值：表格、开关、滑块、单选、指示灯、文本或数字。"""
    if kind == "表格":
        return read_table(o, img, box)
    if kind == "开关":
        return state(ctx, o, crop)
    if kind in ("滑块", "进度条"):
        return progress(ctx, o, crop, img, box)
    if kind == "图像特征":
        return int(vision.all_labels(crop, [sample(ctx, o, "目标图")], ctx.threshold))
    if kind == "单选":
        names = option_names(o)
        marker = sample(ctx, o, "选中标记图")
        cells = radio_cells(o, crop.shape[1], crop.shape[0])
        selected = [names[i] for i, (x0, y0, x1, y1) in enumerate(cells)
                    if vision.all_labels(crop[y0:y1, x0:x1], [marker], ctx.threshold)]
        if len(selected) != 1:
            raise ObjError("不能唯一识别单选组的选中标记")
        return selected[0]
    if kind == "指示灯":
        if not P(o, "颜色列表"):
            raise ObjError("未设置指示灯颜色列表")
        r = vision.read_lamp(img, box, P(o, "颜色列表"), num(P(o, "颜色容差"), 25))
    elif kind == "文本" and not inp:
        mode, tail = text_settings(o)
        r = (vision.read_box(img, box, "文本") if mode == "单行文本"
             else vision.read_text_lines(crop, tail))
    else:
        r = vision.read_box(img, box, "数字" if kind == "数字" else "文本")
    if getattr(ctx, "trace", None):
        ctx.trace.raw(r)
    if not r["ok"]:
        if r.get("line_count") == 0:
            raise ObjError(f"「{o['name']}」框选区域内没有识别到非空文字行")
        raise ObjError(f"「{o['name']}」无法读取（{r['text']}）")
    return r["value"]


def output_settings(o, source=None):
    """将旧版混合选项拆成两项，也适用于未经编辑器保存的工程。"""
    props = dict(o.get("props") or {})
    if source is not None and not (P(o, "读取方式") or P(o, "稳定判据")):
        for key in ("读取方式", "读取次数", "读取间隔(ms)", "读取容差", "下限", "上限"):
            props[key] = P(source, key)
    settings = {"props": props}
    mode = P(settings, "读取方式", "单次读取" if P(o, "稳定判据") else "连续一致")
    rule = P(o, "稳定判据")
    auto = P(o, "采样方式", "流程" if source is not None else "自动") == "自动"
    numeric = kind_of(source or o, source is not None) in ("数字", "滑块", "进度条")
    if mode in ("连续一致", "容差内一致", "范围校验"):
        if auto and not rule:
            rule = mode
            if mode == "容差内一致":
                props["允许误差"] = P(settings, "读取容差", 0)
            elif mode == "连续一致" and numeric and number(P(o, "允许误差", 0)) != 0:
                rule = "容差内一致"
            props["稳定次数"] = P(o, "稳定次数", P(settings, "读取次数", 2))
            props["采样间隔(ms)"] = P(o, "采样间隔(ms)", P(settings, "读取间隔(ms)", 200))
        mode = "单次读取"
    rule = (rule or "不判断") if auto else "不判断"
    if source is not None and not numeric:
        if mode in ("多次平均", "中位数"):
            mode = "单次读取"
        if rule in ("范围校验", "容差内一致"):
            rule = "连续一致"
    if mode not in ("单次读取", "多数表决") and not (numeric and mode in ("多次平均", "中位数")):
        raise ObjError("输出类型不支持此读取方式")
    if rule not in ("不判断", "连续一致") and not (numeric and rule in ("容差内一致", "范围校验")):
        raise ObjError("输出类型不支持此稳定判据")
    return settings, mode, rule


def run_steps(ctx, steps):
    """前台读取同步执行。后台调度器直接推进同一个生成器，等待时释放线程。"""
    while True:
        try:
            delay = next(steps)
        except StopIteration as done:
            return done.value
        wait = ctx.trace.wait if getattr(ctx, "trace", None) else getattr(ctx, "read_wait", inputq.sleep)
        wait(delay)


def read_series(ctx, o, inst, inp=False, source=None):
    return run_steps(ctx, series_steps(ctx, o, inst, inp, source))


def series_steps(ctx, o, inst, inp=False, source=None):
    """生成器：按读取方式和稳定判据多次采样，产出每次采样前需要等待的秒数，最后返回读数。"""
    target = source or o
    from_input = inp or source is not None
    if from_input and P(target, "允许读取当前值") != "是":
        raise ObjError("输入对象未允许读取当前值")
    if inp:
        return (yield from batch_steps(ctx, o, inst, True, P(o, "读取方式", "连续一致")))
    settings, mode, rule = output_settings(o, source)
    repeated = rule in ("连续一致", "容差内一致")
    count = integer(settings, "稳定次数", 2, 2) if repeated else 1
    interval = integer(settings, "采样间隔(ms)", 500, 0) if repeated else 0
    if rule == "范围校验":
        lo, hi = number(P(settings, "下限")), number(P(settings, "上限"))
        if lo > hi:
            raise ObjError("范围校验的下限不能大于上限")
    if rule == "容差内一致":
        tolerance = number(P(settings, "允许误差", 0))
        if tolerance < 0:
            raise ObjError("允许误差不能为负数")
    for idx in range(count):
        if idx:
            yield interval / 1000
        result = yield from batch_steps(ctx, target, inst, from_input, mode, settings)
        if getattr(ctx, "trace", None):
            ctx.trace.batch(result)
        if rule == "范围校验" and not lo <= number(result) <= hi:
            raise ObjError(f"读数 {result} 超出校验范围")
        if rule == "连续一致":
            if not idx:
                first = result
            elif result != first:
                raise ObjError("连续采样结果不一致")
        if rule == "容差内一致":
            value = number(result)
            low = min(low, value) if idx else value
            high = max(high, value) if idx else value
            if high - low > tolerance:
                raise ObjError("连续采样结果超出允许误差")
    return result


def batch_steps(ctx, o, inst, inp, mode, output=None):
    """生成一个采样结果。读取间隔只在本次采样内部使用。"""
    settings = output or o
    count = 1 if mode in ("单次读取", "范围校验") else integer(settings, "读取次数", 2, 2)
    interval = integer(settings, "读取间隔(ms)", 200, 0) if count > 1 else 0
    values = []
    numeric = kind_of(o, inp) in ("数字", "表格", "滑块", "进度条")
    for idx in range(count):
        if idx:
            yield interval / 1000
        check_sampling()
        values.append(read_once(ctx, o, inst, inp))
        check_sampling()
        if getattr(ctx, "trace", None):
            ctx.trace.sample(values[-1])
    if kind_of(o, inp) == "表格":
        if output is not None:
            return combine_reads(settings, [table_text(grid) for grid in values], mode, False)
        rows, cols = table_shape(o)
        result = []
        for r in range(rows):
            row = []
            for c in range(cols):
                try:
                    row.append(combine_reads(o, [grid[r][c] for grid in values], mode, True))
                except ObjError as exc:
                    raise ObjError(f"表格第 {r+1} 行第 {c+1} 列：{exc}") from exc
            result.append(row)
        return table_text(result)
    return combine_reads(o, values, mode, numeric)


def combine_reads(o, values, mode, numeric):
    count = len(values)
    if mode == "范围校验":
        if not number(P(o, "下限")) <= number(values[0]) <= number(P(o, "上限")):
            raise ObjError(f"读数 {values[0]} 超出校验范围")
    if mode == "多数表决":
        v, n = Counter(values).most_common(1)[0]
        if n * 2 <= count:
            raise ObjError("没有超过半数的一致读数")
        return v
    if numeric:
        if mode == "多次平均":
            return statistics.mean(values)
        if mode == "中位数":
            return statistics.median(values)
        if mode == "容差内一致":
            tol = number(P(o, "读取容差", 0))
            if tol < 0 or number(max(values)) - number(min(values)) > tol:
                raise ObjError("连续读数超出允许误差")
            return values[-1]
    if any(v != values[0] for v in values):
        raise ObjError("连续读数不一致")
    return values[-1]


def menu_bounds(o, box):
    """值框在屏幕中的当前位置和尺寸决定菜单搜索范围。"""
    r = P(o, "展开列表范围")
    if r is None:
        return None
    try:
        x, y, w, h = box
        sx, sy = w / r["refW"], h / r["refH"]
        area = x + round(r["dx"]*sx), y + round(r["dy"]*sy), round(r["w"]*sx), round(r["h"]*sy)
        if min(area[2:]) < 2 or sx <= 0 or sy <= 0:
            raise ValueError
        return area
    except (TypeError, ValueError, KeyError, OverflowError, ZeroDivisionError) as exc:
        raise ObjError("下拉列表范围无效，请重新框选") from exc


def menu_region(rule, area, box, trigger, rect):
    """独立菜单按本次窗口平移。选区大小沿用值框缩放，不能为提高覆盖率而拉伸。"""
    left, top, width, height = rect
    x, y, w, h = area
    bx, by, bw, bh = box
    # 只跟随贴近值框或展开按钮的窗口，不把远处任意一个新弹窗当成列表。
    near_box = left < bx + bw and bx < left + width and top <= by + 2*bh and by <= top + height + bh
    near_trigger = left - 8 <= trigger[0] <= left + width + 8 and top - bh <= trigger[1] <= top + height + bh
    if not (near_box or near_trigger):
        return area
    if rule.get("separate") and "menuX" in rule and "menuY" in rule:
        try:
            sx, sy = bw / rule["refW"], bh / rule["refH"]
            dx, dy = round(rule["menuX"] * sx), round(rule["menuY"] * sy)
            if min(dx, dy) < 0:
                raise ValueError
            if "menuW" in rule or "menuH" in rule:
                mw, mh = round(rule["menuW"] * sx), round(rule["menuH"] * sy)
                if min(mw, mh) < 2 or dx+w > mw+1 or dy+h > mh+1:
                    raise ValueError
                # 对齐原点后比较标定窗口和新窗口的尺寸，排除形状不相符的浮窗。
                shared = min(mw, width) * min(mh, height)
                if shared < inputq.MENU_MIN_COVERAGE * max(mw*mh, width*height):
                    return None
            elif abs(left + dx - x) * 2 >= w:
                # 旧标定缺少菜单尺寸，只能在横向位置仍可确认时跟随。
                return area
            return left + dx, top + dy, w, h
        except (TypeError, ValueError, KeyError, OverflowError, ZeroDivisionError) as exc:
            raise ObjError("展开列表标定尺寸无效，请重新延时截取列表") from exc

    # 旧页面截图没有菜单内偏移。仅在近似整张菜单且横向仍对齐时跟随上下移动。
    if abs(width-w) <= bh//2 and abs(height-h) <= bh//2 and abs(left-x) <= bh//2:
        if y < top or y+h > top+height:
            return x, top + (height-h)//2, w, h
    return area


def restrict_menu(image, origin, area):
    if not area:
        return image, origin
    left, top, w, h = area
    x, y = left - origin[0], top - origin[1]
    if (x, y, w, h) != vision.clip((x, y, w, h), image.shape):
        raise ObjError("展开列表范围超出窗口，请重新标定，不会扩大搜索")
    return image[y:y+h, x:x+w], (left, top)


def option_rects(image, tpl, value, threshold):
    if tpl is None:
        words = vision.ocr_boxes(image, 2.0)
        return [rect for name, rect, conf in (vision.option_rows(words) if " " in value else words)
                if name.strip() == value and conf >= 0.6]
    score, rect, _ = vision.match_multiscale(image, tpl, threshold)
    if not rect or score < threshold:
        return []
    # 对同样大小的模板查找第二个独立位置，避免误点重复项。
    x, y, w, h = rect
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    template = cv2.resize(cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY), (w, h), interpolation=cv2.INTER_AREA)
    if template.std() < 1:
        raise ObjError("选项模板缺少可识别的文字或图案")
    scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
    scores[max(0,y-h//2):y+h//2+1, max(0,x-w//2):x+w//2+1] = -1
    if scores.max() >= threshold:
        raise ObjError("列表内有多个相似选项，请重新框选选项图")
    return [rect]


class DropdownOpening:
    def __init__(self, root, old, box, pos, region, preview, template):
        self.root, self.old, self.box, self.pos = root, old, box, pos
        self.region, self.preview, self.template = region, preview, template

    def matches(self, handle, stamp, image, threshold):
        if not inputq.menu_candidates(self.old, {handle:stamp}, self.box, self.pos, self.region):
            return False
        overlap, _ = inputq.menu_overlap(self.region(stamp.rect), stamp.rect)
        crop, _ = restrict_menu(image, stamp.rect[:2], overlap)
        if self.preview is not None:
            score, rect, _ = vision.match_multiscale(crop, self.preview, threshold)
            if rect and score >= threshold:
                return True
        return self.template is not None and len(option_rects(crop, self.template, "", threshold)) == 1


def dropdown(ctx, o, inst, h, pos, value, box):
    """展开下拉列表并选中 value。出错时只读确认列表是否已收起，无法确认则限制后续操作。"""
    from .menus import PanelSession
    session = PanelSession(ctx, o, inst)
    mark = ctx.desktop_mark() if hasattr(ctx, "desktop_mark") else None
    try:
        # 列表展开期间用户点别处会把列表关掉，所以从展开到选中始终屏蔽用户输入，不受设置开关影响。
        with inputq.guarded(inputq.inputguard.OPEN_LIMIT, force=True):
            _select_dropdown(ctx, o, inst, h, pos, value, box, session)
    except (ObjError, inputq.InputError, window.win32gui.error, capture.win32ui.error,
            capture.mss.exception.ScreenShotError, RuntimeError, OSError, cv2.error) as failure:
        # 对象测试也必须在归还焦点前收起自己展开的列表。禁止重发选择或盲按 Esc。
        closed = not session.blocked and not session.waiting and not session.stack   # 列表从未展开
        if not session.blocked and (session.waiting or session.stack):
            closed = False
            if not session.sent and not session.waiting and not session.final_started:
                try:
                    closed = session.dismiss(verify_content=True)
                except (ObjError, inputq.InputError, window.win32gui.error, capture.win32ui.error,
                        capture.mss.exception.ScreenShotError, OSError, RuntimeError, cv2.error):
                    closed = False
            if not closed and not session.sent and not session.final_started and _list_gone(ctx, h, session, mark):
                # 别的程序弹出窗口把列表顶掉了：独立列表窗口确实都不在了，按已收起处理。
                closed = True
            if not closed:
                if session.sent or ctx._running or hasattr(ctx, "menu_dispatch"):
                    session.block()
                if ctx.trace and hasattr(ctx.trace, "note"):
                    ctx.trace.note("无法确认列表已收起，请切回仪器检查并手动收起。")
            elif ctx.trace and hasattr(ctx.trace, "note"):
                ctx.trace.note("已确认下拉列表收起。")
        if closed and not session.sent and not session.final_started and (
                isinstance(failure, inputq.InputError) or hasattr(ctx, "intruders") and ctx.intruders(mark)):
            # 键鼠被打断或被新窗口顶掉，选项点击没有发出，列表已确认收起：整个下拉选择可以从头重做。
            raise ActionCancelled(str(failure)) from failure
        raise
    finally:
        session.release()


def _list_gone(ctx, h, session, mark):
    """只在期间确有别的程序的窗口出现时使用：独立列表窗口全部消失即视为已收起。页内列表无法这样确认。"""
    from .menus import gone_after_intrusion
    return bool((P(session.cmd, "展开列表范围") or {}).get("separate")) and gone_after_intrusion(ctx, session, h, mark)


def _select_dropdown(ctx, o, inst, h, pos, value, box, session):
    """下拉选择的完整过程：点击展开、确认列表窗口或页内区域、唯一定位选项、点击前多次复核、确认收起。"""
    from .menus import Interrupted, Overlay, Panel
    area = menu_bounds(o, box)
    if not area:
        raise ObjError("请先在输入对象中框选展开列表范围")
    before, org = ctx.grab(h)
    if isinstance(before, capture.ComparedFrame):
        ctx.verify_regions(before, (box[0]-org[0], box[1]-org[1], box[2], box[3]),
                           (pos[0]-org[0], pos[1]-org[1], 1, 1))
    existing = inputq.visible_menus(h)

    rule = P(o, "展开列表范围")

    def region(rect):
        return menu_region(rule, area, box, pos, rect)

    def candidate(point=None):
        visible = inputq.visible_menus(h, point)
        menus = inputq.menu_candidates(existing, visible, box, pos, region)
        if len(menus) > 1:
            raise ObjError("有多个窗口符合展开列表范围，无法唯一确认菜单")
        if not menus and visible:
            # 有独立窗口遮住部分选区时，不能把它的像素当作页面内部展开的列表。
            nearby = inputq.menu_candidates(existing, visible, box, pos)
            for item in nearby.values():
                expected = region(item.rect)
                if expected is None:
                    raise ObjError("弹窗尺寸与标定的下拉菜单不符，请核对展开列表")
                if inputq.menu_overlap(expected, item.rect)[1] > 0:
                    if item.rect[2]*item.rect[3] < area[2]*area[3]*inputq.MENU_MIN_COVERAGE:
                        raise ObjError(f"菜单覆盖率不足 {inputq.MENU_MIN_COVERAGE:.0%}。请延时截取列表，只框本次展开的候选项")
                    raise ObjError(f"独立窗口覆盖标定范围不足 {inputq.MENU_MIN_COVERAGE:.0%}，已停止选择")
        return next(iter(menus.items()), (None, None))

    session.hwnd = h
    session.root = (*org, before.shape[1], before.shape[0])
    session.initial_windows = existing
    preview = ctx.img(o, "列表预览图")
    tpl = ctx.img(o, "选项图_" + value + "_label")
    session.opening = DropdownOpening(h, existing, box, pos, region, preview, tpl)
    ctx.menu_state.opening = session.opening
    if not rule.get("separate"):
        session.overlay = Overlay(before, (), True)
        ctx.menu_state.set_overlay(h, session.overlay)
    inputq.click(h, *pos)
    session.waiting = True
    inputq.sleep(0.25)
    ctx.check_target(inst, h)
    menu, stamp = candidate()
    if not menu and rule.get("separate"):
        raise ObjError(f"未发现覆盖标定范围至少 {inputq.MENU_MIN_COVERAGE:.0%} 的独立列表窗口")

    # 独立窗口优先。仅在页面内部展开时使用本次画面与标定的列表预览。
    source = menu or h
    frame, bounds, foreground = capture.grab_window(source, activate=False)
    search = area
    if menu:
        search, ratio = inputq.menu_overlap(region(stamp.rect), bounds)
        if ratio < inputq.MENU_MIN_COVERAGE or not inputq.menu_valid(menu, h, stamp):
            raise ObjError("下拉列表窗口发生变化或可见范围不足")
    elif not foreground or frame.shape != before.shape or org != tuple(bounds[:2]):
        raise ObjError("展开菜单期间窗口移动或失去焦点")

    method = "独立菜单窗口" if menu else "固定选区（旧配置无列表预览）"
    if not menu:
        if preview is not None:
            ox, oy = org
            local_box = (box[0]-ox, box[1]-oy, box[2], box[3])
            local_trigger = (pos[0]-ox, pos[1]-oy)
            try:
                (u,v,sw,sh), score = vision.locate_inline_menu(
                    before, frame, preview, local_box, local_trigger, area[2:], ctx.threshold)
            except ValueError as exc:
                raise ObjError(str(exc)) from exc
            search = (ox+u, oy+v, sw, sh)
            method = f"页面图像匹配 {score:.1%}"
    logging.getLogger(__name__).info("列表定位 %s 原选区=%s 本次选区=%s", method, area, search)
    if getattr(ctx, "trace", None):
        ctx.trace.row("列表定位", method, True)
        ctx.trace.row("列表位移", f"X {search[0]-area[0]:+d} px，Y {search[1]-area[1]:+d} px")
    image, (left, top) = restrict_menu(frame, tuple(bounds[:2]), search)
    if not menu:
        previous, _ = restrict_menu(before, org, search)
        diff = np.any(image != previous, axis=2)
        if not diff.any():
            raise ObjError("指定范围内未检测到展开的下拉列表")

    if menu:
        # 独立列表用窗口身份和列表图双重确认，不能只凭位置屏蔽报错弹窗。
        panel = Panel(menu, bounds, frame, stamp)
        if ctx.menu_state.is_panel(menu, h, frame, ctx.threshold):
            session.register(menu, stamp, frame)
            session.confirmed.add(id(panel))
        if session.overlay is not None:
            ctx.menu_state.set_overlay(h, None)
            session.overlay = None
    else:
        panel = Panel(None, search, image, previous=previous)
        local = (left-org[0], top-org[1], image.shape[1], image.shape[0])
        session.overlay = Overlay(before, (local,), False)
        ctx.menu_state.set_overlay(h, session.overlay)
        if preview is not None:
            session.confirmed.add(id(panel))
    session.stack.append(panel)
    session.waiting = False

    def checkpoint():
        if getattr(ctx, "menu_pending", lambda: False)():
            session.interrupt()
            # 展开项已确认收起，实际选择尚未发送。返回引擎重取数据并重新定位。
            raise RefreshInput()

    if id(panel) in session.confirmed:
        checkpoint()
    rects = option_rects(image, tpl, value, ctx.threshold)
    if len(rects) != 1:
        raise ObjError(f"列表范围内「{value}」匹配到 {len(rects)} 项，已停止选择")
    x, y, w, ht = rects[0]
    if min(w, ht) < 1 or (x, y, w, ht) != vision.clip(rects[0], image.shape):
        raise ObjError("选项超出下拉列表范围")
    if not menu and not diff[y:y+ht, x:x+w].any():
        raise ObjError("匹配到的文字在展开前已存在，已停止选择")

    if menu and id(panel) not in session.confirmed:
        session.register(menu, stamp, frame)
    session.confirmed.add(id(panel))
    checkpoint()
    ctx.check_target(inst, h)
    point = left + x + w//2, top + y + ht//2
    current_menu, current_stamp = candidate(point)
    if menu and (current_menu != menu or current_stamp != stamp):
        raise ObjError("下拉菜单已关闭或位置发生变化")
    # 晚出现的菜单也要通过相同筛选，不能借用另一窗口或背景中的文字。
    if current_menu:
        active_rect = current_stamp.rect
        (mx, my, mw, mh), _ = inputq.menu_overlap(region(active_rect), active_rect)
        if not (mx <= point[0] < mx + mw and my <= point[1] < my + mh):
            raise ObjError("匹配选项不在展开的列表窗口内，已停止选择")

    def option_unchanged(current):
        if current.shape != image.shape:
            return False
        if vision.same_content(current, image):
            return True
        # 允许其他行更新，但目标整行（尤其是 10 与 100 的尾部）及唯一性必须保留。
        if not vision.same_content(current[y:y+ht], image[y:y+ht]):
            return False
        now = option_rects(current, tpl, value, ctx.threshold)
        if len(now) != 1:
            return False
        u, v, width, height = now[0]
        return u <= x + w//2 < u+width and v <= y + ht//2 < v+height

    # OCR 可能耗时，重新确认目标行和点击位置，不重发展开操作。
    latest, current, foreground = capture.grab_window(source, activate=False)
    if current != bounds or (not current_menu and not foreground):
        raise ObjError("选择前下拉列表位置或焦点发生变化")
    check, _ = restrict_menu(latest, tuple(current[:2]), search)
    if not option_unchanged(check):
        raise ObjError("选择前下拉列表内容发生变化")
    if current_menu and not menu:
        # 部分 LabVIEW 菜单直到命中测试时才可枚举。核对独立窗口本身再转移登记。
        popup, active, _ = capture.grab_window(current_menu, activate=False)
        if active != current_stamp.rect or not inputq.menu_valid(current_menu, h, current_stamp):
            raise ObjError("下拉列表窗口发生变化")
        visible, _ = restrict_menu(popup, active[:2], search)
        if not option_unchanged(visible):
            raise ObjError("独立列表与先前识别的内容不一致")
        panel.handle, panel.bounds, panel.stamp, panel.image = current_menu, active, current_stamp, popup
        session.register(current_menu, current_stamp, popup)
        ctx.menu_state.set_overlay(h, None)
        session.overlay = None
        source, bounds = current_menu, active
    checkpoint()

    def before_commit():
        # 移入可能触发重排。重新检查选中行及其他候选。
        pending = getattr(ctx, "menu_pending", lambda: False)
        if pending():
            raise Interrupted()
        ctx.check_target(inst, h)
        if candidate(point) != (current_menu, current_stamp):
            raise ObjError("鼠标移入后下拉窗口发生变化，已取消选择")
        hovered, actual, focused = capture.grab_window(source, activate=False)
        if actual != bounds or (not current_menu and not focused):
            raise ObjError("鼠标移入后下拉列表位置或焦点发生变化")
        visible, _ = restrict_menu(hovered, actual[:2], search)
        if not option_unchanged(visible):
            raise ObjError("鼠标移入后下拉列表内容发生变化，已取消选择")
        if pending():
            raise Interrupted()
        session.final_started = True

    retries = max(0, int(getattr(ctx, "retries", 0)))
    for attempt in range(retries + 1):
        try:
            inputq.click(h, *point, menu=current_menu, stamp=current_stamp, before_commit=before_commit)
            break
        except Interrupted:
            session.interrupt()
            raise RefreshInput()
        except (inputq.Cancelled, inputq.MenuCancelled) as exc:
            # 选项的点击没有发出。只是鼠标被移开时，等鼠标静止后原地再点，点击前会重新复核列表内容。
            session.final_started = False
            if attempt >= retries or not getattr(exc, "moved", False):
                # 列表或目标窗口本身变了（被关掉、被遮挡、不是原来的窗口）：不原地重试，交给外层收尾。
                raise
            ctx.say("warn", f"「{o['name']}」选择选项时{exc}，等鼠标静止后重试（第 {attempt + 1} 次）")
            inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)
    session.sent = True
    session.confirm_closed()


def thumb_highlight(before, after, rect):
    """悬停可能只改变手柄底色。手柄外不得变化，两侧边缘和内部纹理必须原位保留。"""
    x, y, w, h = rect
    if w < 6 or h < 3 or before.shape != after.shape:
        return False
    changed = np.any(before != after, axis=2)
    changed[y:y+h, x:x+w] = False
    if changed.any():
        return False

    def edges(img):
        gray = cv2.cvtColor(img[y:y+h, x:x+w], cv2.COLOR_BGR2GRAY)
        return np.abs(np.diff(gray.astype(np.int16), axis=1)) > 32

    a, b = edges(before), edges(after)
    common = a & b
    return (int(common.sum()) >= .75 * max(a.sum(), b.sum())
            and all(part.sum() >= max(2, h//3) for part in np.array_split(common, 3, axis=1)))


def check_scale_frame(ctx, o, before, frame, box, limits):
    rect = scale_rect(o, box)
    x, y, w, h = rect
    ctx.verify_regions(frame, box, rect)
    if not np.array_equal(before[y:y+h, x:x+w], frame[y:y+h, x:x+w]):
        if scale_limits(ctx, o, frame, box) != limits:
            raise ObjError("输入前刻度范围发生变化，已取消操作")


def drag_slider(ctx, o, inst, loc, value, limits=None):
    """按住手柄中心拖到目标比例位置，返回手柄可移动的像素行程。按下鼠标前复核窗口和手柄。"""
    h, img, org, box, crop = loc
    x, y, w, ht = box
    thumb = slider_thumb(ctx, o, crop, unique=True)
    tx, ty, tw, th = thumb
    travel = w - tw
    # 滑块左缘只走 w - tw 个像素，鼠标始终按住手柄中心。
    left, cy = org[0] + x + tw//2, org[1] + y + ty + th//2
    start = left + tx, cy
    end = left + round(travel * value), cy
    if getattr(ctx, "trace", None):
        ctx.trace.row("拖动坐标", f"{start} → {end}")
    if start == end:
        if getattr(ctx, "trace", None):
            ctx.trace.note("滑块已在目标位置，未按下鼠标")
        return travel

    def before_press():
        ctx.check_target(inst, h)
        frame, bounds, front = capture.grab_window(h, False, guard=True)
        if not front or bounds[:2] != org[:2] or frame.shape != img.shape:
            raise ObjError("滑块所在窗口已变化，已取消拖动")
        if limits is not None:
            check_scale_frame(ctx, o, img, frame, box, limits)
        else:
            ctx.verify_regions(frame, box)
        hovered = frame[y:y+ht, x:x+w]
        if np.array_equal(crop, hovered) or thumb_highlight(crop, hovered, thumb):
            return
        if slider_thumb(ctx, o, hovered, unique=True) != thumb:
            raise ObjError("鼠标移入后滑块位置或大小发生变化，已取消拖动")

    try:
        inputq.drag(h, start, end, before_press=before_press)
    except (window.win32gui.error, capture.win32ui.error, RuntimeError, OSError, cv2.error) as exc:
        raise ObjError(f"滑块拖动失败：{exc}") from exc
    return travel


def write_control(ctx, o, inst, value, verify):
    """写入一个输入对象：校验值、跳转页面、定位、按类型点击或输入、确认、回读校验。返回实际写入的文本。"""
    kind = kind_of(o, True)
    drag = kind == "滑块" and slider_mode(o) == "拖动"
    auto_scale = kind == "滑块" and P(o, "数值模式") == "自动读取刻度"
    confirm = button_confirm(o)
    sent = None
    if kind in ("数字", "滑块"):
        sent = numeric_text(o, value)
        if getattr(ctx, "trace", None) and str(value) != sent:
            ctx.trace.note(f"按仪器设置写入 {sent}")
        value = sent
    elif kind == "表格":
        value = table_values(o, value)
    elif kind == "开关":
        value = binary(value)
    elif kind in ("下拉", "单选"):
        names = option_names(o)
        value = str(value).strip()
        if not value or ((names or kind == "单选") and value not in names):
            raise ObjError("输入值不在选项中")
    elif kind != "文本":
        raise ObjError("未知输入类型")
    verify = verify and P(o, "回读校验", "是") == "是"
    tolerance = number(P(o, "回读误差", 0)) if verify and kind in ("数字", "表格", "滑块") else 0
    if tolerance < 0:
        raise ObjError("回读误差不能为负数")
    page = ctx.page_of(o)
    if not page:
        raise ObjError("未配置输入页面")
    revision = getattr(ctx, "handler_revision", 0)

    def checkpoint():
        interrupted = getattr(ctx, "action_checkpoint", lambda: False)()
        if getattr(ctx, "handler_revision", 0) != revision:
            raise RefreshInput()
        return interrupted

    while True:
        ctx.goto_page(page, inst)
        if checkpoint():
            continue
        loc = locate(ctx, o, inst, True)
        if kind == "滑块":
            limits = scale_limits(ctx, o, loc[1], loc[3])
            sent = slider_text(value, limits)
            span = limits[1]-limits[0]
            fraction = float((number(sent)-limits[0])/span)
            if getattr(ctx, "trace", None):
                ctx.trace.row("写入值", f"{sent}（行程 {fraction:.2%}）")
            if checkpoint():
                continue
        if getattr(ctx,"trace",None):
            ctx.trace.before_send(loc[0])
        if checkpoint():
            continue
        button = confirmation_rect(ctx, o, loc[1], loc[3]) if confirm else None
        if kind == "表格":
            return write_table(ctx, o, inst, loc, value, verify, tolerance, button)
        h, img, org, (x, y, w, ht), _ = loc
        px, py = x + w//2, y + ht//2
        if kind in ("开关", "单选"):
            try:
                current = read_once(ctx, o, inst, True, loc)
            except ObjError as exc:
                # 只是读当前状态，还没有点击。画面可能正在重绘（窗口刚被重新置前），重新定位后再读。
                raise ActionCancelled(str(exc)) from exc
            if current == value:
                if getattr(ctx, "trace", None):
                    ctx.trace.note("当前值已符合要求，未点击")
                return
        if kind == "单选":
            x0, y0, x1, y1 = list(radio_cells(o, w, ht))[names.index(value)]
            px, py = x + (x0+x1)//2, y + (y0+y1)//2
        if kind == "滑块" and not drag:
            px = x + round((w-1)*fraction)
            if verify and P(o,"回读误差") is None:
                tolerance = abs(span) / max(w-1, 1)
        if kind == "下拉":
            rects = P(o, "输入框位置_rects", {})
            anchor, trigger = rects.get("box"), rects.get("trigger")
            if trigger and anchor and trigger != anchor:  # 复用值框时沿用整数中心，避免奇数宽高产生 1 像素偏差
                px = x + round((trigger["x"] + trigger["w"]/2 - anchor["x"]) * w / anchor["w"])
                py = y + round((trigger["y"] + trigger["h"]/2 - anchor["y"]) * ht / anchor["h"])
                if not (0 <= px < img.shape[1] and 0 <= py < img.shape[0]):
                    raise ObjError("下拉展开位置超出目标窗口")
        pos = org[0]+px, org[1]+py
        ctx.check_target(inst, h)
        if not checkpoint():
            break
    # 数字和文本输入：从点击输入框到确认键连续屏蔽用户输入，避免中途被点走焦点。
    shield = inputq.guarded(2.0) if kind in ("数字", "文本") else contextlib.nullcontext()
    try:
      with shield:
        if drag:
            travel = drag_slider(ctx, o, inst, loc, fraction, limits if auto_scale else None)
            if verify and P(o, "回读误差") is None:
                tolerance = abs(span) / travel
        elif kind == "下拉":
            try:
                dropdown(ctx, o, inst, h, pos, value, (org[0]+x, org[1]+y, w, ht))
            except (window.win32gui.error, capture.win32ui.error, RuntimeError, OSError, cv2.error) as exc:
                raise ObjError(f"下拉列表读取失败：{exc}") from exc
        elif auto_scale:
            def before_click():
                ctx.check_target(inst, h)
                frame, bounds, front = capture.grab_window(h, False, guard=True)
                if not front or bounds[:2] != org[:2] or frame.shape != img.shape:
                    raise ObjError("滑块所在窗口已变化，已取消点击")
                check_scale_frame(ctx, o, img, frame, loc[3], limits)
            _first_click(h, pos, before_commit=before_click)
        else:
            _first_click(h, pos)
        if kind in ("数字", "文本"):
            try:
                inputq.keys(h, "end", "shift+home", "delete")
                inputq.type_text(h, str(value))
                key = {"回车": "enter", "Tab": "tab"}.get(P(o, "确认方式", "回车"))
                if key:
                    inputq.keys(h, key)
            except inputq.FocusLost as exc:
                # 确认键还没发出。重新点击输入框、清空后再输入一遍是安全的。
                raise ActionCancelled(str(exc)) from exc
        if button is not None:
            press_confirmation(ctx, o, inst, loc, button)
        inputq.move_away(h)
    except inputq.Cancelled as exc:
        # 滑块拖动在按下前被取消。其余点击各自处理，不会走到这里。
        raise ActionCancelled(str(exc)) from exc
    except inputq.InputError as exc:
        if drag:
            # 拖动中途被打断，鼠标键已松开。滑块设定的是绝对位置，重新找到手柄再拖一次是安全的。
            raise ActionCancelled(str(exc)) from exc
        raise ObjError(str(exc)) from exc
    if verify:
        inputq.sleep(.4)
        actual = read_once(ctx, o, inst, True)
        if getattr(ctx, "trace", None):
            ctx.trace.readback(actual)
        if kind in ("数字", "滑块"):
            value = sent
            ok = abs(number(actual) - number(value)) <= tolerance
        else:
            ok = str(actual) == str(value)
        if not ok:
            raise ObjError(f"「{o['name']}」回读 {actual} 与期望值 {value} 不一致，未重复操作")
    return sent
