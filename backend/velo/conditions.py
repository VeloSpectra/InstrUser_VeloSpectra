# SPDX-License-Identifier: GPL-3.0-only
"""条件的静态检查与运行时比较。OCR 的宽松数字提取只用于图像读数。"""
from __future__ import annotations

import math
import re
from fractions import Fraction

from .objects import numeric_input, ObjError

NUM_OPS = ("≥", ">", "=", "≠", "<", "≤", "在范围内")
BOOL_OPS = ("=", "≠")
TEXT_OPS = ("等于", "不等于", "包含")


def number(raw):
    if not numeric_input(raw):
        raise ValueError(f"「{raw}」不是完整的有限数值")
    return float(str(raw).replace(",", "."))


def bounds(raw):
    text = str(raw).strip()
    # 有明确分隔符时允许小数逗号，同时兼容旧文件的逗号分隔。
    parts = re.split(r"[~～，]|\s+-\s+", text)
    if len(parts) == 1:
        parts = text.split(",")
    if len(parts) != 2:
        raise ValueError("范围应填写两个边界，格式为 最小~最大")
    lo, hi = map(number, parts)
    if lo > hi:
        raise ValueError("范围下限不能大于上限")
    return lo, hi


def boolean(raw):
    from .controls import binary
    if isinstance(raw, (int, float)) and raw in (0, 1):
        return bool(raw)
    try:
        return bool(binary(raw))
    except ObjError as exc:
        raise ValueError("布尔条件请选择开启或关闭") from exc


def absolute_tolerance(raw):
    if raw in (None, ""):
        return 0.0
    value = float(str(raw).replace(",", ".")) if numeric_input(raw) else math.nan
    if not math.isfinite(value) or value < 0:
        raise ValueError("比较容差必须是非负有限数值")
    return value


def check(leaf, left, right=None, lamp=False):
    """预检时未声明类型的旧寄存器保留动态判断，已知类型必须一致。"""
    op = leaf.get("cmp", "≥")
    rhs = leaf.get("rhs", "预设值")
    if rhs not in ("预设值", "输出参数"):
        raise ValueError("比较值来源无效")
    allowed = {"数值": NUM_OPS, "文本": TEXT_OPS, "布尔": BOOL_OPS}.get(left, NUM_OPS + TEXT_OPS)
    if lamp:
        allowed = TEXT_OPS[:2]
    if op not in allowed:
        raise ValueError(f"{left or '条件'}不能用“{op}”比较，请重新选择比较方式")
    if left not in ("布尔", "文本") and op in NUM_OPS and op != "在范围内":
        absolute_tolerance(leaf.get("tolerance"))
    if rhs == "输出参数":
        if op == "在范围内":
            raise ValueError("范围比较需要预设的最小值和最大值")
        if left and right and left != right:
            raise ValueError(f"条件两侧类型不一致（{left}与{right}）")
        return
    raw = leaf.get("value")
    if raw is None or not str(raw).strip():
        raise ValueError("缺少比较值")
    if op == "在范围内":
        bounds(raw)
    elif left == "布尔":
        boolean(raw)
    elif op in NUM_OPS:
        number(raw)


def compare(a, b, op, lamp=False, *, tolerance=None):
    """比较读数 a 和设定值 b。文本、布尔、数值各用自己的运算符，数值比较支持绝对容差。"""
    if isinstance(a, str):
        if not isinstance(b, str) or op not in TEXT_OPS:
            raise ValueError("文本条件需要文本比较值和文本比较方式")
        x, y = (a, b) if lamp else (a.strip(), b.strip())
        if op == "包含":
            return y in x if lamp else y.casefold() in x.casefold()
        return x == y if op == "等于" else x != y
    if isinstance(a, bool):
        if op not in BOOL_OPS:
            raise ValueError("布尔条件只支持等于和不等于")
        return (a == boolean(b)) == (op == "=")
    if not math.isfinite(a) or op not in NUM_OPS:
        raise ValueError("数值条件的读数或比较方式无效")
    if op == "在范围内":
        lo, hi = bounds(b)
        return lo <= a <= hi
    v = number(b)
    tol = absolute_tolerance(tolerance)
    # 先判定唯一的大小关系，六个运算符共用同一结果。容差边界按十进制比较。
    order = 0 if a == v else (-1 if a < v else 1)
    if order and tol and abs(Fraction(str(a)) - Fraction(str(v))) <= Fraction(str(tol)):
        order = 0
    return {"≥": order >= 0, ">": order > 0, "=": order == 0, "≠": order != 0,
            "<": order < 0, "≤": order <= 0}[op]
