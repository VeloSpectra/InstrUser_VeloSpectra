# SPDX-License-Identifier: GPL-3.0-only
"""执行引擎：在独立线程里逐框解释框图流程（Drawflow 导出格式）。

框类型与出口（与前端 NODE_TYPES 的顺序一致，output_1、output_2… 依次对应）：
  start[下一步] end[] command[下一步,失败] set_input[下一步,失败] wait[满足,超时]
  branch[是,否,读取失败] loop[循环体,完成] break[] notify[下一步] goto_page[下一步,失败]

- 每步最小间隔：执行操作类的框（除开始/结束/循环/跳出循环外）之前，距上一个操作类框结束不足该流程的
  step_interval_s 就先等待。
- 暂停/停止在框与框之间以及等待过程中生效；停止和急停会放弃正在进行的键鼠动作。
- 计时用“运行时钟”（不含暂停的时间），暂停不会让等待框超时。
"""
from __future__ import annotations

import collections
from fractions import Fraction
import json
import secrets
import logging
import os
import re
import threading
import math
import time

from . import capture, inputq, mailer, objects, vision, window, validation, registers, conditions
from .probes import ProbeTrace
from .error_ack import ErrorEvent, acknowledge
from .monitoring import MonitorHub, check_sampling, reading_time, HISTORY_LIMIT
from . import data_ops, graph_samples
from .product import user_data_dir
from .objects import P, ObjError, WindowGone, frames_differ, num

log = logging.getLogger("velo.engine")

OUTS = {"start": ["下一步"], "end": [], "command": ["下一步"], "set_input": ["下一步"],
        "wait": ["满足"], "branch": ["是", "否"], "loop": ["循环体", "完成"], "while": ["循环体", "完成"],
        "break": [], "notify": ["下一步"], "goto_page": ["下一步"],
        "stop": [], "monitor": ["触发", "达到上限"], "monitor_end": [],
        "reg_set": ["下一步"], "read_output": ["下一步"], "calc": ["下一步"], "const": [], "reg_get": ["下一步"],
        "mail_recv": ["收到"], "flow_ctl": ["下一步"], "mail_reply": ["下一步"], "go_home": ["下一步"], "error_ack": ["下一步"]}
TITLE = {"start": "开始", "end": "结束", "command": "命令", "set_input": "设置输入参数", "wait": "等待",
         "branch": "分支", "loop": "次数循环", "while": "条件循环", "break": "跳出循环", "notify": "通知", "goto_page": "跳转页面",
         "stop": "停止流程", "monitor": "监控器", "monitor_end": "监控结束", "reg_set": "写寄存器",
         "read_output": "输出参数", "calc": "计算", "const": "常数", "reg_get": "读寄存器",
         "mail_recv": "邮件接收", "flow_ctl": "流程启停", "mail_reply": "回复邮件", "go_home": "返回主页", "error_ack": "报错确认"}
# 邮件命令流程：固定名称的特殊流程，不从“开始”运行；打开远程控制后，收到标题对上的邮件就从对应的“邮件接收”框执行
MAIL_FLOW = "邮件命令"
# 错误流程使用最后一个执行出口，保留历史数据端口编号。指定监控器时仍按原恢复策略处理。
FAILABLE = {"reg_get", "reg_set", "command", "set_input", "goto_page", "go_home", "error_ack",
            "wait", "branch", "while", "flow_ctl", "read_output", "calc"}
EXEC_OPT = {"read_output", "calc", "reg_get"}   # 执行入口可连可不连的数据框
FAIL_PORTS = {"失败": "失败", "超时": "等待超时", "读取失败": "读取失败"}
LOGIC = {"start", "end", "loop", "break", "stop", "monitor", "monitor_end", "reg_set", "mail_recv", "flow_ctl", "mail_reply",
         "read_output", "calc", "reg_get"}   # 不操作仪器的框，不受每步最小间隔限制
# 端口：Drawflow 的 input_1… 先是执行入口（有的话），再是数据入口；output_1… 先是执行出口，再是数据出口
for _type, _title in data_ops.TITLES.items():
    TITLE[_type] = _title
    OUTS[_type] = ["下一步"]
    FAILABLE.add(_type)
    EXEC_OPT.add(_type)
    LOGIC.add(_type)

EXEC_IN = {k: 0 if k in ("start", "monitor", "const", "mail_recv") else 1 for k in OUTS}
DIN = {"set_input": ["值"], "reg_set": ["值"]}
# 寄存器的数据线可以传递标量、数组或表格。图形计算在“输出参数”框内完成。
DOUT = {"loop": ["循环序号"], "while": ["循环序号"], "read_output": ["数值"], "calc": ["结果"], "const": ["值"], "reg_get": ["值"],
        "mail_recv": ["数值"]}   # 邮件接收（通知的邮件正文为数值时）：邮件正文里的数
DATA_NODES = {"read_output", "calc", "const", "reg_get"}

DOUT.update({t: ["结果"] for t in data_ops.OPS})
DATA_NODES.update(data_ops.OPS)

# “计算”框：运算 → (入口数, 出口名)。入口、出口数量随运算变化
CALC = {"加 A+B": (2, ["结果"]), "减 A−B": (2, ["结果"]), "乘 A×B": (2, ["结果"]), "除 A÷B": (2, ["结果"]),
        "乘方 A^B": (2, ["结果"]), "取余数 A÷B": (2, ["商", "余数"]),
        "常用对数 lg A": (1, ["结果"]), "自然对数 ln A": (1, ["结果"]),
        "最大值 max(A,B)": (2, ["结果"]), "最小值 min(A,B)": (2, ["结果"]), "绝对值 |A|": (1, ["结果"]),
        "保留小数 A保留B位": (2, ["结果"])}
# 1.1 早期的“数学运算”框已并入“计算”框：旧运算名 → 新运算名
MATH_TO_CALC = {"A+B": "加 A+B", "A−B": "减 A−B", "A×B": "乘 A×B", "A÷B": "除 A÷B", "最大值": "最大值 max(A,B)",
                "最小值": "最小值 min(A,B)", "|A|": "绝对值 |A|", "A保留B位小数": "保留小数 A保留B位"}


CONDITION_MODES = ("满足条件", "输出满足条件")  # 兼容旧版 JSON 和脚本
COND_DIN = {"wait", "branch", "while"}
VAR_DIN = COND_DIN | {"notify", "mail_reply"}   # 旧工程未指定 nin 时默认 2


def din_names(n: dict) -> list:
    """按原编号返回入口名。条件未使用的中间编号留空，避免重排连线。"""
    t, d = n["name"], n.get("data") or {}
    if t in data_ops.OPS:
        names = data_ops.slots(t, d)
        while names and not names[-1]:
            names.pop()
        return names
    if t in ("reg_get", "reg_set"):
        return registers.inputs(t == "reg_set", d)
    if (t == "set_input" and d.get("src") != "数据输入" or
            t == "wait" and d.get("mode") not in CONDITION_MODES):
        return []
    if t in VAR_DIN:
        try:
            k = int(d.get("nin", 2))
        except (TypeError, ValueError):
            k = 2
        names = [f"数据{i + 1}" for i in range(min(8, k))]
        if t in COND_DIN:
            refs = set()
            for leaf in leaves(d.get("cond")):
                refs.add(leaf.get("ref"))
                if leaf.get("rhs") == "输出参数":
                    refs.add(leaf.get("ref2"))
            names = [label if f"@{i}" in refs else "" for i, label in enumerate(names, 1)]
            while names and not names[-1]:
                names.pop()
        return names
    if t == "calc":
        return ["A", "B"][:CALC.get(d.get("op") or "加 A+B", (2, []))[0]]
    return DIN.get(t, [])


def dout_names(n: dict) -> list:
    """数据框的数据出口名称（输出参数框和计算框随设置变化）。"""
    t, d = n["name"], n.get("data") or {}
    if t == "reg_get":
        return [d.get("access") if d.get("access") not in (None, "整体") else "值"]
    if t == "loop" and d.get("mode") != "固定次数":
        return ["循环序号", *[f"当前值 {i+1}" for i, _ in enumerate(d.get("refs") or [])]]
    if t == "read_output":
        return qtys_of(d)
    if t == "calc":
        return CALC.get(d.get("op") or "加 A+B", (2, ["结果"]))[1]
    return DOUT.get(t, [])


GRAPH_FORMS = ("谱图", "康托图")   # 读出一组数据、再在输出参数框里算出各个量的形式


def qtys_of(d: dict, form: str = "谱图") -> list:
    """输出参数框（谱图、康托图）选的计算量，每个量一个数据出口。"""
    return list(d.get("qtys") or [d.get("qty") or ("最大值" if form == "康托图" else "峰值")])   # 纯数据框：不在执行顺序里，被用到时才计算


def monitor_limit(raw):
    """空白沿用默认值。字符串按十进制整数解析，避免浮点截断和溢出。"""
    if raw is None or isinstance(raw, str) and not raw.strip():
        return 1000
    if isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw.strip()):
        raw = int(raw)
    if type(raw) is not int or raw <= 0:
        raise ValueError("最大触发次数必须是正整数")
    return raw


def error_port(n):
    t = n["name"]
    if t in FAILABLE and (n.get("data") or {}).get("errmon") == "errorFlow":
        return len(OUTS[t]) + len(dout_names(n)) + 1
    return None


def constant_value(d):
    """旧工程默认自动推断。显式文本保留前导零和空格。"""
    kind = d.get("valueType") or "自动"
    if kind in ("数值数组", "数值表格"):
        raw = d.get("value")
        if not isinstance(raw, list):
            raise ValueError("请在常数框中填写数组或表格")
        return registers.convert({"name": "常数", "props": {"数据类型": kind, "初始值": raw}}, raw)
    raw = str(d.get("value", ""))
    if kind == "文本":
        return raw
    if not raw.strip():
        raise ValueError("缺少常数")
    if kind == "布尔":
        from .controls import binary
        return bool(binary(raw))
    if kind == "数值":
        if not objects.numeric_input(raw):
            raise ValueError("需要有限数值常数，请检查格式及浮点数范围")
        return float(raw.replace(",", "."))
    if kind != "自动":
        raise ValueError("未知常数类型")
    v = raw.strip()
    if re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", v):
        if not objects.numeric_input(v):
            raise ValueError("数值常数超出范围")
        return float(v)
    return v


def display_result(v):
    if isinstance(v, list) and v and isinstance(v[0], list) and len(v)*len(v[0]) > 48:
        return f"{len(v)} × {len(v[0])} 数值表格"
    if isinstance(v, list) and len(v) > 32:
        return f"{len(v)} 项数值数组"
    return fmt(v) if not isinstance(v, str) or len(v) <= 512 else v[:512]+"…"


def fmt(v) -> str:
    """数值写成文字：整数不带小数点，其它最多 10 位有效数字。"""
    if isinstance(v, bool):
        return "开启" if v else "关闭"
    if isinstance(v, list):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else f"{v:.10g}"
    return str(v)


def decimal_divmod(a: float, b: float) -> tuple[float, float]:
    """按输入值的十进制表示准确求整商及余数，商向下取整，非零余数与除数同号。"""
    q, r = divmod(Fraction(str(a)), Fraction(str(b)))
    return float(q), float(r)


class Stopped(Exception):
    pass


_BUSY = object()   # 数据出口正在计算（用于发现数据连线成环）


class RunError(Exception):
    """流程本身配错了或无法继续（出口没连线、窗口关闭等），停止运行。"""


class ReadFail(Exception):
    pass


def leaves(g: dict) -> list[dict]:
    if not g:
        return []
    return [x for i in g["items"] for x in leaves(i)] if "items" in g else [g]


def exec_linked(n: dict) -> bool:
    """数据框的执行入口有没有连线（连了：执行到才读取/计算；没连：被用到时才读取/计算）。"""
    return bool((((n.get("inputs") or {}).get("input_1") or {}).get("connections")))


class ConditionTimeout(ReadFail):
    pass


class MailEnd(Exception):
    """邮件命令的出错处理走到了“结束”：放弃这条命令（不停止正在运行的流程）。"""


class LoopState:
    """只存参数列表，按当前序号取值，避免物化整个笛卡尔积。"""
    def __init__(self, node, label, total, refs=(), lists=(), paired=True):
        self.node, self.label, self.total, self.i = node, label, total, -1
        self.refs, self.lists, self.paired = refs, lists, paired
        self.deadline, self.next_check = math.inf, 0
        self.produced = set()

    @property
    def progress(self):
        return f"{self.i + 1}/{self.total}" if self.total is not None else str(self.i + 1)

    @property
    def current(self):
        if self.total is None or not 0 <= self.i < self.total:
            return {}
        if self.paired:
            return {ref: values[self.i] for ref, values in zip(self.refs, self.lists)}
        index, values = self.i, {}
        for ref, column in reversed(list(zip(self.refs, self.lists))):
            index, j = divmod(index, len(column))
            values[ref] = column[j]
        return {ref: values[ref] for ref in self.refs}


