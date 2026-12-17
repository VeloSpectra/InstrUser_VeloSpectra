# SPDX-License-Identifier: GPL-3.0-only
"""Typed data blocks. Each operation has one result and zero to three inputs."""
from datetime import datetime
import math
import statistics
import time

from . import registers

N, B, S, A, T, V = "数值", "布尔", "文本", "数值数组", "数值表格", "可选"
TITLES = {"array_op": "数组", "table_op": "表格", "stats": "统计", "logic": "逻辑",
          "select_value": "选择器", "string_op": "字符串", "convert": "类型转换", "time_op": "时间"}
# Result type, then (input label, type, optional default). Absent defaults require a wire.
OPS = {
    "array_op": {
        "创建数组": [A, ("长度", N, 1), ("初值", N, 0)],
        "数组长度": [N, ("数组", A)],
        "取元素": [N, ("数组", A), ("索引", N, 1)],
        "截取数组": [A, ("数组", A), ("起始", N, 1), ("长度", N, 1)],
        "拼接数组": [A, ("数组 A", A), ("数组 B", A)],
        "插入元素": [A, ("数组", A), ("索引", N, 1), ("元素", N, 0)],
        "删除元素": [A, ("数组", A), ("起始", N, 1), ("长度", N, 1)]},
    "table_op": {
        "创建表格": [T, ("行数", N, 1), ("列数", N, 1), ("初值", N, 0)],
        "取元素": [N, ("表格", T), ("行号", N, 1), ("列号", N, 1)],
        "提取行": [A, ("表格", T), ("行号", N, 1)],
        "提取列": [A, ("表格", T), ("列号", N, 1)],
        "转置": [T, ("表格", T)],
        "纵向合并": [T, ("上表", T), ("下表", T)],
        "横向合并": [T, ("左表", T), ("右表", T)]},
    "stats": {op: [N, ("数组", A)] for op in
              ("最大值", "最小值", "平均值", "标准差", "样本标准差", "求和")},
    "logic": {"AND": [B, ("A", B), ("B", B)], "OR": [B, ("A", B), ("B", B)],
              "NOT": [B, ("A", B)], "XOR": [B, ("A", B), ("B", B)]},
    "select_value": {"选择": [V, ("条件", B), ("真值", V), ("假值", V)]},
    "string_op": {
        "拼接文本": [S, ("文本 A", S), ("文本 B", S, "")],
        "分割文本": [S, ("文本", S), ("分隔符", S, ","), ("第几段", N, 1)],
        "查找文本": [N, ("文本", S), ("查找", S)],
        "替换文本": [S, ("文本", S), ("查找", S), ("替换为", S, "")],
        "格式化": [S, ("模板", S, "读数 {}"), ("数值", N), ("小数位", N, 2)]},
    "convert": {"数值转文本": [S, ("数值", N)], "文本转数值": [N, ("文本", S)],
                "布尔转数值": [N, ("布尔", B)], "数值转布尔": [B, ("数值", N)]},
    "time_op": {"当前时间": [N], "本地时间文本": [S], "启动计时器": [N], "读取计时器": [N],
                "时间差": [N, ("结束秒", N), ("开始秒", N)]},
}


def spec(t, d):
    options = OPS[t]
    op = d.get("op", next(iter(options)))
    if not isinstance(op, str) or op not in options:
        raise ValueError("未知处理方式")
    kind = d.get("resultType", N)
    if t == "select_value" and kind not in (N, S, B, A, T):
        raise ValueError("选择器数据类型无效")
    out, *args = options[op]
    return op, kind if out == V else out, [(label, kind if tp == V else tp, *default)
                                              for label, tp, *default in args]


def slots(t, d):
    args = spec(t, d)[2]
    return ["" if d.get("fixed"+str(i)) is True else a[0] for i, a in enumerate(args)]


def value(arg, raw):
    label, kind = arg[:2]
    if kind == S and (not isinstance(raw, str) or len(raw) > registers.LIMIT):
        raise ValueError(f"{label}需要不超过 100000 字的文本")
    if kind in (A, T) and not isinstance(raw, list):
        raise ValueError(f"{label}需要{kind}")
    v = registers.convert({"name": label, "props": {"数据类型": kind, "初始值": []}}, raw)
    if label in ("长度", "行数", "列数", "索引", "起始", "行号", "列号", "第几段"):
        if not v.is_integer() or not 1 <= v <= registers.LIMIT:
            raise ValueError(f"{label}需要 1 至 100000 的整数")
        return int(v)
    if label == "小数位":
        if not v.is_integer() or not 0 <= v <= 15:
            raise ValueError("小数位需要 0 至 15 的整数")
        return int(v)
    if label in ("分隔符", "查找") and not v:
        raise ValueError(f"{label}不能为空")
    if label == "模板" and "{}" not in v:
        raise ValueError("模板需要包含 {}")
    return v


