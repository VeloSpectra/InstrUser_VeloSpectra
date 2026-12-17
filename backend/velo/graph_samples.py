# SPDX-License-Identifier: GPL-3.0-only
"""从一次图形读数选取原始采样点。统计量始终使用完整分辨率。"""
import re

import numpy as np

from .registers import LIMIT
from .objects import numeric_input

CURVE = ("X值数组", "Y值数组")
MAP = ("X轴数组", "Y轴数组", "强度值表格", "有效性表格")
RAW_TYPES = {name: ("数值表格" if name.endswith("表格") else "数值数组") for name in CURVE + MAP}


def limits(props, contour):
    def count(key, default):
        raw = props.get(key)
        s = str(raw).strip() if raw is not None else ""
        if not s:
            return default
        if not re.fullmatch(r"[0-9]+", s) or len(s) > 12 or not 1 <= int(s) <= LIMIT:
            raise ValueError(f"{key}须为 1 至 {LIMIT} 的整数")
        return int(s)

    nx = count("X采样点数", 256 if contour else 1024)
    ny = count("Y采样点数", 256) if contour else 1
    if nx * ny > LIMIT:
        raise ValueError(f"X、Y 采样点数的乘积不能超过 {LIMIT}")
    return nx, ny


def fill_value(props):
    mode = props.get("无效像素处理") or "报错"
    if mode == "报错":
        return None
    if mode != "填指定值":
        raise ValueError("未知的无效像素处理方式")
    raw = str(props.get("无效填充值", "")).strip()
    if numeric_input(raw):
        return float(raw.replace(",", "."))
    raise ValueError("请指定有限数值作为无效像素填充值")


def _indices(size, limit):
    if not size:
        raise ValueError("没有可用的图形采样点")
    if limit == 1:
        return np.array([size // 2])
    # 包含首尾点。每个索引只选一次，不插值，不补点。
    return np.linspace(0, size-1, min(size, limit)).round().astype(np.intp)


def samples(c, props):
    contour = "z" in c
    nx, ny = limits(props, contour)
    x, y = np.asarray(c["x"], float), np.asarray(c["y"], float)
    ix = _indices(len(x), nx)
    if not contour and len(x) != len(y):
        raise ValueError("谱图 X、Y 长度不一致")
    iy = _indices(len(y), ny) if contour else ix
    x, y = x[ix], y[iy]
    if not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise ValueError("图形包含无效的坐标或读数")
    data = dict(x=x.tolist(), y=y.tolist())
    if contour:
        z = np.asarray(c["z"], float)
        if z.shape != (len(c["y"]), len(c["x"])):
            raise ValueError("强度值表格与坐标轴尺寸不一致")
        data["z"] = z[np.ix_(iy, ix)]
    return data


def output(data, qty, props):
    if qty in ("X值数组", "X轴数组"):
        return data["x"]
    if qty in ("Y值数组", "Y轴数组"):
        return data["y"]
    z = data["z"]
    ok = np.isfinite(z)
    if qty == "有效性表格":
        return ok.astype(int).tolist()
    if qty != "强度值表格":
        raise ValueError("未知的图形数据出口")
    fill = fill_value(props)
    if not ok.all():
        if fill is None:
            r, c = np.unravel_index(ok.argmin(), ok.shape)
            raise ValueError(f"强度表有 {int((~ok).sum())} 个无效点，首个在第 {r+1} 行第 {c+1} 列。"
                             "请关闭图中标记、核对色表，或在输出对象中指定填充值")
        z = np.where(ok, z, fill)
    return z.tolist()