class ConditionReader:
    @staticmethod
    def _graph_interval(o):
        return max(0.1, num(P(o, "采样间隔(ms)"), 500) / 1000)

    def _mon_hit(self, m: dict, crash_only: bool, cache=None) -> str | None:
        """监控器的触发条件是否成立；成立返回说明。读取寄存器或仪器状态，不动鼠标键盘。"""
        d, ctx = m["d"], self.ctx
        trig = d.get("trig", "页面出现")
        if trig == "流程触发":   # 只由流程框出错触发
            return None
        if crash_only and not (trig == "报错对象" and d.get("err") in ctx.objs
                               and P(ctx.objs[d["err"]][0], "触发类型") == "崩溃"):
            return None
        try:
            if trig == "页面出现":
                o, inst = ctx.get(d.get("page"), "page")
                return f"页面「{o['name']}」出现" if ctx.find_page(o, inst, quiet=True) else None
            if trig == "图形稳定":
                g = m["graph"]
                # 排队处理期间继续计时，用户暂停期间冻结。一次有效采样只判断一次。
                if self.clock() + self._handler_time < g.get("next", 0):
                    return None
                interval = 0.5
                o, inst = ctx.get(d.get("ref"), "output")
                interval = self._graph_interval(o)
                cur = ctx.graph_frame(o, inst, g.setdefault("box", {}))
                now = self.clock() + self._handler_time
                if cur is None:
                    m["graph"] = {"next": now + interval}
                    return None
                g.update(next=now + interval, interval=interval)
                if frames_differ(g.get("prev"), cur):
                    g["since"] = now
                g["prev"] = cur
                stable = num(P(o, "稳定时间(秒)"), 5)
                return f"「{o['name']}」已稳定 {stable:g} 秒" if now - g["since"] >= stable else None
            if trig in CONDITION_MODES:
                return "满足条件" if self._cond(d.get("cond") or {}, cache if cache is not None else {}) else None
            if trig == "报错对象":
                o, inst = ctx.get(d.get("err"), "error")
                hit = self.errwatch.check(o, inst)
                return f"报错「{o['name']}」：{hit}" if hit else None
        except (ObjError, ReadFail, WindowGone):
            if trig == "图形稳定":
                # 采样中断后重新计时，保留重试间隔，避免等待期间忙循环。
                m["graph"] = {"next": self.clock() + self._handler_time + interval}
            if cache is not None:
                raise
            return None
        return None

    def _read(self, oid: str, cache: dict):
        """读一个输出参数（本次判断内只读一次）。谱图、康托图不能直接用在条件里。"""
        if oid in cache:
            v = cache[oid]
        else:
            o, inst = self.ctx.get(oid, "output")
            if P(o, "形式", "输出框") in GRAPH_FORMS:
                raise RunError(f"「{o['name']}」是{P(o, '形式')}，不能直接用在条件里：用“输出参数”框算出数值，再用虚线连过来")
            try:
                v = self.ctx.read_output(o, inst)
                self._record_parameter(oid, v, "读取")
            except (ObjError, TimeoutError, window.win32gui.error) as e:
                v = ReadFail(str(e))
            cache[oid] = v
        if isinstance(v, ReadFail):
            raise v
        return v

    def _cond(self, g: dict, cache: dict, nid: str | None = None) -> bool:
        # 前台直接在 _leaf 中读取。只有后台采样器会在叶节点间交还线程。
        try:
            next(self._condition_steps(g, cache, nid))
        except StopIteration as done:
            return done.value
        raise RuntimeError("前台条件判断意外进入异步读取")

    def _condition_steps(self, g, cache, nid, sample=None):
        if g and "items" in g:
            items = g["items"]
            if not items:
                raise RunError("条件组不能为空")
            stop_on = g.get("logic") == "或"
            for item in items:
                matched = yield from self._condition_steps(item, cache, nid, sample)
                if matched == stop_on:
                    return stop_on
            return not stop_on
        if not g:
            raise RunError("条件不能为空")
        if sample:
            yield from sample(g)
        return self._leaf(g, cache, nid)

    def _condition_source(self, ref, cache, nid):
        """按本次运行的对象编号解析条件两侧。直接读取寄存器不会触发仪器采样。"""
        if ("deadline", nid) in cache and self.clock() >= cache["deadline", nid]:
            raise ConditionTimeout("条件采样超时")
        if not ref:
            raise RunError("条件里有一项未选择比较对象")
        if ref.startswith("@"):
            if nid is None:
                raise RunError("监控器的条件不能用数据输入")
            index = int(ref[1:]) - 1
            value = self._din(nid, index, cache)
            conn = cache.get(("connection", nid, index))
            source = self.nodes[str(conn["node"])] if conn else None
            if source and source["name"] == "read_output":
                value = self._condition_output(source["data"]["ref"], value)
            return value, self._dname(nid, index), None
        if ref in self.regs:
            value = self.regs[ref]
            name = "寄存器 / " + self.reg_names.get(ref, ref)
            if isinstance(value, list):
                raise RunError(f"「{name}」为数组或表格，条件需要单个值")
            return value, name, None
        o, _ = self.ctx.get(ref, "output")
        return self._condition_output(ref, self._read(ref, cache)), o["name"], P(o, "形式")

    def _condition_output(self, ref, value):
        from .controls import kind_of
        o, _ = self.ctx.get(ref, "output")
        src = P(o, "回读来源")
        if src and src in self.ctx.objs:
            o, _, kind = self.ctx.objs[src]
            form = kind_of(o, kind == "input")
        else:
            form = kind_of(o, False)
        return conditions.boolean(value) if form in ("开关", "图像特征", "页面状态") else value

    def _condition_rhs(self, leaf, cache, nid):
        if leaf.get("rhs") == "输出参数":
            value, name, _ = self._condition_source(leaf.get("ref2"), cache, nid)
            return value, f"{name}({value if isinstance(value, float) else fmt(value)})"
        value = leaf.get("value", "")
        return value, str(value)

    def _leaf(self, l: dict, cache: dict, nid: str | None = None) -> bool:
        op = l.get("cmp", "≥")
        try:
            a, name, form = self._condition_source(l.get("ref"), cache, nid)
            b, rhs_txt = self._condition_rhs(l, cache, nid)
            tolerance = l.get("tolerance") if op != "在范围内" and not isinstance(a, (bool, str)) else None
            result = conditions.compare(a, b, op, form == "指示灯", tolerance=tolerance)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ReadFail(f"条件比较失败：{exc}") from exc
        lhs = str(a) if isinstance(a, float) else fmt(a)
        note = f"（绝对容差 {tolerance}）" if tolerance not in (None, "") else ""
        self.say("info", f"{name}={lhs} {op} {rhs_txt}{note} → {'成立' if result else '不成立'}")
        return result

def compound_condition(group):
    items = group.get("items", ())
    return group.get("logic") == "或" or len(items) > 1 or any(compound_condition(item) for item in items)


def monitor_refs(data):
    if data.get("trig") not in CONDITION_MODES:
        return ()
    return tuple(dict.fromkeys(ref for leaf in leaves(data["cond"])
                               for ref in (leaf.get("ref"), leaf.get("ref2") if leaf.get("rhs") == "输出参数" else None)
                               if ref))


class MonitorReader(ConditionReader):
    """每个监控器独占图像缓存和采样进度，不持有运行引擎或其执行栈。"""
    def __init__(self, ctx, monitor, hub, reg_names):
        from .errwatch import ErrWatch
        self.hub = hub
        self.ctx = ctx.monitor_copy()
        self.errwatch = ErrWatch(self.ctx)
        self.monitor = {"d": monitor["d"], "graph": {}}
        self.graph = monitor["d"].get("trig") == "图形稳定"
        self.clock = hub.clock
        self._handler_time = 0.
        self.reg_names = reg_names
        refs = monitor_refs(monitor["d"])
        self.registers = [r for r in refs if r in reg_names]
        self.values = {}
        self.readings = []

    def say(self, *args):
        # 日志与 UI 状态统一在执行线程提交。
        pass

    def _sample_leaf(self, leaf):
        for ref in (leaf.get("ref"), leaf.get("ref2") if leaf.get("rhs") == "输出参数" else None):
            if not ref or ref in self.values:
                continue
            if ref in self.reg_names:
                continue
            if self.values:
                yield 0.  # 每个输出独立计算单次读取期限。
            check_sampling()
            obj, inst = self.ctx.get(ref, "output")
            self.values[ref] = yield from self.ctx.output_steps(obj, inst)
            stamp = reading_time()
            check_sampling()
            self.readings.append((ref, self.values[ref], stamp))

    def sample(self, *, final=False):
        self.values = {}
        self.readings.clear()
        self.error = None
        if final and self.graph:
            # 区间末帧必须重新读取，沿用已有的稳定起点和上一帧。
            self.monitor["graph"].pop("next", None)
        try:
            d = self.monitor["d"]
            if d.get("trig") in CONDITION_MODES:
                self.regs = self.hub.register_snapshot(self.registers) if self.registers else {}
                hit = yield from self._condition_steps(d["cond"], self.values, None, self._sample_leaf)
                return "满足条件" if hit else None
            reason = self._mon_hit(self.monitor, False, self.values)
            if reason and d.get("trig") == "报错对象":
                return ErrorEvent(reason, d["err"], self.errwatch.matched_popup)
            return reason
        except (ObjError, WindowGone, ReadFail, OSError, window.win32gui.error,
                capture.win32ui.error, vision.cv2.error, RuntimeError) as exc:
            if self.graph:
                self.monitor["graph"] = {}
            self.error = str(exc) or type(exc).__name__
            return None