def validate(t, d, connected):
    op, _, args = spec(t, d)
    for i, arg in enumerate(args):
        if d.get("fixed"+str(i)) is True:
            if i in connected or arg[1] in (A, T):
                raise ValueError(f"{arg[0]}的固定值设置无效")
            value(arg, d.get("arg"+str(i)))
        elif i not in connected:
            raise ValueError(f"{arg[0]}需要连线或固定值")
    if op in ("启动计时器", "读取计时器") and not str(d.get("timer", "计时器1")).strip():
        raise ValueError("请填写计时器名称")


def _limit(size):
    if size > registers.LIMIT:
        raise ValueError("结果超过 100000 个元素或字符")


def evaluate(t, d, read, timers, clock):
    """计算一个数据处理框（数组、表格、统计、逻辑、文本、转换、时间和计时器）的结果。"""
    op, _, args = spec(t, d)

    def get(i):
        raw = d.get("arg"+str(i)) if d.get("fixed"+str(i)) is True else read(i)
        return value(args[i], raw)

    vals = [get(i) for i in range(len(args))]
    if t == "select_value":
        return vals[1] if vals[0] else vals[2]
    a, b, c = (vals + [None]*3)[:3]
    if t == "array_op":
        if op == "创建数组":
            return [b]*a
        if op == "数组长度":
            return len(a)
        if op == "拼接数组":
            _limit(len(a)+len(b))
            return a+b
        if op == "插入元素":
            _limit(len(a)+1)
            if b > len(a)+1:
                raise ValueError("插入位置越界")
            return a[:b-1]+[c]+a[b-1:]
        if op == "取元素":
            return a[registers.position(b, "index", len(a))]
        if b+c-1 > len(a):
            raise ValueError("指定区间超出数组长度")
        return a[b-1:b-1+c] if op == "截取数组" else a[:b-1]+a[b-1+c:]
    if t == "table_op":
        if op == "创建表格":
            _limit(a*b)
            return [[c]*b for _ in range(a)]
        if op == "取元素":
            row = a[registers.position(b, "row", len(a))]
            return row[registers.position(c, "column", len(row))]
        if op == "提取行":
            return a[registers.position(b, "row", len(a))]
        if op == "提取列":
            j = registers.position(b, "column", len(a[0]) if a else 0)
            return [r[j] for r in a]
        if op == "转置":
            return [list(r) for r in zip(*a)]
        if not a or not b:
            return a or b
        _limit(len(a)*len(a[0])+len(b)*len(b[0]))
        if op == "纵向合并":
            if len(a[0]) != len(b[0]):
                raise ValueError("纵向合并要求列数相同")
            return a+b
        if len(a) != len(b):
            raise ValueError("横向合并要求行数相同")
        return [r+s for r,s in zip(a,b)]
    if t == "stats":
        if not a and op != "求和":
            raise ValueError("空数组无法统计")
        if op == "样本标准差" and len(a) < 2:
            raise ValueError("样本标准差至少需要两个元素")
        return {"平均值": statistics.mean, "最大值": max, "最小值": min, "标准差": statistics.pstdev,
                "样本标准差": statistics.stdev, "求和": math.fsum}[op](a)
    if t == "logic":
        return {"AND": a and b, "OR": a or b, "NOT": not a, "XOR": a != b}[op]
    if t == "string_op":
        if op == "拼接文本":
            _limit(len(a)+len(b))
            return a+b
        if op == "分割文本":
            parts = a.split(b)
            if c > len(parts):
                raise ValueError("分段序号越界")
            return parts[c-1]
        if op == "查找文本":
            return a.find(b)+1
        if op == "格式化":
            b, c = "{}", f"{b:.{c}f}"
        _limit(len(a)+a.count(b)*(len(c)-len(b)))
        return a.replace(b,c)
    if t == "convert":
        if op == "数值转文本":
            return str(int(a)) if a.is_integer() else str(a)
        if op == "文本转数值":
            return value(("文本中的数值", N), a)
        return bool(a) if op == "数值转布尔" else int(a)
    if op == "当前时间":
        return time.time()
    if op == "本地时间文本":
        return datetime.now().isoformat(" ", timespec="milliseconds")
    if op == "时间差":
        return a-b
    name = str(d.get("timer", "计时器1")).strip()
    now = clock()
    if op == "启动计时器":
        timers[name] = now
    if name not in timers:
        raise ValueError(f"计时器「{name}」尚未启动")
    return now-timers[name]