class Engine(ConditionReader):
    def __init__(self, log_dir: str | None = None):
        """建立引擎。log_dir 为空时不写运行日志，寄存器也不落盘（测试用）。"""
        self.log_dir = log_dir
        path = os.path.join(user_data_dir(), "registers.sqlite3") if log_dir else None
        self.register_store = registers.RegisterStore(path)
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self.logs: list[dict] = []
        self.seq = 0
        self.ctx = None
        self.hotkey_error = None
        # 远程控制（邮件命令）：收到的命令排队，由执行线程在流程的空隙里（或没有流程时）执行
        self.remote: dict | None = None
        self.mailq: collections.deque = collections.deque()
        self._halted = inputq.emergency   # 跨流程锁存，只能由本地复位
        self._remote_epoch = 0
        self._L = threading.RLock()   # 保护 _busy / mailq 的派发
        self._busy = False           # 执行线程是否在工作（运行流程或执行邮件命令）
        self._next_flow = None       # 邮件命令安排启动的流程
        self._main_active = False
        self.nodes, self.module, self.interval, self._next_cfg = {}, {}, 1.0, None
        self.mail_probes = ProbeTrace({}, MAIL_FLOW)
        self._reset_state()

    # ------------------------------------------------------------ 状态与日志

    def _reset_state(self) -> None:
        """把一次运行的全部状态恢复为初始值。每次启动流程前调用。"""
        self.status = "idle"         # idle running paused finished stopped error
        self.flow_name = None
        self.main_probes = ProbeTrace({}, None)
        self.constants = {}
        self.timers = {}
        self.breakpoints = frozenset()
        self.break_at = None
        self.trace = collections.deque(maxlen=128)
        self.trace_id = 0
        self.node = None
        self.error = None
        self.loops: list[LoopState] = []
        self.values: dict[str, dict] = {}  # 框图数据端点的当前结果
        self._parameters = collections.deque(maxlen=HISTORY_LIMIT)
        self._history_start = self.seq
        self.started = None
        self.step_mode = False
        self._paused_total = 0.0
        self._paused_at = None
        self._logfile = None
        self.in_handler = False
        self._last_end = None
        self._last_mon = 0.0
        self._hub = None
        self._external = {}
        self._dirty = set()
        self._reg_watch = {}
        self._handler_time = 0.0
        self._monitor_queue = collections.deque()
        self._monitor_seen = set()
        self._monitor_started = None
        self._monitor_id = None
        self._crash_only = False
        self.mons = []
        self._fail_why = None
        self.regs: dict[str, object] = {}
        self.reg_names: dict[str, str] = {}
        self._trigger = None          # 当前监控流程的触发说明和触发时的截图
        self._notify_last = {}        # 通知 id → 上次发送时间（防刷屏）
        self._next = {}  # 参数列表成功写入次数
        self.latch: dict = {}         # 连进执行顺序的数据框：框号 → 上次执行时的结果
        self._latching = None
        self.in_mail = False          # 正在执行邮件命令
        self._mail = None             # 当前邮件命令 {nid, msg, value}
        self._stop_after = self._pause_after = False   # 邮件命令要求：处理完后停止/暂停流程
        self._t0c = 0.0
        self._main_node = None

    def say(self, level: str, msg: str, **extra) -> None:
        with self.lock:
            self.seq += 1
            e = {"seq": self.seq, "t": time.strftime("%H:%M:%S"), "level": level, "msg": msg, "node": self.node, **extra}
            self.logs.append(e)
            del self.logs[:-3000]
        getattr(log, "warning" if level in ("warn", "error") else "info")(msg)
        if self._logfile:
            try:
                with open(self._logfile, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{level}] {msg}\n")
            except OSError:
                pass

    def snapshot(self, since: int = 0) -> dict:
        """返回界面轮询用的运行状态。日志和参数记录只包含序号大于 since 的部分。"""
        with self.lock:
            logs = [e for e in self.logs if e["seq"] > since]
            seq = self.seq
            start = self._history_start
            parameters = [e for e in self._parameters if e["seq"] > since]
            trace = list(self.trace)
        return {
            "break_at": self.break_at, "trace": trace,
            "probes": [self.main_probes.snapshot(), self.mail_probes.snapshot()],
            "emergency": self._halted.is_set(), "busy": self._busy,
            "status": self.status, "flow": self.flow_name, "node": self.node, "error": self.error,
            "step_mode": self.step_mode, "started": self.started, "hotkey_error": self.hotkey_error,
            "loops": [] if not self.ctx else [
                {"node": l.node, "label": l.label, "round": l.i + 1, "total": l.total,
                 "values": {self.ctx.name(k): v for k, v in l.current.items()}}
                for l in self.loops],
            "parameters": sorted(parameters, key=lambda e: e["order"]), "history_start": start,
            "values": list(self.values.values()), "logs": logs, "seq": seq, "in_handler": self.in_handler,
            "monitors": [{"id": m["id"], "active": m["active"], "count": m["count"], "max": m["max"], "done": m["done"]}
                         for m in self.mons],
            "monitor_id": self._monitor_id,
            "monitor_queue": self._pending_monitors(),
            "registers": [{"id": k, "name": self.reg_names.get(k, k), "value": v} for k, v in self.regs.items()],
            "main_active": self._main_active, "in_mail": self.in_mail,
            "remote": {"on": bool(self.remote), "host": (self.remote or {}).get("host"), "every": (self.remote or {}).get("every"),
                       "cmds": (self.remote or {}).get("names", []), "queue": len(self.mailq)},
        }

    def _menu_dispatch(self):
        self._check()
        if not self.in_handler and not self.in_mail and self._pending_monitors():
            self._dispatch_monitors()
        self._check()

    def _pending_monitors(self):
        pending = [event[0]["id"] for event in tuple(self._monitor_queue)]
        hub = self._hub
        if hub and not self.in_mail:
            with hub.cv:
                pending.extend(mid for mid, _ in hub.requests if mid not in pending)
        return pending

    def _record_parameter(self, oid, value, kind, stamp=None):
        """按实际完成时间记录每次成功读写。seq 仅用于界面增量拉取。"""
        order, t = stamp or reading_time()
        o, inst = self.ctx.get(oid)
        if isinstance(value, (list, str)):
            value = display_result(value)
        with self.lock:
            if kind == "读取" and (self._stop.is_set() or self._halted.is_set()):
                raise Stopped()
            self.seq += 1
            self._parameters.append(dict(seq=self.seq, order=order, t=t, id=oid, name=o["name"],
                                         inst=inst["name"], kind=kind, value=value))

    # ------------------------------------------------------------ 控制

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, config: dict, flow: str, start_node: str | None = None, step: bool = False) -> None:
        with self._L:
            self._require_ready()
            if self._busy:
                raise RuntimeError("已有流程在运行（或正在执行邮件命令），请先停止")
            start_node = self._prepare(config, flow, start_node, step)
            self._busy = True
            self.thread = threading.Thread(target=self._worker, args=(("flow", start_node),), daemon=True, name="engine")
            self.thread.start()

    def _worker(self, job: tuple) -> None:
        """执行线程：运行流程或执行排队的邮件命令；做完后接着做邮件命令安排的流程、新到的邮件命令。"""
        while True:
            try:
                if job[0] == "flow":
                    self._main(job[1])
                else:
                    self._remote_batch()
            except Exception:
                log.exception("执行线程异常")
            with self._L:
                if self._halted.is_set():
                    self._busy = False
                    return
                nf, self._next_flow = self._next_flow, None
                if nf and self.remote and not self._stop.is_set():
                    try:
                        job = ("flow", self._prepare(self._next_cfg, nf, None, False, clear_logs=False))
                        continue
                    except RuntimeError as e:
                        self.say("error", f"邮件命令启动流程「{nf}」失败：{e}")
                if self.mailq and self.remote:
                    job = ("mail",)
                    continue
                self._busy = False
                return

    def _bind_registers(self, config, flow=None):
        values = self.register_store.start(config, flow)
        names = {r["id"]: r["name"] for r in config.get("registers") or []}
        self.reg_names, self.regs = names, values

    def _check_registers(self, config):
        if self.register_store.project != (config.get("project_id") or "") or (
                [r for r, _ in self.register_store.active.values()] != (config.get("registers") or [])):
            raise RuntimeError("工程或寄存器定义已改变，请先停止运行并关闭远程控制后重新加载")

    def _prepare(self, config: dict, flow: str, start_node: str | None, step: bool, clear_logs: bool = True) -> str:
        """启动前的准备：预检流程、重置状态、绑定寄存器、建立日志目录。返回起始框号。"""
        config = objects.migrate(config)
        mods = ((config.get("flow") or {}).get("drawflow") or {})
        if flow == MAIL_FLOW:
            raise RuntimeError("“邮件命令”流程不能直接运行：在运行面板上打开“远程控制”，收到邮件命令时自动执行")
        if flow not in mods:
            raise RuntimeError(f"没有名为「{flow}」的流程")
        ctx, nodes, start_node = self.preflight(config, flow, start_node)
        if self.remote:
            self._check_registers(config)
        self._reset_state()
        self.main_probes = ProbeTrace(config, flow)
        # 执行期间只读取这一份已校验的常数，暂停或单步均不会重取编辑值。
        self.constants = self._constant_snapshot(nodes)
        self.breakpoints = frozenset(str(i) for i in config.get("_breakpoints", []) if str(i) in nodes)
        if clear_logs:
            self.logs.clear()
        self.flow_name, self.step_mode = flow, step
        self.module, self.nodes = mods[flow], nodes
        self.interval = min(60.0, max(0.5, num(self.module.get("step_interval_s", config.get("step_interval_s")), 1.0)))
        run_dir = None
        if self.log_dir:
            run_dir = os.path.join(self.log_dir, "run", time.strftime("%Y%m%d-%H%M%S"))
            os.makedirs(run_dir, exist_ok=True)
            self._logfile = os.path.join(run_dir, "run.log")
        self.ctx = ctx
        if self.remote and self.remote.get("ctx"):
            ctx.menu_state = self.remote["ctx"].menu_state
        self.ctx.fail_dir = run_dir
        self.ctx.menu_pending = lambda: (not self.in_mail and (not self._resume.is_set()
                                         or (not self.in_handler and bool(self._pending_monitors()))))
        self.ctx.menu_paused = lambda: not self.in_mail and not self._resume.is_set()
        self.ctx.menu_dispatch = self._menu_dispatch
        self._bind_registers(config, flow)
        self._require_ready()
        self._stop.clear()
        self._resume.set()
        inputq.reset()
        self._require_ready()
        self.status, self.started = "running", time.strftime("%Y-%m-%d %H:%M:%S")
        return str(start_node)

    @staticmethod
    def _constant_snapshot(nodes):
        return {nid: constant_value(n["data"]) for nid, n in nodes.items() if n["name"] == "const"}

    def preflight(self, config, flow, start_node=None, *, manual=False):
        """建立对象上下文并做流程预检。返回 (上下文, 框字典, 起始框号)，不操作仪器。"""
        mods = (config.get("flow") or {}).get("drawflow") or {}
        if flow not in mods:
            raise RuntimeError(f"没有名为「{flow}」的流程")
        try:
            ctx = objects.Ctx(config, self.say)
            nodes = {str(k): v for k, v in (mods[flow].get("data") or {}).items()}
            if not all(isinstance(n, dict) and isinstance(n.get("data", {}), dict) for n in nodes.values()):
                raise ValueError("存在无效的框")
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            raise RuntimeError(f"配置格式无效：{exc}") from exc
        for k, n in nodes.items():
            if n.get("name") == "math":
                data = n.get("data") or {}
                op = MATH_TO_CALC.get(data.get("op") or "A+B", "加 A+B")
                nodes[k] = {**n, "name": "calc", "data": {**data, "op": op}}
        # 1.2.20 的条件循环把错误流程放在第 3 个端口。不能把原来的跳转当作序号。
        legacy = {k for k, n in nodes.items() if n.get("name") == "while"
                  and n.get("data", {}).get("errmon") == "errorFlow"
                  and "output_4" not in n.get("outputs", {})
                  and any(c.get("output", "input_1") == "input_1"
                          for c in n.get("outputs", {}).get("output_3", {}).get("connections", []))}
        if legacy:
            from copy import deepcopy
            nodes = deepcopy(nodes)
            for k in legacy:
                ports = nodes[k]["outputs"]
                ports["output_4"], ports["output_3"] = ports["output_3"], {"connections": []}
            for n in nodes.values():
                for c in n.get("inputs", {}).get("input_1", {}).get("connections", []):
                    if str(c["node"]) in legacy and c.get("input") == "output_3":
                        c["input"] = "output_4"
        return ctx, nodes, validation.validate(ctx, nodes, flow, start_node, manual=manual)

    @staticmethod
    def _validate_routes(nodes: dict, need_start: bool = False) -> None:
        """检查框类型、每个执行出口最多连一个有效的执行入口，以及条件组不为空。"""
        if need_start and sum(n["name"] == "start" for n in nodes.values()) != 1:
            raise RuntimeError("流程必须有且只有一个开始框")
        for k, n in nodes.items():
            typ = n["name"]
            if typ not in OUTS:
                raise RuntimeError(f"框 #{k} 类型无法识别：{typ}")
            ports = dict(enumerate(OUTS[typ], 1))
            failure = error_port(n)
            if failure:
                ports[failure] = "错误流程"
            for j, label in ports.items():
                edges = ((n.get("outputs") or {}).get(f"output_{j}") or {}).get("connections") or []
                if len(edges) > 1:
                    raise RuntimeError(f"框 #{k} 的“{label}”出口只能连接一个下一步")
                if edges:
                    if j == failure and typ in EXEC_OPT and not exec_linked(n):
                        raise RuntimeError(f"框 #{k} 使用错误流程前，请先连接执行入口")
                    edge = edges[0]
                    dest = nodes.get(str(edge["node"]))
                    if (not dest or not EXEC_IN.get(dest["name"]) or edge.get("output", "input_1") != "input_1"):
                        raise RuntimeError(f"框 #{k} 的“{label}”没有连到有效的执行入口")
            d = n.get("data") or {}
            if typ in ("branch", "while") or (typ in ("wait", "monitor") and
                                    d.get("mode" if typ == "wait" else "trig") in CONDITION_MODES):
                pending = [d.get("cond")]
                while pending:
                    group = pending.pop()
                    if not group or ("items" in group and not group["items"]):
                        raise RuntimeError(f"框 #{k} 的条件组不能为空")
                    if "items" in group:
                        pending.extend(group["items"])

    @staticmethod
    def errmon_problems(nodes: dict) -> list[str]:
        """使用监控器时检查引用和触发条件。"""
        out = []
        for k, n in nodes.items():
            if n.get("name") not in FAILABLE or (n.get("name") in EXEC_OPT and not exec_linked(n)):
                continue
            m = str((n.get("data") or {}).get("errmon") or "")
            if m == "errorFlow" or not m and n["name"] in ("reg_get", "reg_set"):
                continue
            mn = nodes.get(m)
            if not m:
                out.append(f"“{TITLE[n['name']]}”框 #{k} 没有选择出错处理")
            elif m == "missing":
                out.append(f"“{TITLE[n['name']]}”框 #{k} 的出错监控器已失效，请重选")
            elif not mn or mn.get("name") != "monitor":
                out.append(f"“{TITLE[n['name']]}”框 #{k} 的出错监控器 #{m} 已被删除")
            elif (mn.get("data") or {}).get("trig") != "流程触发":
                out.append(f"“{TITLE[n['name']]}”框 #{k} 的出错监控器 #{m} 的触发条件不是“流程触发”")
        return out

    def _mark(self, nid, dest=None, out=None, inp=None):
        # Keep recent actual traversals even if a whole chain fits inside one poll.
        with self.lock:
            self.trace_id += 1
            self.trace.append((self.trace_id, MAIL_FLOW if self.in_mail else self.flow_name,
                               nid, dest, out, inp))

    def _before_node(self, nid):
        self._mark(nid)
        if self.in_mail or nid not in self.breakpoints:
            return
        previous = self.node
        self.node = self.break_at = nid
        try:
            self.say("info", f"命中断点 #{nid}「{TITLE[self.nodes[nid]['name']]}」，尚未执行")
            self.pause()
            self._check()
        finally:
            self.node = previous
            self.break_at = None

    def pause(self) -> None:
        if self.status == "running":
            self._resume.clear()
            self._paused_at = time.monotonic()
            hub = self._hub
            if hub:
                hub.pause(True)
            self.status = "paused"
            self.say("info", "已暂停")

    def resume(self, step: bool | None = None) -> None:
        if step is not None:
            self.step_mode = step
        if self.status == "paused":
            if self._paused_at:
                self._paused_total += time.monotonic() - self._paused_at
                self._paused_at = None
            self.status = "running"
            hub = self._hub
            if hub:
                hub.pause(False)
            self._resume.set()
            if not self.step_mode:
                self.say("info", "继续运行")

    def _require_ready(self) -> None:
        if self._halted.is_set():
            raise RuntimeError("急停已锁定，请在本机解除急停后重新操作")

    def _cancel_monitors(self):
        hub = self._hub
        if hub:
            hub.cancel()
        with self.lock:
            self._monitor_queue.clear()

    def emergency_stop(self) -> None:
        self._halted.set()
        inputq.estop.set()
        self._stop.set()
        self._cancel_monitors()
        self._resume.set()
        with self._L:
            self.remote_off(quiet=True)
            self._pause_after = self._stop_after = False
            self._stop.set()
            inputq.estop.set()
            self.say("warn", "已急停，远程控制和排队任务已取消。请在本机解除急停。")

    def reset_emergency(self) -> None:
        with self._L:
            if self._busy or self.running:
                raise RuntimeError("执行线程尚未退出，请稍后解除急停")
            if self._halted.is_set():
                self._halted.clear()
                inputq.reset()
                self.say("info", "已解除急停，未恢复任务或远程控制")

    def stop(self, why: str = "已停止") -> None:
        if not self.running:
            return
        self._stop.set()
        self._cancel_monitors()
        inputq.estop.set()          # 放弃正在进行的键鼠动作
        self._resume.set()
        self.say("warn", why)

    def clock(self) -> float:
        return time.monotonic() if self.in_mail else self._main_clock() - self._handler_time

    def _main_clock(self) -> float:
        """主流程时钟在暂停期间冻结，邮件命令独立计时。"""
        return (self._paused_at or time.monotonic()) - self._paused_total

    def _check(self) -> None:
        if self._halted.is_set() or self._stop.is_set():
            raise Stopped()
        if not self._resume.is_set() and not self.in_mail:
            while not self._resume.wait(0.2):   # 暂停中：照样执行收到的邮件命令（如“继续”）
                if self._stop.is_set():
                    raise Stopped()
                if self.mailq and self.remote and self._main_active and self._monitor_started is None:
                    self._run_mail()
            if self._stop.is_set():
                raise Stopped()

    def _sleep(self, sec: float) -> None:
        """中断事件立即唤醒等待，暂停时间与监控处理时间不计入主流程期限。"""
        end = self.clock() + sec
        while True:
            self._check()
            left = end - self.clock()
            if left <= 0:
                return
            hub = self._hub if not self.in_mail and not self._crash_only else None
            if not self.in_mail and not self._crash_only and (
                    self._dirty or (hub and hub.signal.is_set()) or self.clock() - self._last_mon >= 1.0):
                self._check_monitors()
                continue
            if hub:
                hub.signal.wait(min(.05, left))
            else:
                time.sleep(min(.1, left))

    def _run_chain(self, cur: str) -> str:
        if self.in_handler or self.in_mail or not self.mons:
            return self._execute_chain(cur)
        try:
            self._start_sampling()
            if self._dirty or (self._hub and self._hub.signal.is_set()):
                self._dispatch_monitors()
            result = self._execute_chain(cur)
            while self._hub and not self._hub.finish_run():
                self._dispatch_monitors()
            return result
        finally:
            if self._hub:
                self._hub.close()
                self._hub = None
                if hasattr(self.ctx, "read_wait"):
                    del self.ctx.read_wait
            self._external.clear()
            self._dirty.clear()

    def _execute_chain(self, cur: str) -> str:
        """从 cur 开始逐框执行，直到“结束”（返回 end）、“监控结束”（返回 monitor_end）。"""
        main = not self.in_handler
        while cur is not None:
            self._check()
            n = self.nodes[cur]
            typ = n.get("name")
            if typ not in OUTS:
                raise RunError(f"不认识的框类型：{typ}")
            if typ == "monitor":
                raise RunError("流程连线连到了“监控器”框；监控器不能有入口连线")
            if typ == "const":
                raise RunError(f"执行连线连到了“{TITLE[typ]}”框；它是数据框，只能用数据连线（虚线）连接")
            if main and typ == "monitor_end":
                raise RunError("主流程走到了“监控结束”框；它只能用在监控器后面")
            # 到达流程入口仅代表取得执行许可。所有类型共用一个数据端口就绪判定。
            plan = self.ctx.input_plan
            missing = plan.missing(cur, self.latch) if plan else frozenset()
            if missing:
                # No concurrent producer can make progress inside a serial flow.
                # Preflight checks the same port groups before starting.
                raise RunError(f"框 #{cur} 等待数据但没有可继续执行的路径，来源框 #" + "、#".join(sorted(missing)))
            if typ not in LOGIC and self._last_end is not None:
                gap = self.interval - (self.clock() - self._last_end)
                if gap > 0:
                    self._sleep(gap)
            self.node = cur
            self._before_node(cur)
            self._check()
            if main and not self.in_mail and self._hub and self._hub.signal.is_set():
                self._check_monitors()
            # 一条流程线到达只激活一次。所有框使用同一就绪检查和本次激活的快照。
            cache = {("activated", cur): self.clock()}
            self._fail_why = None
            self.latch.pop(cur, None)
            try:
                if typ == "while":
                    cache["loop", cur] = self._begin_while(cur, n["data"])
                cache = self._checked_inputs(cur, cache)
                # 纯寄存器立即判断。外部首轮只提交，不等待尚未确认的监控。
                self._check()
                if main and not self.in_mail and self._mon_activate(cur):
                    before = self.ctx.handler_revision
                    self._dispatch_monitors()
                    if before != self.ctx.handler_revision:
                        cache = self._checked_inputs(cur, self._reset_inputs(cache))
            except ReadFail as exc:
                if typ not in FAILABLE:
                    raise RunError(f"框 #{cur}「{TITLE[typ]}」输入未就绪，未执行：{exc}") from exc
                self._fail_why = str(exc)
                self.say("error", f"框 #{cur} 输入未就绪：{exc}")
                if typ in EXEC_OPT:
                    for j in range(len(dout_names(n))):
                        self.values.pop(f"#{cur}.{j}", None)
                        self._probes.record(cur, f"output_{len(OUTS[typ])+j+1}", error=exc)
                nxt_node, port = cur, "超时" if isinstance(exc, ConditionTimeout) else "读取失败"
            else:
                self._check()
                s = self._summary(n)
                self.say("node", ("  [监控] " if not main else "") + f"▶ {TITLE[typ]}" + (f"：{s}" if s else ""))
                if typ == "stop":
                    raise Stopped("流程中的“停止流程”框")
                nxt_node, port = self._exec(cur, n, cache)
            if typ not in LOGIC:
                self._last_end = self.clock()
            if typ in FAILABLE and port in FAIL_PORTS:
                if error_port(n):
                    why = self._fail_why or FAIL_PORTS[port]
                    self.say("alert", f"框 #{cur} {why} → 错误流程")
                    port = "错误流程"
                else:
                    self._flow_fail(cur, n, FAIL_PORTS[port])
                    if typ in ("command", "set_input", "goto_page", "go_home", "error_ack"):
                        raise RunError(f"框 #{cur}「{TITLE[typ]}」失败，错误分支已结束。请核对仪器状态，未重新发送操作")
                    if main:
                        self._check_monitors()
                    self.say("info", f"重新执行 #{cur}「{TITLE[typ]}」")
                    continue
            # 监控范围包含结束框。先检查本次执行产生的值，再离开范围。
            if main and not self.in_mail:
                try:
                    self._check_monitors(ending=cur, final=typ == "end")
                finally:
                    self._mon_deactivate(cur)
            elif self.in_handler and not self.in_mail and typ not in ("end", "monitor_end"):
                self._check_monitors()  # 仅采样入队，不嵌套执行
            if typ in ("end", "monitor_end"):
                return typ
            cur = self._follow(nxt_node, port)
            if self.step_mode and cur is not None and not self.in_mail and cur not in self.breakpoints:
                self.pause()
        return "end"

    def _main(self, cur: str) -> None:
        """执行线程主体：初始化仪器和监控器，运行主流程，并把各种结束原因转成运行状态。"""
        inputq.keep_awake(True)
        self.say("info", f"开始运行流程「{self.flow_name}」（每步最小间隔 {self.interval:g} 秒）")
        self._main_active, self._t0c = True, self.clock()
        try:
            try:
                self.ctx.bind_homes(self._check)
                self.ctx.start_english(self.say)
            except (ObjError, ValueError) as exc:
                raise RunError(f"仪器初始化失败：{exc}") from exc
            self._init_monitors()
            self._run_chain(cur)
            self.status = "finished"
            self.say("info", "流程运行结束")
        except Stopped as e:
            self.status = "stopped"
            self.say("warn", f"流程已停止{'（' + str(e) + '）' if str(e) else ''}")
        except inputq.Aborted:
            self.status = "stopped"
            self.say("warn", "流程已急停")
        except WindowGone as e:
            # 仪器窗口没了：先让监视“崩溃”的报错监控器处理（如发通知），再停止整个流程
            self.status, self.error = "error", str(e)
            self.say("error", f"流程出错停止：{e}")
            try:
                self._check_monitors(crash_only=True)
            except (Stopped, inputq.Aborted):
                pass
            except Exception as e2:
                self.say("error", f"崩溃处理流程出错：{e2}")
        except RunError as e:
            self.status, self.error = "error", str(e)
            self.say("error", f"流程出错停止：{e}")
        except Exception as e:   # 程序缺陷：记录完整信息，停止运行
            log.exception("执行引擎异常")
            self.status, self.error = "error", f"内部错误：{e!r}"
            self.say("error", f"内部错误，流程停止：{e!r}")
        finally:
            for monitor in self.mons:
                monitor["active"] = False
            self.ctx.stop_english()
            self._main_active = False
            inputq.keep_awake(False)

    # ------------------------------------------------------------ 监控器

    @staticmethod
    def _make_mons(nodes: dict) -> list[dict]:
        out = []
        for k, n in nodes.items():
            if n.get("name") != "monitor":
                continue
            d = n.get("data") or {}
            flow_trig = d.get("trig") == "流程触发"
            out.append({"id": k, "d": d, "err": d.get("mtype") == "报错", "active": d.get("mtype") == "报错" and not flow_trig,
                        "count": 0, "max": monitor_limit(d.get("max")), "done": False, "graph": {}})
        return out

    def _init_monitors(self) -> None:
        self.mons = self._make_mons(self.nodes)
        if self.mons:
            from .errwatch import ErrWatch
            self.errwatch = ErrWatch(self.ctx)
            for m in self.mons:
                if m["d"].get("trig") == "流程触发":
                    self.say("info", f"出错监控器 #{m['id']} 就绪（流程框出错时触发）")
                elif m["active"]:
                    self.say("info", f"报错监控器 #{m['id']} 开始监控（整个流程）")

    # ------------------------------------------------------------ 远程控制（邮件命令）

    def remote_on(self, config: dict) -> str:
        """打开远程控制：检查“邮件命令”流程，连上收件箱，记下此刻的位置，后台按刷新频率取新邮件。"""
        config = objects.migrate(config)
        with self._L:
            self._require_ready()
            epoch = self._remote_epoch
        mod = ((config.get("flow") or {}).get("drawflow") or {}).get(MAIL_FLOW)
        if not mod:
            raise RuntimeError(f"还没有“{MAIL_FLOW}”流程：在框图编辑器的流程标签栏点“＋ 邮件命令”添加")
        ctx, nodes, _ = self.preflight(config, MAIL_FLOW)
        try:
            # 开启收件监听可以与正在运行的流程并存，这里只绑定，不发送退出命令。
            ctx.bind_homes(return_home=False)
        except (ObjError, ValueError, inputq.Aborted) as exc:
            raise RuntimeError(f"远程控制仪器初始化失败：{exc}") from exc
        cmds = {}
        for k, n in nodes.items():
            if n.get("name") != "mail_recv":
                continue
            try:
                o, _ = ctx.get((n.get("data") or {}).get("recv"), "notify")
            except ObjError:
                raise RuntimeError(f"“邮件接收”框 #{k} 没有选择接收通知（或通知已被删除）")
            if P(o, "方向") != "接收":
                raise RuntimeError(f"“邮件接收”框 #{k} 选的通知「{o['name']}」不是接收类型")
            cmd = str(P(o, "命令") or "").strip()
            if not cmd:
                raise RuntimeError(f"接收通知「{o['name']}」没有填命令（邮件标题）")
            if any(old == cmd for old, _ in cmds.values()):
                raise RuntimeError(f"邮件命令「{cmd}」对应多个接收框，请为每条命令设置唯一标题")
            cmds[k] = (cmd, o)
        if not cmds:
            raise RuntimeError(f"“{MAIL_FLOW}”流程里没有“邮件接收”框")
        st = dict(ctx.settings)
        allow = frozenset(mailer.allowed_senders(st))
        if not allow or any(not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", addr) for addr in allow):
            raise RuntimeError("请在全局设置中填写允许的发件人邮箱地址，多个地址用分号分隔")
        every = max(5.0, num(st.get("imap_every"), 30))
        try:
            box = mailer.Inbox(st)
            box.start()
        except mailer.MailError as e:
            raise RuntimeError(f"连接接收服务器失败：{e}")
        stop = threading.Event()
        code = "VS-" + secrets.token_hex(10)
        R = {"cfg": config, "ctx": ctx, "nodes": nodes, "constants": self._constant_snapshot(nodes),
             "stop": stop, "every": every, "host": box.host,
                           "mons": [m for m in self._make_mons(nodes) if m["d"].get("trig") == "流程触发"],
                           "interval": min(60.0, max(0.5, num(mod.get("step_interval_s", config.get("step_interval_s")), 1.0))),
                           "names": sorted({P(o, "命令").strip() for _, o in cmds.values()})}
        with self._L:
            if self._halted.is_set() or self._remote_epoch != epoch:
                box.close()
                raise RuntimeError("远程控制开启已取消")
            try:
                if self._busy:
                    self._check_registers(config)
                else:
                    self._bind_registers(config)
            except Exception:
                box.close()
                raise
            self.remote_off(quiet=True)
            if self._busy and self.ctx:
                ctx.menu_state = self.ctx.menu_state
            self.remote = R
        self.say("info", f"远程控制已打开：已连接 {box.host} 的「{box.folder}」，只处理从现在起新到的邮件，每 {every:g} 秒检查一次；"
                         f"命令：{'、'.join(R['names'])}")

        def loop():
            last_err = None
            try:
                while not stop.wait(every):
                    try:
                        msgs = box.poll()
                        last_err = None
                    except mailer.MailError as e:
                        if str(e) != last_err:
                            self.say("warn", f"接收邮件命令：{e}（稍后重试）")
                        last_err = str(e)
                        continue
                    for msg in msgs:
                        if stop.is_set():
                            return
                        hits = [k for k, (c, _) in cmds.items() if msg["subject"].strip() == c]
                        if not hits:
                            continue
                        if msg["from"] not in allow:
                            self.say("warn", f"收到邮件命令「{msg['subject']}」，但发件人 {msg['from']} 不在允许的发件人里，忽略")
                            continue
                        body = self._command_body(msg["body"], code)
                        if body is None:
                            self.say("warn", "邮件命令缺少正确的本次控制码，已忽略")
                            continue
                        msg = {**msg, "body": body}
                        for k in hits:
                            val = None
                            o = cmds[k][1]
                            if P(o, "邮件正文") == "数值":
                                val = mailer.first_number(msg["body"])
                                if val is None:
                                    self.say("warn", f"邮件命令「{msg['subject']}」（{msg['from']}）的正文里没有数字，忽略这封邮件")
                                    continue
                            self.say("info", f"收到邮件命令「{msg['subject']}」（发件人 {msg['from']}）" + (f"，数值 {fmt(val)}" if val is not None else "")
                                     + ("，等当前这一步做完后执行" if self._main_active else ""))
                            self._enqueue((k, msg, val), R)
            finally:
                box.close()
        threading.Thread(target=loop, daemon=True, name="inbox").start()
        return code

    @staticmethod
    def _command_body(text: str, code: str) -> str | None:
        # 首行控制码只在本次开启期间有效，不能作为参数传给仪器或写入运行日志。
        first, _, rest = (text or "").lstrip().partition("\n")
        if not secrets.compare_digest(first.strip().encode(), code.encode()):
            return None
        return rest.strip()

    def remote_off(self, why: str = "远程控制已关闭", quiet: bool = False) -> None:
        with self._L:
            self._remote_epoch += 1
            R, self.remote = self.remote, None
            self._next_flow = self._next_cfg = None
            n = len(self.mailq)
            self.mailq.clear()
            if R:
                R["stop"].set()
                if not quiet:
                    self.say("warn", why + (f"（{n} 条还没执行的邮件命令已取消）" if n else ""))

    def _enqueue(self, item: tuple, source: dict) -> None:
        with self._L:
            if source is not self.remote or self._halted.is_set():
                return
            self.mailq.append(item)
            if not self._busy:   # 没有流程在运行：开一个执行线程来做
                self._busy = True
                self.thread = threading.Thread(target=self._worker, args=(("mail",),), daemon=True, name="engine")
                self.thread.start()

    def _remote_batch(self) -> None:
        """没有流程在运行时执行排队的邮件命令。"""
        with self._L:
            if self._halted.is_set() or not self.remote:
                return
            prev = self.status
            self.status = "mail"
            self._stop.clear()
            self._resume.set()
            inputq.reset()
        inputq.keep_awake(True)
        try:
            self._run_mail()
        except Stopped as e:
            self.say("warn", f"邮件命令已停止{'（' + str(e) + '）' if str(e) else ''}")
        except inputq.Aborted:
            self.say("warn", "邮件命令已急停")
        finally:
            inputq.keep_awake(False)
            self.status = "idle" if prev in ("mail", "running", "paused") else prev

    def _run_mail(self) -> None:
        """执行排队的邮件命令。流程在运行时由流程线程在两步之间调用（不会和流程抢鼠标键盘）。"""
        while True:
            with self._L:
                if self._halted.is_set() or not self.mailq or not self.remote:
                    return
                k, msg, val = self.mailq.popleft()
                source = self.remote
            self._mail_one(k, msg, val, source)
            if self._main_active:
                if self._stop_after:
                    self._stop_after = False
                    raise Stopped("邮件命令停止了流程")
                if self._pause_after:
                    self._pause_after = False
                    self.pause()
            elif self._next_flow:
                return   # 先启动流程，剩下的命令在流程里执行

    def _mail_one(self, nid: str, msg: dict, val, R: dict) -> None:
        """执行一条邮件命令：临时换上邮件流程的框、监控器和上下文，处理完后恢复主流程现场。"""
        main_next, self._next = self._next, R.setdefault("next", {})
        main_timers, self.timers = self.timers, {}
        self._mail_source = R
        self.mail_probes = ProbeTrace(R.get("cfg") or {}, MAIL_FLOW)
        saved = (self.nodes, self.mons, self.ctx, self.loops, self.node, self.interval,
                 self._last_end, self.step_mode, self.latch, self._last_mon)
        self._main_node = self.node
        self.latch = {nid: [val]}
        self.nodes, self.mons, self.ctx, self.interval = R["nodes"], R["mons"], R["ctx"], R["interval"]
        self.loops, self._last_end, self.step_mode = [], None, False
        self.in_mail, self._mail = True, {"nid": nid, "msg": msg, "value": val}
        src = f"邮件命令「{msg['subject']}」（{msg['from']}）" + (f"，数值 {fmt(val)}" if val is not None else "")
        self._trigger = {"src": src, "shots": []}
        completed = False
        self.say("alert", f"执行{src}")
        try:
            self.ctx.start_english(self.say)
            n = self.nodes[nid]
            conns = ((n.get("outputs") or {}).get("output_1") or {}).get("connections") or []
            if not conns:
                self.say("warn", f"“邮件接收”框 #{nid} 的“收到”出口没有连线，不做处理")
            else:
                self._mark(nid, str(conns[0]["node"]), "output_1", "input_1")
                self._run_chain(str(conns[0]["node"]))
                completed = True
                self.say("info", f"邮件命令「{msg['subject']}」处理完毕" + ("，回到流程" if self._main_active else ""))
        except MailEnd:
            self.say("warn", f"邮件命令「{msg['subject']}」出错后放弃（出错处理走到了“结束”）")
        except (RunError, WindowGone, ObjError, ReadFail) as e:
            self.say("error", f"邮件命令「{msg['subject']}」出错，没有执行完：{e}")
        finally:
            self.ctx.stop_english()
            self.timers = main_timers
            if not completed:
                with self._L:
                    self._next_flow = self._next_cfg = None
                    self._stop_after = self._pause_after = False
            (self.nodes, self.mons, self.ctx, self.loops, self.node, self.interval,
             self._last_end, self.step_mode, self.latch, self._last_mon) = saved
            self.in_mail, self._mail, self._trigger = False, None, None
            self._next, self._mail_source = main_next, None

    def _flow_ctl(self, d: dict) -> str | None:
        """流程启停：成功返回 None，失败返回原因（触发出错监控器）。启动/停止/暂停在这条邮件命令处理完后生效。"""
        if d.get("missingFlow"):
            return "原目标流程已失效，请重新选择"
        act, fl = d.get("act") or "启动", str(d.get("flow") or "").strip()
        cur = self.flow_name if self._main_active else None
        paused = bool(cur) and self.status == "paused"
        if act == "启动":
            if not fl:
                return "没有选择要启动的流程"
            if self._next_flow:
                return f"已经安排启动流程「{self._next_flow}」，一次只能运行一个流程"
            if cur and not self._stop_after:
                return f"流程「{cur}」正在运行，一次只能运行一个流程（先停止它）"
            source = self.remote
            if not source or self._halted.is_set() or (self.in_mail and source is not self._mail_source):
                raise Stopped("远程控制已关闭")
            mods = ((source["cfg"].get("flow") or {}).get("drawflow") or {})
            if fl == MAIL_FLOW or fl not in mods:
                return f"没有名为「{fl}」的流程"
            try:
                self.preflight(source["cfg"], fl)
            except RuntimeError as exc:
                return str(exc)
            with self._L:
                if self._halted.is_set() or self.remote is not source or self._stop.is_set():
                    raise Stopped("流程启动已取消")
                self._next_flow, self._next_cfg = fl, source["cfg"]
            self.say("info", f"流程「{fl}」将在{'当前流程停止、' if cur else ''}这条邮件命令处理完后启动")
            return None
        if not cur:
            return "当前没有流程在运行"
        if fl and fl != cur:
            return f"流程「{fl}」没有在运行（正在运行的是「{cur}」）"
        if act == "停止":
            if not self._stop_after:
                self._stop_after = True
                self.say("info", f"流程「{cur}」将在这条邮件命令处理完后停止")
            return None
        if act == "暂停":
            if paused or self._pause_after:
                return f"流程「{cur}」已经暂停"
            self._pause_after = True
            self.say("info", f"流程「{cur}」将在这条邮件命令处理完后暂停")
            return None
        if act == "继续":
            if not paused:
                return f"流程「{cur}」没有暂停"
            self.resume()
            return None
        return f"不认识的操作：{act}"

    def flow_status(self) -> str:
        """通知、回复邮件里的流程状态。"""
        if not self._main_active:
            return "当前没有流程在运行"
        sec = int(self._main_clock() - self._t0c)
        node = self._main_node if self.in_mail else self.node
        n = (self._cfg_nodes().get(str(node)) or {}) if node else {}
        at = f"，当前框 #{node}「{TITLE.get(n.get('name'), '?')}」" if n else ""
        lp = self.loops if not self.in_mail else []
        loop = "".join(f"，{l.label} 第 {l.progress} 轮" for l in lp)
        return (f"流程「{self.flow_name}」{'已暂停' if self.status == 'paused' else '运行中'}，"
                f"已运行 {sec // 3600:d}:{sec // 60 % 60:02d}:{sec % 60:02d}{at}{loop}")

    def _cfg_nodes(self) -> dict:
        try:
            return {str(k): v for k, v in (self.module.get("data") or {}).items()}
        except AttributeError:
            return {}

    def _mon_activate(self, nid: str) -> bool:
        activated = False
        for m in self.mons:
            if not m["err"] and not m["done"] and not m["active"] and m["d"].get("trig") != "流程触发" and str(m["d"].get("from")) == nid:
                activated = True
                m["active"] = True
                if m["id"] in self._external:
                    self._start_reader(m)
                else:
                    self._dirty.add(m["id"])
                self.say("info", f"监控器 #{m['id']} 开始监控")
        return activated

    def _mon_deactivate(self, nid: str) -> None:
        for m in self.mons:
            if not m["err"] and m["active"] and str(m["d"].get("to")) == nid:
                m["active"] = False
                self.say("info", f"监控器 #{m['id']} 停止监控")

    def _start_sampling(self):
        """把监控器分成只看寄存器的和需要后台采样的两类，并为后者启动采样。"""
        self._external = {}
        self._reg_watch = {}
        for m in self.mons:
            d = m["d"]
            if d.get("trig") == "流程触发":
                continue
            refs = monitor_refs(d)
            if refs and all(k in self.regs for k in refs):
                for key in refs:
                    self._reg_watch.setdefault(key, set()).add(m["id"])
                if m["active"]:
                    self._dirty.add(m["id"])
            else:
                self._external[m["id"]] = m
        if self._external:
            self._hub = MonitorHub(len(self._external), self.regs)
            if self._stop.is_set() or self._halted.is_set():
                self._hub.cancel()
                raise Stopped()
            if not self._resume.is_set():
                self._hub.pause(True)
            self.ctx.read_wait = self._sleep
            for m in self._external.values():
                if m["active"]:
                    self._start_reader(m)

    def _start_reader(self, m):
        d = m["d"]
        if d.get("trig") == "图形稳定":
            interval = self._graph_interval(self.ctx.get(d["ref"], "output")[0])
        elif d.get("trig") in CONDITION_MODES:
            interval = self._condition_interval(d["cond"])
        else:
            interval = .5
        reader = MonitorReader(self.ctx, m, self._hub, self.reg_names)
        if self._hub.activate(m["id"], reader, interval):
            if not m.get("merged"):
                self.say("warn", f"监控器 #{m['id']} 区间重入快于采样，已合并尚未开始的区间")
            m["merged"] = True
        else:
            m["merged"] = False

    def _drain_samples(self):
        if not self._hub or self.in_mail:
            return
        events, readings, notices = self._hub.take()
        for mid, error in notices.items():
            if error:
                self.say("warn", f"监控器 #{mid} 采样失败，本次不触发：{error}")
            else:
                self.say("info", f"监控器 #{mid} 已恢复采样")
        for oid, value, stamp in readings:
            self._record_parameter(oid, value, "读取", stamp)
        for mid, why in events:
            if isinstance(why, inputq.Aborted):
                raise why
            if isinstance(why, Exception):
                raise RunError(f"监控器 #{mid} 采样异常：{why}") from why
            self._check()
            self._enqueue_monitor(self._external[mid], why)

    def _check_monitors(self, crash_only: bool = False, *, ending=None, final=False) -> None:
        self._last_mon = self.clock()
        if self.in_mail:
            return
        if self.in_handler:
            if not self._crash_only:
                self._collect_monitors(False)
            return
        if ending is not None:
            # 结束框已经执行完毕。纯寄存器在执行线程重读，其余由后台重新采样。
            closing = [m["id"] for m in self.mons if m["active"] and not m["done"]
                       and (final or str(m["d"].get("to")) == ending)]
            self._dirty.update(mid for mid in closing if mid not in self._external)
            if self._hub:
                self._hub.finish([mid for mid in closing if mid in self._external])
        if self.mons:
            self._dispatch_monitors(crash_only)
        if not crash_only and self.mailq and self.remote and self._main_active:
            self._run_mail()
            # 邮件命令也可能写寄存器。退出监控范围前必须处理刚产生的事件。
            if self._dirty or (self._hub and self._hub.signal.is_set()):
                self._dispatch_monitors()

    def _collect_monitors(self, crash_only):
        self._drain_samples()
        for m in self.mons:
            if not crash_only and m["id"] not in self._dirty:
                continue
            self._dirty.discard(m["id"])
            self._poll_monitor(m, crash_only)

    def _poll_monitor(self, m, crash_only=False):
        if m["id"] in self._monitor_seen or m["done"] or not (m["active"] or (crash_only and m["err"])):
            return
        self._check()
        # 纯寄存器条件也可能在运行时发生类型转换错误。
        if m["d"].get("trig") in CONDITION_MODES:
            try:
                why = self._mon_hit(m, crash_only, {})
            except ReadFail as exc:
                self.say("warn", f"监控器 #{m['id']} 采样失败，本次不触发：{exc}")
                return
        else:
            why = self._mon_hit(m, crash_only)
        if why:
            self._check()
            self._enqueue_monitor(m, why)

    def _enqueue_monitor(self, m, why, failed=False):
        """把一次监控触发加入处理队列，累计触发次数，超过上限时改走“达到上限”出口。"""
        # 只对排队和正在处理的监控器去重。处理结束后再次成立的事件排到队尾。
        mid = m["id"]
        event = why if isinstance(why, ErrorEvent) else None
        if event:
            why = event.reason
        if self._monitor_started is None:
            self._monitor_started = self.clock()
        self._monitor_seen.add(mid)
        over = m["count"] >= m["max"]
        port = "达到上限" if over else "触发"
        m["count"] += 1
        if over:
            m["active"], m["done"] = False, True
        if failed:
            label = f"{why} → 触发监控器 #{mid}（第 {m['count']} 次）"
            source = self._trigger["src"] if self.in_mail and self._trigger else "流程触发"
            source = f"{source}：{why}"
        else:
            label = f"监控器 #{mid} 触发（第 {m['count']} 次）：{why}"
            source = f"监控器 #{mid}：{why}"
        self.say("alert", label + ("；已超过最大触发次数，走“达到上限”出口" if over else "") + "，已入队")
        trigger = {"src": source, "shots": self._trigger_shots(mid, port)}
        if event:
            trigger["error_event"] = event
        with self.lock:
            if self._stop.is_set() or self._halted.is_set():
                raise Stopped()
            self._monitor_queue.append((m, port, trigger))

    def _dispatch_monitors(self, crash_only=False, failure=None):
        """中断请求只有一个消费者。采样和入队不执行任何处理框图。"""
        previous = self._trigger
        self._crash_only = crash_only
        try:
            if failure:
                self._drain_samples()
                self._enqueue_monitor(*failure, failed=True)
            else:
                self._collect_monitors(crash_only)
            while True:
                self._check()
                self._drain_samples()
                if not self._monitor_queue:
                    break
                with self.lock:
                    if self._stop.is_set() or self._halted.is_set():
                        raise Stopped()
                    m, port, self._trigger = self._monitor_queue.popleft()
                self._monitor_id = m["id"]
                self._run_handler(m["id"], port)
                self._monitor_id = None
                self._monitor_seen.remove(m["id"])
                if not self.in_mail and not crash_only:
                    self._drain_samples()
                    if m["id"] in self._external:
                        self._hub.handled(m["id"], m["done"])
                    else:
                        self._poll_monitor(m)
            if self._monitor_started is not None and not self.in_mail and not crash_only:
                self.say("info", "监控队列已处理完毕，回到主流程")
        finally:
            if self._monitor_started is not None and not self.in_mail:
                # 处理分支使用自己的等待和循环期限，主流程从暂停时的剩余时间继续。
                self._handler_time += self.clock() - self._monitor_started
            self._monitor_started = None
            self._last_mon = self.clock()
            self._monitor_id = None
            self._monitor_queue.clear()
            self._monitor_seen.clear()
            self._crash_only = False
            self._trigger = previous

    def _flow_fail(self, nid: str, n: dict, why: str) -> None:
        """流程框出错：触发它的出错监控器（流程触发）。监控流程走到“监控结束”后返回，由调用者决定是否恢复。"""
        label = f"“{TITLE[n['name']]}”框 #{nid} {why}"
        if getattr(self, "_fail_why", None) and why != self._fail_why:
            label, self._fail_why = f"{label}（{self._fail_why}）", None
        if self.in_handler:
            raise RunError(f"监控处理流程里{label}")
        mid = str((n.get("data") or {}).get("errmon") or "")
        m = next((x for x in self.mons if x["id"] == mid), None)
        if m is None:
            raise RunError(f"{label}，但没有配置出错监控器")
        if m["done"]:
            raise RunError(f"{label}；出错监控器 #{mid} 已达到最大触发次数，流程停止")
        self._dispatch_monitors(failure=(m, label))

    def _run_handler(self, mid: str, port: str) -> None:
        """运行监控器某个出口后面的处理流程。处理期间使用独立的循环、数据和计时器，结束后恢复主流程现场。"""
        n = self.nodes[mid]
        conns = ((n.get("outputs") or {}).get(f"output_{OUTS['monitor'].index(port) + 1}") or {}).get("connections") or []
        if not conns:
            self.say("warn", f"监控器 #{mid} 的“{port}”出口没有连线，不做处理")
            return
        dest = str(conns[0]["node"])
        saved = (self.node, self.loops, self.latch, self.timers, self._fail_why)
        # Inputs and named timers are activation-local. The list cursor belongs
        # to the run and advances only on a successful write, just like main.
        self.loops, self.latch, self.timers = [], {}, {}
        # 监控首个操作不继承主流程的间隔，内部后续操作仍遵守步间隔。
        main_last_end, self._last_end = self._last_end, None
        self.ctx.handler_revision += 1
        self.in_handler = True
        self.node = mid
        try:
            self._check()
            if self.step_mode and not self.in_mail and mid not in self.breakpoints:
                self.pause()
                self._check()
            self._before_node(mid)
            self._mark(mid, dest, f"output_{OUTS['monitor'].index(port)+1}", "input_1")
            r = self._run_chain(dest)
        finally:
            self.in_handler = False
            self._last_end = main_last_end
            self.node, self.loops, self.latch, self.timers, self._fail_why = saved
        if r == "end":
            if self.in_mail:
                raise MailEnd()
            raise Stopped("监控流程走到了“结束”框")
        self.say("info", f"监控器 #{mid} 处理完毕，队列剩余 {len(self._monitor_queue)} 条")

    def _follow(self, nid: str, port: str) -> str | None:
        n = self.nodes[nid]
        outs = OUTS[n["name"]]
        k = error_port(n) if port == "错误流程" else outs.index(port) + 1
        conns = ((n.get("outputs") or {}).get(f"output_{k}") or {}).get("connections") or []
        if not conns:
            if port == "错误流程":
                raise RunError(f"框 #{nid}「{TITLE[n['name']]}」{self._fail_why or '执行失败'}，错误流程出口未连接")
            if self.in_mail and not self.in_handler:   # 邮件命令：出口没连线就是这条命令做完了
                return None
            raise RunError(f"「{TITLE[n['name']]}」框的“{port}”出口没有连线")
        if len(conns) > 1:
            raise RunError(f"框 #{nid} 的“{port}”出口只能连接一个下一步")
        dest = str(conns[0]["node"])
        self._mark(nid, dest, f"output_{k}", conns[0].get("output", "input_1"))
        return dest

    def _summary(self, n: dict) -> str:
        d, nm = n.get("data") or {}, self.ctx.name
        t = n.get("name")
        if t in ("command", "notify", "goto_page", "error_ack"):
            return nm(d.get("ref")) if d.get("ref") else ""
        if t == "reg_set":
            source = f" ← {d.get('value', '')}" if d.get("src") == "固定值" else " ← 连入的值"
            return self.reg_names.get(d.get("ref"), "?") + " " + d.get("access", "整体") + source
        if t == "set_input":
            return f"{nm(d.get('ref'))} ← {d.get('value', '') if d.get('src', '固定值') == '固定值' else d.get('src')}"
        if t == "wait":
            return "满足条件" if d.get("mode") in CONDITION_MODES else d.get("mode", "固定时间")
        if t == "flow_ctl":
            return f"{d.get('act') or '启动'} {d.get('flow') or '正在运行的流程'}"
        if t == "reg_get":
            return self.reg_names.get(d.get("ref"), "?") + " " + d.get("access", "整体")
        if t == "read_output":
            return nm(d.get("ref")) if d.get("ref") else ""
        if t in data_ops.OPS:
            return data_ops.spec(t, d)[0]
        if t == "calc":
            return d.get("op") or "加 A+B"
        return ""

    # ------------------------------------------------------------ 各类框

    def _exec(self, nid: str, n: dict, cache=None) -> tuple[str, str | None]:
        """执行一个框，返回 (框号, 走哪个出口)。出口为 None 表示流程到此结束。"""
        if cache is None:
            cache = {}
        t, d = n["name"], n.get("data") or {}
        if t == "start":
            return nid, "下一步"
        if t in ("end", "monitor_end"):
            return nid, None
        if t == "while":
            return nid, self._while(nid, d, cache)
        if t == "loop":
            return nid, self._loop(nid, d)
        if t == "break":
            if not self.loops:
                raise RunError("“跳出循环”不在任何循环里")
            lp = self.loops.pop()
            self.latch.pop(lp.node, None)
            self.say("info", f"跳出循环（第 {lp.progress} 轮）")
            return lp.node, "完成"
        if t == "notify":
            o, inst = self.ctx.get(d.get("ref"), "notify")
            if P(o, "方向") == "接收":
                raise RunError(f"“通知”框 #{nid} 选的「{o['name']}」是接收类型，不能发送")
            handled = (self.in_handler or self.in_mail) and self._trigger
            self._notify(o, inst, self._trigger["src"] if handled else f"流程框 #{nid}", nid, cache)
            return nid, "下一步"
        if t in EXEC_OPT:   # 现在读取/计算，记住结果
            vals = []
            self._latching = nid
            try:
                for j in range(len(dout_names(n))):
                    vals.append(self._dout(nid, j, cache))
            except ReadFail as e:
                for j in range(len(dout_names(n))):
                    self.values.pop(f"#{nid}.{j}", None)
                # 执行失败时整组输出都无效，不能保留其它出口的旧探针值。
                for missing in range(len(dout_names(n))):
                    if missing != len(vals):
                        self._probes.record(nid, f"output_{len(OUTS[t]) + missing + 1}", error=e)
                self._fail_why = str(e)
                self.say("error", f"失败：{e}")
                return nid, "读取失败"
            finally:
                self._latching = None
            self.latch[nid] = vals
            for loop in self.loops:
                loop.produced.add(nid)
            self.say("info", "结果：" + "，".join(display_result(v) for v in vals))
            return nid, "下一步"
        if t in ("flow_ctl", "mail_reply") and not self.in_mail:
            raise RunError(f"“{TITLE[t]}”框只能用在“{MAIL_FLOW}”流程里")
        if t == "flow_ctl":
            why = self._flow_ctl(d)
            if why:
                self._fail_why = why
                self.say("error", f"失败：{why}")
                return nid, "失败"
            return nid, "下一步"
        if t == "mail_reply":
            self._reply(d, nid, cache)
            return nid, "下一步"
        if t == "wait":
            return nid, self._wait(d, nid, cache)
        if t == "branch":
            return nid, self._branch(d, nid, cache)
        if t == "reg_set":
            rid = d.get("ref")
            if rid not in self.regs:
                raise RunError("“写寄存器”框没有选择寄存器（或寄存器已被删除）")
            access = d.get("access", "整体")
            try:
                indices = self._indices(nid, d, cache, 1)
                raw = d.get("value", "") if d.get("src") == "固定值" else self._din(nid, 0, cache)
                v = self.register_store.write(rid, raw, access, indices)
            except (ReadFail, ValueError, TypeError, OverflowError) as exc:
                self._fail_why = f"写寄存器「{self.reg_names[rid]}」失败：{exc}"
                if not d.get("errmon"):  # 旧脚本未配置错误处理
                    raise RunError(self._fail_why) from exc
                self.say("error", self._fail_why)
                return nid, "失败"
            self.regs[rid] = v
            self._dirty.update(self._reg_watch.get(rid, ()))
            if self._hub:
                self._hub.write(rid, v)
            location = "、".join(registers.LABEL[key] + " " + str(x) for key, x in indices.items())
            detail = fmt(v) if access == "整体" else f"{access}{location}，共 {len(v)} 项"
            self.say("info", f"寄存器「{self.reg_names[rid]}」= {detail}")
            return nid, "下一步"
        # 以下是操作仪器的框：识别/点击/写入失败走“失败”出口
        try:
            # 启动本框的监控和记录日志期间也可能收到中断。进入仪器操作后不重放。
            if not self.in_handler and not self.in_mail and self._hub and self._hub.signal.is_set():
                try:
                    cache = self._checked_inputs(nid, cache)
                except ReadFail as exc:
                    raise ObjError(str(exc)) from exc
            if t == "command":
                o, inst = self.ctx.get(d.get("ref"), "command")
                self.ctx.click_command(o, inst)
            elif t == "error_ack":
                o, inst = self.ctx.get(d.get("ref"), "error")
                event = (self._trigger or {}).get("error_event") if self.in_handler else None
                acknowledge(self.ctx, o, inst, event)
            elif t == "go_home":
                insts = self.ctx.cfg.get("instruments") or []
                inst = next((i for i in insts if i.get("id") == d.get("inst")), insts[0] if len(insts) == 1 else None)
                if not inst:
                    raise RunError(f"“返回主页”框 #{nid} 没有选择仪器")
                self.ctx.go_home(inst)
                self.say("info", f"已在「{inst.get('name')}」的主页")
            elif t == "goto_page":
                o, inst = self.ctx.get(d.get("ref"), "page")
                self.ctx.goto_page(o, inst)
            elif t == "set_input":
                o, inst = self.ctx.get(d.get("ref"), "input")
                while True:
                    try:
                        v = self._write_value(nid, d, o, cache)
                        sent = self.ctx.write_input(o, inst, v, verify=d.get("verify") is not False)
                        break
                    except objects.RefreshInput:
                        # 仅在未开始写入时重取数据。已发送的命令、写入和表格行不重放。
                        try:
                            cache = self._checked_inputs(nid, self._reset_inputs(cache))
                        except ReadFail as exc:
                            raise ObjError(str(exc)) from exc
                if isinstance(sent, str) and sent != str(v):
                    self.say("info", f"「{o['name']}」请求 {v}，实际写入 {sent}")
                    v = sent
                if d.get("src") == "列表下一个值":
                    self._next[o["id"]] = self._next.get(o["id"], 0) + 1
                self._record_parameter(o["id"], v, "写入")
            return nid, "下一步"
        except ObjError as e:
            self._fail_why = str(e)
            self.say("error", f"失败：{e}")
            return nid, "失败"

    # ---- 数据连线（虚线）：被用到时才计算

    def _checked_inputs(self, nid, cache):
        """完成输入准备后再交出执行权。监控处理过的步骤只重取输入，不重进循环或重发动作。"""
        if self.in_handler or self.in_mail or not self._hub:
            return self._initial_inputs(nid, cache)
        while True:
            # 多次读取的间隔内也可能已执行过监控，单看当前队列会遗漏这种情况。
            before = self.ctx.handler_revision
            failure = None
            try:
                cache = self._initial_inputs(nid, cache)
            except ReadFail as exc:
                failure = exc
            self._check()
            if self._hub.signal.is_set():
                self._dispatch_monitors()
            if before == self.ctx.handler_revision:
                if failure is not None:
                    raise failure
                return cache
            cache = self._reset_inputs(cache)

    @staticmethod
    def _reset_inputs(cache):
        return {k: v for k, v in cache.items()
                if isinstance(k, tuple) and k[0] in ("activated", "loop", "entered")}

    def _initial_inputs(self, nid, cache):
        """首次采样也使用等待框配置的重试期限，实际读取错误与未到达的流程数据分开处理。"""
        n = self.nodes[nid]
        d = n.get("data") or {}
        # 所有接线仍由 input_plan.missing 统一判断到达。复合表达式按需解析未执行的纯数据源。
        if n["name"] in COND_DIN and compound_condition(d.get("cond") or {}):
            return cache
        if n["name"] != "wait" or d.get("mode") not in CONDITION_MODES:
            self._ready_inputs(nid, cache)
            return cache
        start = cache["activated", nid]
        deadline = start + num(d.get("max"), 600)
        interval = self._condition_interval(d.get("cond"))
        previous = None
        while self.clock() < deadline:
            try:
                self._ready_inputs(nid, cache)
                return cache
            except ReadFail as exc:
                if str(exc) != previous:
                    self.say("warn", f"读取失败，继续等待：{exc}")
                previous = str(exc)
                self._sleep(max(0, min(interval, deadline - self.clock())))
                cache = {("activated", nid): start}
        raise ConditionTimeout("等待超时，输入尚未就绪")

    def _ready_inputs(self, nid, cache):
        """同一轮先收齐所有实际接线的有效入口。固定值和必填项由启动检查验证。"""
        if ("ready", nid) in cache:
            return
        for i, label in enumerate(din_names(self.nodes[nid])):
            if label and self._din_edges(nid, i):
                try:
                    self._din(nid, i, cache)
                except ReadFail as exc:
                    raise ReadFail(f"#{nid}「{label}」← {self._src_desc(nid, i, cache)}：{exc}") from exc
        cache["ready", nid] = True

    def _indices(self, nid, d, cache, offset):
        return {key: self._din(nid, slot, cache) if d.get(key + "Src") == "数据输入" else d.get(key)
                for slot, key in enumerate(registers.AXES.get(d.get("access"), ()), offset)}

    def _din_edges(self, nid: str, k: int):
        n = self.nodes[nid]
        port = f"input_{EXEC_IN[n['name']] + k + 1}"
        return ((n.get("inputs") or {}).get(port) or {}).get("connections") or []

    def _src_desc(self, nid: str, k: int, cache: dict) -> str:
        c = cache.get(("connection", nid, k))
        if not c:
            return "未连线"
        src = self.nodes.get(str(c["node"])) or {}
        j = int(str(c["input"]).split("_")[1]) - len(OUTS.get(src.get("name"), [])) - 1
        outs = dout_names(src) if src else []
        return f"#{c['node']} {TITLE.get(src.get('name'), '?')}" + (f" {outs[j]}" if 0 <= j < len(outs) else "")

    def _dname(self, nid: str, k: int) -> str:
        nms = din_names(self.nodes[nid])
        return nms[k] if 0 <= k < len(nms) else f"数据{k + 1}"

    @property
    def _probes(self):
        return self.mail_probes if self.in_mail else self.main_probes

    def _din(self, nid: str, k: int, cache: dict):
        """框 nid 的第 k 个数据入口的值。没连线、读取失败抛 ReadFail。"""
        key = ("din", nid, k)
        if key in cache:
            return cache[key]
        edges = self._din_edges(nid, k)
        if not edges:
            raise ReadFail(f"框 #{nid} 的“{self._dname(nid, k)}”数据入口没有连线")
        plan = self.ctx.input_plan
        memo = cache.setdefault("availability", {})
        failure = None
        for c in edges:
            if plan and plan.unavailable(str(c["node"]), self.latch, memo):
                continue
            cache["connection", nid, k] = c
            try:
                value = self._read_edge(nid, k, c, cache)
            except ReadFail as exc:
                failure = exc
                continue
            cache[key] = value
            return value
        if failure:
            raise failure
        raise ReadFail(f"框 #{nid} 的“{self._dname(nid, k)}”数据入口尚无可用来源")

    def _read_edge(self, nid, k, c, cache):
        t = self.nodes[nid]["name"]
        src = str(c["node"])
        if src not in self.nodes:
            raise ReadFail(f"“{TITLE[t]}”框 #{nid} 的数据来源框已被删除")
        st = self.nodes[src]["name"]
        j = int(str(c["input"]).split("_")[1]) - len(OUTS.get(st, [])) - 1
        nout = len(dout_names(self.nodes[src]))
        if st not in DOUT or not 0 <= j < max(nout, 1):
            raise RunError(f"“{TITLE[t]}”框 #{nid} 的数据入口连到了 #{src} 的执行出口")
        port = f"input_{EXEC_IN[t] + k + 1}"
        try:
            value = self._dout(src, j, cache)
        except (ReadFail, RunError) as exc:
            self._probes.record(nid, port, error=exc, wire=(src, c["input"]))
            raise
        self._probes.record(nid, port, value, wire=(src, c["input"]))
        self._mark(src, nid, c["input"], port)
        return value

    def _dout(self, nid: str, j: int, cache: dict):
        """取某个框第 j 个数据出口的值。同一次求值内缓存结果，并更新界面显示和探针。"""
        key = ("dout", nid, j)
        if key in cache:
            v = cache[key]
            if isinstance(v, ReadFail):
                raise v
            if v is _BUSY:   # 正在算这个出口时又要用它：数据连线成环
                raise RunError(f"#{nid} {TITLE[self.nodes[nid]['name']]} 的数据连线绕回了自己（成环），没法计算")
            return v
        cache[key] = _BUSY
        node = self.nodes[nid]
        port = f"output_{len(OUTS[node['name']]) + j + 1}"
        # 下游多次读取同一快照不算源框再次执行。
        latched = node["name"] in ("loop", "while") or (
            node["name"] in EXEC_OPT and exec_linked(node) and self._latching != nid)
        # A multi-output node may be asked for its second port first.
        step_data = False
        if not latched and self._latching != nid and ("entered", nid) not in cache:
            cache["entered", nid] = True
            hit = not self.in_mail and nid in self.breakpoints
            self._before_node(nid)
            step_data = hit and self.step_mode
        if node["name"] == "reg_get" or node["name"] in data_ops.OPS:
            self.values.pop(f"#{nid}.{j}", None)
        try:
            if not latched:
                self._ready_inputs(nid, cache)
            v = self._eval_dout(nid, j, cache)
            if self.nodes[nid]["name"] == "calc" and not math.isfinite(v):
                raise ReadFail(f"“计算”框 #{nid}：结果不是有限数值")
        except (ReadFail, ObjError, ValueError, ZeroDivisionError, TypeError, OverflowError, TimeoutError,
                window.win32gui.error) as e:
            cache[key] = e if isinstance(e, ReadFail) else ReadFail(f"#{nid} {TITLE[node['name']]}：{e}")
            self._probes.record(nid, port, error=cache[key])
            raise cache[key]
        except RunError as exc:
            cache.pop(key, None)
            self._probes.record(nid, port, error=exc)
            raise
        except BaseException:
            cache.pop(key, None)
            raise
        cache[key] = v
        if not latched:
            self._probes.record(nid, port, v)
        if step_data and self.step_mode:
            # 从按需数据框单步返回时，先暂停，再允许下游写入。
            self.pause()
            self._check()
        n = self.nodes[nid]
        nms = dout_names(n) if n["name"] != "read_output" else DOUT["read_output"]
        nm = nms[min(j, len(nms) - 1)]
        if n["name"] == "loop" and j:
            nm = self.ctx.name(n["data"]["refs"][j - 1])
        if n["name"] == "read_output":   # 显示成“#30 光谱图·峰值”
            try:
                o, _ = self.ctx.get((n.get("data") or {}).get("ref"), "output")
                fm = P(o, "形式", "输出框")
                nm = o["name"] + ("·" + qtys_of(n.get("data") or {}, fm)[j] if fm in GRAPH_FORMS else "")
            except Exception:
                pass
        self.values[f"#{nid}.{j}"] = {"id": f"#{nid}.{j}", "name": f"#{nid} {nm}",
                                      "inst": TITLE[self.nodes[nid]["name"]], "kind": "数据",
                                      "value": f"{v:.6g}" if isinstance(v, float) else display_result(v),
                                      "t": time.strftime("%H:%M:%S")}
        return v

    def _eval_dout(self, nid: str, j: int, cache: dict):
        """真正计算数据出口的值：循环变量、锁存结果、寄存器、仪器读数、常数、数据处理和计算。"""
        n = self.nodes[nid]
        if n["name"] in ("loop", "while"):
            if nid not in self.latch:
                raise ReadFail(f"循环 #{nid} 没有活动的循环变量")
            return self.latch[nid][j]
        if n["name"] in EXEC_OPT and exec_linked(n) and self._latching != nid:   # 连进执行顺序的：用上次执行的结果
            if nid not in self.latch:
                raise ReadFail(f"“{TITLE[n['name']]}”框 #{nid} 还没有执行到，没有结果（它连在执行顺序里，执行到时才读取/计算）")
            vals = self.latch[nid]
            if j >= len(vals):
                raise ReadFail(f"“{TITLE[n['name']]}”框 #{nid} 没有第 {j + 1} 个接口")
            return vals[j]
        t, d = n["name"], n.get("data") or {}
        if t == "reg_get":
            if d.get("ref") not in self.regs:
                raise ReadFail(f"“读寄存器”框 #{nid} 没有选择寄存器")
            rid = d["ref"]
            access = d.get("access", "整体")
            if access == "整体":
                return self.regs[rid]
            indices = self._indices(nid, d, cache, 0)
            return registers.read_part(self.register_store.active[rid][0], self.regs[rid], access, indices)
        if t == "read_output":
            o, inst = self.ctx.get(d.get("ref"), "output")
            fm = P(o, "形式", "输出框")
            if fm in GRAPH_FORMS and P(o, "采样方式") == "自动":   # 自动采样的谱图、康托图为省资源不读数值
                raise RunError(f"“输出参数”框 #{nid}：{fm}「{o['name']}」是自动采样，只判断是否还在变化，不读数值（改成流程采样）")
            if fm not in GRAPH_FORMS:   # 输出框、指示灯：读数
                v = self.ctx.read_output(o, inst)
                self._record_parameter(o["id"], v, "读取")
                # The object tester and mail view use tab-separated text. Data wires carry matrices.
                from .controls import kind_of, table_values
                source = P(o, "回读来源")
                target = self.ctx.get(source, "input")[0] if source else o
                if kind_of(target, bool(source)) == "表格":
                    return [[float(cell) for cell in row] for row in table_values(target, v)]
                return v
            qs = qtys_of(d, fm)
            if j >= len(qs):
                raise ReadFail(f"“输出参数”框 #{nid} 没有第 {j + 1} 个接口")
            q = qs[j]
            opt = lambda k: num(d.get(k), None) if d.get(k) not in (None, "") else None   # noqa: E731
            ck = (fm, o["id"])   # 同一次计算里，几个框用同一个图时只读一次
            if fm == "谱图":
                if ck not in cache:
                    c = self.ctx.read_curve(o, inst)
                    self.say("info", f"读取谱图「{o['name']}」：{len(c['x'])} 点，X {c['x'][0]:.6g}~{c['x'][-1]:.6g}（{c['how']}）")
                    cache[ck] = c
            elif ck not in cache:
                c = self.ctx.read_contour(o, inst)
                self.say("info", f"读取康托图「{o['name']}」：{len(c['x'])}×{len(c['y'])} 像素，"
                                 f"X {c['x'][0]:.6g}~{c['x'][-1]:.6g}，Y {c['y'][-1]:.6g}~{c['y'][0]:.6g}（{c['how']}）")
                cache[ck] = c
            c = cache[ck]
            if q in graph_samples.RAW_TYPES:
                sample_key = ("samples", *ck)
                if sample_key not in cache:
                    cache[sample_key] = graph_samples.samples(c, o["props"])
                return graph_samples.output(cache[sample_key], q, o["props"])
            if fm == "谱图":
                return objects.vision.curve_stats(c["x"], c["y"], q, opt("x"))
            try:
                return objects.vision.contour_stats(c["x"], c["y"], c["z"], q, (opt("x"), opt("y")), opt("thr"))
            except ValueError as e:
                raise ReadFail(f"“输出参数”框 #{nid}：{e}")
        if t == "mail_recv":   # 这次收到的邮件命令正文里的数
            if not self._mail or self._mail["nid"] != nid:
                raise ReadFail(f"“邮件接收”框 #{nid} 不是这次收到的命令，没有数值")
            if self._mail["value"] is None:
                raise ReadFail(f"“邮件接收”框 #{nid} 的通知正文选的是“忽略”，没有数值")
            return self._mail["value"]
        if t == "const":
            constants = self._mail_source.get("constants", {}) if self.in_mail else self.constants
            return constants[nid] if nid in constants else constant_value(d)
        if t in data_ops.OPS:
            result = data_ops.evaluate(t, d, lambda i: self._din(nid, i, cache), self.timers, self.clock)
            if isinstance(result, float) and not math.isfinite(result):
                raise ValueError("计算结果超出数值范围")
            return result
        if t == "calc":
            op = d.get("op") or "加 A+B"
            if op not in CALC:
                raise RunError(f"不认识的运算：{op}")
            nin = CALC[op][0]
            vals = []
            for k, key in list(enumerate(("a", "b")))[:nin]:
                v = self._din(nid, k, cache) if self._din_edges(nid, k) else d.get(key)
                if v in (None, ""):
                    raise ReadFail(f"“计算”框 #{nid} 的 {'AB'[k]} 没有连线，也没有填常数")
                fv = float(v) if isinstance(v, (float, int)) else conditions.number(v)
                if not math.isfinite(fv):
                    raise ReadFail(f"“计算”框 #{nid} 的 {'AB'[k]}「{v}」不是数字")
                vals.append(fv)
            a = vals[0]
            b = vals[1] if nin > 1 else None
            if op in ("除 A÷B", "取余数 A÷B") and b == 0:
                raise ReadFail(f"“计算”框 #{nid}：除数为 0")
            if op in ("常用对数 lg A", "自然对数 ln A") and a <= 0:
                raise ReadFail(f"“计算”框 #{nid}：对数的 A 必须大于 0（现在是 {fmt(a)}）")
            if op == "取余数 A÷B":
                pair = ("divmod", nid)
                if pair not in cache:
                    try:
                        cache[pair] = decimal_divmod(a, b)
                    except OverflowError as exc:
                        raise ReadFail(f"“计算”框 #{nid}：商超出数值范围") from exc
                return cache[pair][j]
            try:
                r = {"加 A+B": lambda: a + b, "减 A−B": lambda: a - b, "乘 A×B": lambda: a * b, "除 A÷B": lambda: a / b,
                     "乘方 A^B": lambda: a ** b, "常用对数 lg A": lambda: math.log10(a), "自然对数 ln A": lambda: math.log(a),
                     "最大值 max(A,B)": lambda: max(a, b), "最小值 min(A,B)": lambda: min(a, b), "绝对值 |A|": lambda: abs(a),
                     "保留小数 A保留B位": lambda: round(a, int(b))}[op]()
            except OverflowError:
                raise ReadFail(f"“计算”框 #{nid}：结果太大")
            if isinstance(r, complex):
                raise ReadFail(f"“计算”框 #{nid}：负数的非整数次方没有实数结果")
            return float(r)
        raise RunError(f"#{nid} 不是数据框")

    # ---- 通知（邮件 + 界面提醒）

    def _handler_has_notify(self, mid: str, port: str) -> bool:
        n = self.nodes[mid]
        conns = ((n.get("outputs") or {}).get(f"output_{OUTS['monitor'].index(port) + 1}") or {}).get("connections") or []
        todo, seen = [str(c["node"]) for c in conns], set()
        while todo:
            k = todo.pop()
            if k in seen or k not in self.nodes:
                continue
            seen.add(k)
            if self.nodes[k].get("name") == "notify":
                return True
            for out in (self.nodes[k].get("outputs") or {}).values():
                todo += [str(c["node"]) for c in out.get("connections") or []]
        return False

    def _trigger_shots(self, mid: str, port: str) -> list[tuple[str, bytes]]:
        """监控器触发那一刻：各仪器主窗口（含盖在上面的弹窗）和弹窗的截图。监控流程里没有通知框就不截。"""
        if not self._handler_has_notify(mid, port):
            return []
        shots, t = [], time.strftime("%H%M%S")
        for inst in self.ctx.cfg.get("instruments") or []:
            self._check()
            try:
                h = self.ctx.inst_hwnd(inst)
            except (WindowGone, ObjError):
                continue
            try:
                img, _, _ = capture.grab_window(h, True)
                shots.append((f"触发时_{inst['name']}_{t}.png", vision.png_bytes(img)))
                for k, p in enumerate(window.alert_popups(window.info(h))):
                    self._check()
                    pi = capture.print_window(p["hwnd"])
                    if pi is not None:
                        shots.append((f"触发时_{inst['name']}_弹窗{k + 1}_{t}.png", vision.png_bytes(pi)))
            except (Stopped, inputq.Aborted):
                raise
            except Exception as e:   # noqa: BLE001  截图失败不影响处理
                log.warning("触发截图失败：%r", e)
        return shots

    def _register_lines(self, notification):
        selected = notification.get("regList") or []
        if not isinstance(selected, list):
            return []
        ids = {key for key in selected if isinstance(key, str)}
        rows = [f"  {self.reg_names[k]}：{fmt(v)}" for k, v in self.regs.items() if k in ids]
        return ["【寄存器】", *rows, ""] if rows else []

    def _notify(self, o: dict, inst: dict, source: str, nid: str | None = None, cache=None) -> None:
        """发送一条通知：先做防刷屏判断，在界面提醒，再异步发送邮件。"""
        ctx, now = self.ctx, time.monotonic()
        gap = num(P(o, "防刷屏间隔(秒)"), 0)
        last = self._notify_last.get(o["id"])
        if gap > 0 and last is not None and now - last < gap:
            self.say("info", f"通知「{o['name']}」{gap:g} 秒内已发过，这次跳过（防刷屏）")
            return
        self._notify_last[o["id"]] = now
        subject, text, atts, loop_info = self.notification_content(o, inst, source, nid, cache)

        popup = P(o, "界面弹出提醒", "是") != "否"
        self.say("alert" if popup else "info", f"通知「{o['name']}」：{source}" + loop_info)
        to = mailer.recipients(P(o, "收件人"))
        if not to:
            self.say("warn", f"通知「{o['name']}」没有填收件人，只在界面提醒")
            return
        if not (ctx.settings.get("smtp_host") or "").strip():
            self.say("warn", f"全局设置里没有配置邮件服务器，通知「{o['name']}」的邮件没有发送")
            return
        name = o["name"]

        def done(err):
            if err:
                self.say("alert", f"通知「{name}」的邮件发送失败：{err}")
            else:
                self.say("info", f"通知「{name}」的邮件已发送给 {', '.join(to)}" + (f"（{len(atts)} 张截图）" if atts else ""))
        self._check()
        mailer.send_async(dict(ctx.settings), to, subject, text, atts, done)

    def notification_content(self, o, inst, source, nid=None, cache=None):
        """生成本次正文与附件，调用方决定是否发送。"""
        ctx = self.ctx
        loops = self.loops
        lp = loops[-1] if loops else None
        cur = lp.current if lp else {}
        var = {"仪器名": inst["name"], "触发时间": time.strftime("%Y-%m-%d %H:%M:%S"), "触发来源": source,
               "循环序号": f"{lp.label} 第 {lp.progress} 轮" if lp else "（不在循环中）",
               "列表值": "，".join(f"{ctx.name(k)}={v}" for k, v in cur.items()) or "（无）"}
        fill = lambda s: re.sub(r"\{(仪器名|触发时间|触发来源|循环序号|列表值)\}", lambda m: var[m.group(1)], s or "")  # noqa: E731
        subject = fill(P(o, "邮件标题") or "【InstrUser_VeloSpectra】{仪器名} 通知：{触发来源}")
        body = [fill(P(o, "正文模板") or "仪器：{仪器名}\n时间：{触发时间}\n来源：{触发来源}\n{循环序号}  {列表值}"), ""]

        # 输出列表：当前读数
        outs = [x for x in o.get("outList") or [] if x in ctx.objs and ctx.objs[x][2] == "output"
                and P(ctx.objs[x][0], "形式") not in GRAPH_FORMS]
        if outs:
            body.append("【输出读数】")
            for oid in outs:
                oo, oi = ctx.get(oid, "output")
                try:
                    v = ctx.read_output(oo, oi)
                    self._record_parameter(oid, v, "读取")
                    body.append(f"  {oi['name']} / {oo['name']}：{v:g}" if isinstance(v, float) else f"  {oi['name']} / {oo['name']}：{v}")
                except (ObjError, WindowGone, OSError, window.win32gui.error) as e:
                    body.append(f"  {oi['name']} / {oo['name']}：读取失败（{e}）")
            body.append("")
        # 连进通知框的数据
        if nid is not None:
            body += self._din_lines(nid, cache)
        body += ["【流程状态】", "  " + self.flow_status(), ""]
        body += self._register_lines(o)
        # 截图列表：识别成功的才附上
        atts, skipped = list((self._trigger or {}).get("shots") or []) if self.in_handler else [], []
        for k, sid in enumerate(x for x in o.get("shotList") or [] if x in ctx.objs):
            so, si, kind = ctx.objs[sid]
            try:
                if kind == "page":
                    r = ctx.find_page(so, si, quiet=True)
                    if not r:
                        raise ObjError("当前不在这个页面")
                    img = r[1]
                elif kind == "output" and P(so, "形式") in GRAPH_FORMS:
                    _, img, _, (x, y, w, h) = ctx._locate_box(so, si, "框位置")
                    img = img[y:y + h, x:x + w]
                else:
                    continue
                atts.append((f"{k + 1:02d}_{si['name']}_{so['name']}.png", vision.png_bytes(img)))
            except (ObjError, WindowGone) as e:
                skipped.append(f"  {si['name']} / {so['name']}：{e}")
        if skipped:
            body += ["【截图列表中跳过的项】"] + skipped + [""]
        if atts:
            body.append(f"附件：{len(atts)} 张截图")
        body.append("\n—— 由 InstrUser_VeloSpectra 自动发送")
        text = "\n".join(body)

        return subject, text, atts, (f"（{var['循环序号']}）" if lp else "")

    def _din_lines(self, nid: str, cache=None) -> list[str]:
        ds, dc = [], {} if cache is None else cache
        for k, nm_ in enumerate(din_names(self.nodes[nid])):
            if not nm_ or not self._din_edges(nid, k):
                continue
            v = self._din(nid, k, dc)
            ds.append(f"  {nm_}（{self._src_desc(nid, k, dc)}）：" + fmt(v))
        return ["【数据】"] + ds + [""] if ds else []

    def _reply(self, d: dict, nid: str, cache=None) -> None:
        """回复邮件：发给这条邮件命令的发件人，带上流程状态和寄存器。"""
        msg, val = self._mail["msg"], self._mail["value"]
        var = {"命令": msg["subject"], "数值": fmt(val) if val is not None else "（无）", "发件人": msg["from"],
               "时间": time.strftime("%Y-%m-%d %H:%M:%S"), "原因": (self._trigger or {}).get("src", "") if self.in_handler else ""}
        text = re.sub(r"\{(命令|数值|发件人|时间|原因)\}", lambda m: var[m.group(1)], d.get("text") or "已执行命令「{命令}」。")
        body = [text, ""] + self._din_lines(nid, cache) + ["【流程状态】", "  " + self.flow_status(), ""]
        recv = self.nodes[self._mail["nid"]]["data"]["recv"]
        notification, _ = self.ctx.get(recv, "notify")
        body += self._register_lines(notification)
        body.append("—— 由 InstrUser_VeloSpectra 自动回复")
        st = dict(self.ctx.settings)
        if not (st.get("smtp_host") or "").strip():
            self.say("warn", "全局设置里没有配置发送邮件的服务器，回复邮件没有发送")
            return
        to, subj = msg["from"], "Re: " + msg["subject"]
        self.say("info", f"回复邮件给 {to}")

        def done(err):
            self.say("alert" if err else "info", f"回复邮件发送失败：{err}" if err else f"回复邮件已发送给 {to}")
        self._check()
        mailer.send_async(st, [to], subj, "\n".join(body), [], done)

    # ---- 循环

    def _condition_interval(self, cond):
        refs = {r for leaf in leaves(cond)
                for r in (leaf.get("ref"), leaf.get("ref2") if leaf.get("rhs") == "输出参数" else None)
                if r and r in self.ctx.objs}
        return max(0.2, min((num(P(self.ctx.get(r)[0], "采样间隔(ms)"), 1000) / 1000
                             for r in refs), default=0.2))

    def _next_round(self, lp):
        # 只撤销本循环体产生的值。退出时保留最后一次结果供下游使用。
        for src in lp.produced:
            self.latch.pop(src, None)
        lp.produced.clear()
        lp.i += 1
        # 在真正进入循环体时发布本轮快照，读取变量不会重新执行循环条件。
        from .controls import binary, kind_of, table_values
        values = [lp.i + 1]
        for ref, raw in lp.current.items():
            obj = self.ctx.get(ref, "input")[0]
            kind = kind_of(obj, True)
            if kind in ("数字", "滑块"):
                raw = float(raw.replace(",", "."))
            elif kind == "开关":
                raw = bool(binary(raw))
            elif kind == "表格":
                raw = [[float(v) for v in row] for row in table_values(obj, raw)]
            values.append(raw)
        self.latch[lp.node] = values
        for j, val in enumerate(values):
            self._probes.record(lp.node, f"output_{3+j}", val)

    def _begin_while(self, nid: str, d: dict) -> LoopState:
        # 每次经过入口只判断一次。回边只补足采样间隔，循环体的耗时也计入间隔。
        cond = d["cond"]
        if self.loops and self.loops[-1].node == nid:
            lp = self.loops.pop()
            self._sleep(max(0, min(lp.next_check, lp.deadline) - self.clock()))
        else:
            lp = LoopState(nid, "条件循环", None)
            limit = num(d.get("max"), 0)
            lp.deadline = self.clock() + limit if limit else math.inf
        if self.clock() >= lp.deadline:
            raise ConditionTimeout("条件循环超时")
        lp.next_check = self.clock() + self._condition_interval(cond)
        return lp

    def _while(self, nid: str, d: dict, cache=None) -> str:
        """条件循环的一次判断，返回出口名：循环体、完成、超时或读取失败。"""
        cache = {} if cache is None else cache
        try:
            lp = cache.get(("loop", nid)) or self._begin_while(nid, d)
        except ConditionTimeout:
            self._fail_why = "条件循环超时"
            return "超时"
        if self.clock() < lp.deadline:
            try:
                cache["deadline", nid] = lp.deadline
                matched = self._cond(d["cond"], cache, nid)
            except ConditionTimeout:
                self._fail_why = "条件循环超时"
                return "超时"
            except ReadFail as exc:
                self._fail_why = str(exc)
                self.say("error", f"条件循环读取失败：{exc}")
                return "读取失败"
            if self.clock() < lp.deadline:
                if matched != (d.get("sense") == "成立时退出"):
                    self._next_round(lp)
                    self.loops.append(lp)
                    self.say("info", f"条件循环 第 {lp.i + 1} 轮")
                    return "循环体"
                self.say("info", f"条件循环完成（共 {lp.i + 1} 轮）")
                return "完成"
        self._fail_why = "条件循环超时"
        self.say("warn", self._fail_why)
        return "超时"

    def _loop(self, nid: str, d: dict) -> str:
        if self.loops and self.loops[-1].node == nid:
            lp = self.loops[-1]
        else:
            lp = self._new_loop(nid, d)
            self.loops.append(lp)
        if lp.i + 1 < lp.total:
            self._next_round(lp)
            vals = lp.current
            desc = "，".join(f"{self.ctx.name(k)}={v}" for k, v in vals.items())
            self.say("info", f"{lp.label} 第 {lp.progress} 轮" + (f"：{desc}" if desc else ""))
            return "循环体"
        self.loops.pop()
        self.say("info", f"{lp.label} 完成（共 {lp.total} 轮）")
        return "完成"

    def _new_loop(self, nid: str, d: dict) -> LoopState:
        if d.get("mode") == "固定次数":
            n = int(num(d.get("n"), 0))
            return LoopState(nid, f"次数循环（{n} 次）", n)
        refs = [r for r in d.get("refs") or [] if r]
        if not refs:
            raise RunError("列表循环没有选择参数")
        paired = len(refs) > 1 and d.get("combo", "配对") == "配对"
        lists = [self._list_values(self.ctx.get(r, "input")[0], paired) for r in refs]
        if len(refs) == 1 or paired:
            return LoopState(nid, "次数循环（列表）" if len(refs) == 1 else "次数循环（配对）", min(map(len, lists)), refs, lists)
        return LoopState(nid, "次数循环（组合）", math.prod(map(len, lists)), refs, lists, paired=False)

    @staticmethod
    def _list_values(o: dict, paired=False) -> list[str]:
        from .controls import list_rows
        try:
            vals = [value for _, value in list_rows(o, paired)]
        except ObjError as exc:
            raise RunError(f"「{o['name']}」{exc}") from exc
        if not vals:
            raise RunError(f"「{o['name']}」的值列表是空的")
        return vals

    def _write_value(self, nid, d, o, cache):
        if d.get("src") == "数据输入":
            try:
                dv = self._din(nid, 0, cache)
            except ReadFail as e:
                raise ObjError(f"数据输入读取失败：{e}")
            numeric = P(o, "数据类型", "数字") in ("数字", "滑块")
            # An empty wire must never request the device's configured default.
            if numeric and (dv is None or isinstance(dv, str) and not objects.numeric_input(dv)):
                raise ObjError("数据输入需要有效数值，未写入仪器")
            if isinstance(dv, bool) and numeric:
                v = str(int(dv))
            elif isinstance(dv, float):
                # Keep enough digits to recover the original float. fmt is only for display.
                v = str(int(dv)) if dv.is_integer() and abs(dv) < 1e15 else str(dv)
            else:
                v = fmt(dv)
        else:
            v = self._input_value(d, o)
        return v

    def _input_value(self, d: dict, o: dict) -> str:
        src = d.get("src", "固定值")
        if src == "当前循环的列表值":
            for lp in reversed(self.loops):
                current = lp.current
                if o["id"] in current:
                    return current[o["id"]]
            raise RunError(f"「{o['name']}」的值来源是“当前循环的列表值”，但它不在任何正在运行的列表循环里")
        if src == "列表下一个值":
            vals = self._list_values(o)
            return vals[self._next.get(o["id"], 0) % len(vals)]
        v = d.get("value")
        if v in (None, ""):
            raise RunError(f"「{o['name']}」没有填写固定值")
        return str(v)

    # ---- 读取输出与条件

    def _branch(self, d: dict, nid: str, cache=None) -> str:
        try:
            r = self._cond(d.get("cond") or {}, cache if cache is not None else {}, nid)
        except ReadFail as e:
            self._fail_why = str(e)
            self.say("error", f"读取失败：{e}")
            return "读取失败"
        self.say("info", f"分支：{'是' if r else '否'}")
        return "是" if r else "否"

    # ---- 等待

    def _wait(self, d: dict, nid: str, cache=None) -> str:
        """执行等待框（固定时间、图形稳定、页面出现或条件成立），返回出口名：满足、超时或读取失败。"""
        mode = d.get("mode", "固定时间")
        if mode == "固定时间":
            sec = num(d.get("sec"), 0)
            self._sleep(sec)
            return "满足"
        mx = num(d.get("max"), 0)
        if mx <= 0:
            mx = 600
            self.say("warn", "等待框没有设置最长等待时间，按 600 秒处理")
        deadline = (cache or {}).get(("activated", nid), self.clock()) + mx

        def timeout():
            return self.clock() >= deadline

        def poll(interval):
            remaining = deadline - self.clock()
            if remaining > 0:
                self._sleep(min(interval, remaining))

        if mode == "图形稳定":
            o, inst = self.ctx.get(d.get("ref"), "output")
            stable = num(P(o, "稳定时间(秒)"), 5)
            iv = self._graph_interval(o)
            cache, prev, since, err = {}, None, self.clock(), None
            while not timeout():
                try:
                    cur = self.ctx.graph_frame(o, inst, cache)
                    err = None
                except ObjError as e:
                    if err != str(e):
                        self.say("warn", f"读取图形失败，继续等待：{e}")
                    err, cur = str(e), None
                if cur is None or frames_differ(prev, cur):
                    since = self.clock()
                prev = cur
                if cur is not None and self.clock() - since >= stable and not timeout():
                    self._record_parameter(o["id"], "已稳定", "读取")
                    self.say("info", f"「{o['name']}」已稳定 {stable:g} 秒")
                    return "满足"
                poll(iv)
        elif mode == "页面出现":
            o, inst = self.ctx.get(d.get("page"), "page")
            while not timeout():
                if self.ctx.find_page(o, inst, quiet=True) and not timeout():
                    self.say("info", f"页面「{o['name']}」已出现")
                    return "满足"
                poll(1.0)
        elif mode in CONDITION_MODES:
            cond = d.get("cond") or {}
            iv = self._condition_interval(cond)
            last_err = None
            while not timeout():
                try:
                    sample, cache = cache if cache is not None else {}, None
                    sample["deadline", nid] = deadline
                    if self._cond(cond, sample, nid) and not timeout():
                        return "满足"
                    last_err = None
                except ConditionTimeout:
                    break
                except ReadFail as e:
                    if compound_condition(cond):
                        self._fail_why = str(e)
                        self.say("error", f"条件读取失败：{e}")
                        return "读取失败"
                    if last_err != str(e):
                        self.say("warn", f"读取失败，继续等待：{e}")
                    last_err = str(e)
                poll(iv)
        else:
            raise RunError(f"不认识的等待方式：{mode}")
        self._fail_why = f"等待超时（{mx:g} 秒）"
        self.say("warn", self._fail_why)
        return "超时"
