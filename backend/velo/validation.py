# SPDX-License-Identifier: GPL-3.0-only
"""启动前的静态检查。只读取配置，不截图、不连接邮箱、不发送键鼠事件。"""
from __future__ import annotations

import math
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter

from .objects import P, num, numeric_input, ObjError
from . import engine as eng, registers, conditions


def validate(ctx, nodes, flow, start_node=None, *, manual=False):
    try:
        return FlowCheck(ctx, nodes, flow, manual=manual).run(start_node)
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise RuntimeError(f"框图配置格式无效：{exc}") from exc


class InputPlan:
    """端口之间取交集，端口内取并集。按需数据框递归使用相同的判定。"""
    def __init__(self, nodes, sources):
        self.sources = sources
        self.latched = {k for k, n in nodes.items() if n["name"] in ("mail_recv", "loop", "while") or
                        (n["name"] in eng.EXEC_OPT and eng.exec_linked(n))}
        self.multiple = any(len(group) > 1 for ports in sources.values() for group in ports.values())
        TopologicalSorter({k: {src for group in ports.values() for src in group}
                           for k, ports in sources.items()}).prepare()

    def unavailable(self, src, ready, memo):
        if src in self.latched:
            return frozenset() if src in ready else frozenset([src])
        if src not in memo:
            memo[src] = self.missing(src, ready, memo)
        return memo[src]

    def missing(self, node, ready, memo=None):
        memo = {} if memo is None else memo
        missing = set()
        for group in self.sources.get(node, {}).values():
            alternatives = set()
            for src in group:
                blocked = self.unavailable(src, ready, memo)
                if not blocked:
                    break
                alternatives.update(blocked)
            else:
                missing.update(alternatives)
        return frozenset(missing)


class FlowPaths:
    """按 (框号, 活动循环栈) 建图。成功、失败和跳出循环共享同一张控制流图。"""
    def __init__(self, check, roots, handler=False):
        """从起点沿执行线展开所有可达状态（框号加所在循环栈），同时检查循环、跳出和出口连线。"""
        self.roots = [(k, ()) for k in roots]
        self.edges = {}
        self.reverse = defaultdict(set)
        self.exits = set()
        self.by_node = defaultdict(set)
        todo = deque(self.roots)
        while todo:
            state = todo.popleft()
            if state in self.edges:
                continue
            k, stack = state
            self.by_node[k].add(state)
            self.edges[state] = []
            t = check.nodes[k]["name"]
            if t in ("monitor", "const") or t == "monitor_end" and not handler:
                check.error(k, "执行路径不能进入此框")
            if stack and t in ("end", "monitor_end"):
                check.error(stack[-1], f"循环体直接到达结束框 #{k}，请接回循环入口或使用跳出循环")
            if t == "break":
                if not stack:
                    check.error(k, "跳出循环不在循环体内")
                    steps = []
                else:
                    steps = [(check.routes[stack[-1]][1], stack[:-1])]
            elif t in ("loop", "while"):
                body, done = check.routes[k]
                if not check.manual and (not body or not done):
                    check.error(k, "循环体和完成出口都需要连线")
                if k in stack:
                    if stack[-1] != k:
                        check.error(k, "不能从内层循环直接跳回外层，请先跳出内层")
                        continue
                    steps = [(body, stack), (done, stack[:-1])]
                else:
                    steps = [(body, stack + (k,))]
                    if t == "while" or check.manual and not body:
                        steps.append((done, stack))
            else:
                steps = [(dest, stack) for dest in check.routes[k]]
            if check.manual:
                # 未接的出口不构成绕过监控终点的额外执行路径。
                steps = [(dest, active) for dest, active in steps if dest is not None]
            if not steps:
                self.exits.add(state)
            links = [(dest, active, False) for dest, active in steps]
            if k in check.error_routes:
                active = stack[:-1] if t == "while" and stack and stack[-1] == k else stack
                links.append((check.error_routes[k], active, True))
            for dest, active, failed in links:
                if dest is None:
                    if not check.manual and (not check.mail or handler or t == "mail_recv"):
                        check.error(k, "执行出口缺少连线")
                    self.exits.add(state)
                    continue
                target = dest, active
                self.edges[state].append((target, failed))
                self.reverse[target].add(state)
                todo.append(target)
        self.escapes = {}
        trapped = {k for k, _ in self.edges.keys() - self.can_exit_without(None)}
        if trapped:
            check.issues.append("执行路径没有出口，涉及框 #" + ", #".join(sorted(trapped)))

    def can_exit_without(self, excluded):
        """反向查找绕开指定框仍能到达出口的状态，排除该框的所有循环上下文。"""
        if excluded not in self.escapes:
            seen = set()
            todo = deque(self.exits)
            while todo:
                state = todo.popleft()
                if state[0] != excluded and state not in seen:
                    seen.add(state)
                    todo.extend(self.reverse[state])
            self.escapes[excluded] = seen
        return self.escapes[excluded]

    def postdominates(self, last, first):
        return (first in self.by_node and last in self.by_node and
                self.by_node[first].isdisjoint(self.can_exit_without(last)))


class FlowCheck:
    def __init__(self, ctx, nodes, flow, *, manual=False):
        self.manual = manual
        self.ctx = ctx
        self.nodes = nodes
        self.mail = flow == eng.MAIL_FLOW
        self.mods = ctx.cfg["flow"]["drawflow"]
        self.regs = registers.definitions(ctx.cfg)
        self.routes = {}
        self.error_routes = {}
        self.sources = {}
        self.source_types = defaultdict(set)
        self.loops = {}
        self.issues = []
        self.ctx.monitor_ends = {}
        self.reached = set()
        self.has_timers = any(n["name"] == "time_op" and (n.get("data") or {}).get("op")
                              in ("启动计时器", "读取计时器") for n in nodes.values())

    def error(self, k, why):
        self.issues.append(f"框 #{k}「{eng.TITLE.get(self.nodes[k]['name'], '?')}」{why}")

    def obj(self, k, ref, kind):
        """取出框引用的对象并检查标定是否完整，问题记到框 k 上。对象不存在时返回 None。"""
        try:
            obj, inst = self.ctx.get(ref, kind)
        except ObjError as e:
            self.error(k, str(e))
            return None
        owners = [inst] if kind != "notify" else []
        if kind == "notify" and P(obj, "方向", "发送") == "发送":
            for oid in (obj.get("shotList") or []) + (obj.get("outList") or []):
                dep = self.ctx.objs.get(oid)
                if dep and dep[2] in ("page", "output"):
                    owners.append(dep[1])
        for owner in owners:
            try:
                self.ctx.require_instrument(owner)
            except ObjError as exc:
                self.error(k, str(exc))
        if kind == "output" and P(obj, "回读来源"):
            src = self.obj(k, P(obj, "回读来源"), "input")
            if src and (P(src, "允许读取当前值") != "是" or self.ctx.objs[src["id"]][1] is not inst):
                self.error(k, "无效的输入回读来源")
            return obj
        if kind == "input" or kind == "output" and P(obj, "形式") == "进度条":
            from .controls import button_confirm, slider_mode, scale_spec, radio_shape
            try:
                if kind == "output":
                    scale_spec(obj)
                else:
                    if P(obj, "数据类型") == "滑块":
                        slider_mode(obj)
                        scale_spec(obj)
                    if P(obj, "数据类型") == "单选":
                        radio_shape(obj)
                    button_confirm(obj)
            except ObjError as exc:
                self.error(k, f"「{obj['name']}」{exc}")
                if kind == "input" and P(obj, "数据类型") == "单选":
                    # 分格无效时固定值和列表无法解析，避免重复报告同一个选项错误。
                    return None
        if kind == "output" and P(obj, "形式", "输出框") == "输出框" and P(obj, "数据类型") == "文本":
            from .controls import text_settings
            try:
                text_settings(obj)
            except ObjError as exc:
                self.error(k, f"「{obj['name']}」{exc}")
        if kind in ("input", "output", "command"):
            page = self.ctx.objs.get(P(obj, "所在页面"))
            if not page or page[1] is not inst or page[2] != "page":
                self.error(k, f"「{obj['name']}」没有有效的所属页面")
            elif kind == "command" and not (P(page[0], "特征图") and (P(obj, "点击方式") == "快捷键" or P(obj, "按钮标签图_label"))):
                self.error(k, f"「{obj['name']}」没有页面截图或按钮框选")
            if kind == "command" and self.ctx.is_menu(obj):
                from .menus import validate
                try:
                    validate(obj)
                except ObjError as exc:
                    self.error(k, f"菜单命令「{obj['name']}」{exc}")
            if kind in ("input", "output") and P(obj, "形式") != "页面状态":
                field = "输入框位置_offset" if kind == "input" else "框位置_offset"
                if P(obj, "标签识别方式") == "区域 OCR":
                    from .vision import check_ocr_offset
                    try:
                        check_ocr_offset(P(obj, field), P(obj, "标签文本"))
                    except ValueError as exc:
                        self.error(k, f"「{obj['name']}」{exc}")
                if not P(obj, "标签图") or not P(obj, field):
                    self.error(k, f"「{obj['name']}」尚未框选标签和值框")
        if kind == "page" and not P(obj, "特征图"):
            self.error(k, f"页面「{obj['name']}」没有特征图")
        return obj

    def check_entry_menus(self, k, target):
        """命令和写入也会隐式导航。只检查目标祖先路径中已配置的菜单。"""
        if not target:
            return
        from .objects import ancestry
        inst = self.ctx.objs[target["id"]][1]
        try:
            path = ancestry(target, inst)
        except ObjError as exc:
            self.error(k, str(exc))
            return
        for parent, child in zip(path, path[1:]):
            ref = P(child, "进入命令")
            item = self.ctx.objs.get(ref)
            if item and item[2] == "menu":
                cmd = self.obj(k, ref, "command")
                if cmd and (item[1] is not inst or self.ctx.page_of(cmd) is not parent):
                    self.error(k, f"进入「{child['name']}」的菜单命令未设置在父页面")

    def input_list(self, k, o, paired=False):
        from .controls import kind_of, list_rows, numeric_text, validate_choice_list, table_values
        kind = kind_of(o, True)
        try:
            found = False
            for i, item in list_rows(o, paired):
                found = True
                try:
                    if kind in ("数字", "滑块"):
                        numeric_text(o, item)
                    elif kind == "表格":
                        table_values(o, item)
                except ObjError as exc:
                    label = f"第 {i} 张表" if kind == "表格" else f"值列表第 {i} 行"
                    raise ObjError(f"{label}：{exc}") from exc
            if not found:
                raise ObjError("的值列表为空")
            validate_choice_list(o)
        except ObjError as exc:
            self.error(k, f"「{o['name']}」{exc}")

    def wire_type(self, n, slot=None, *, output=0):
        """按本次工程推导类型，避免对象改型后继续信任旧端口。"""
        t, d = n["name"], n.get("data") or {}
        ref = d.get("ref")
        if t in eng.data_ops.OPS:
            _, result, args = eng.data_ops.spec(t, d)
            return result if slot is None else args[slot][1]
        if t == "loop" and output:
            ref = d["refs"][output - 1]
        elif t == "read_output" and ref in self.ctx.objs and P(self.ctx.objs[ref][0], "形式") in eng.GRAPH_FORMS:
            return eng.graph_samples.RAW_TYPES.get(eng.qtys_of(d)[output], "数值")
        elif t in ("calc", "mail_recv", "loop", "while"):
            return "数值"
        if t == "const":
            if d.get("valueType") in ("数值数组", "数值表格"):
                return d["valueType"]
            try:
                v = eng.constant_value(d)
            except (ValueError, ObjError):
                return None
            return "文本" if isinstance(v, str) else "布尔" if isinstance(v, bool) else "数值"
        if t in ("reg_set", "reg_get") and ref in self.regs:
            if slot is not None and (t == "reg_get" or slot > 0):
                return "数值"
            return registers.value_kind(P(self.regs[ref][0], "数据类型"), d.get("access", "整体"))
        if t not in ("read_output", "set_input", "loop") or ref not in self.ctx.objs:
            return None
        o, _, kind = self.ctx.objs[ref]
        if kind == "output" and P(o, "回读来源") in self.ctx.objs:
            o, _, kind = self.ctx.objs[P(o, "回读来源")]
        from .controls import kind_of
        form = kind_of(o, kind == "input")
        if form == "表格":
            return "数值表格"
        if form in ("下拉", "单选", "文本", "下拉框当前值", "指示灯"):
            return "文本"
        if form in ("开关", "图像特征", "页面状态"):
            return "布尔"
        return "数值"

    def check_wire(self, k, n, src, prev, slot, output):
        """检查一条数据线两端的数据类型能否相接。"""
        t = n["name"]
        a, b = self.wire_type(prev, output=output), self.wire_type(n, slot)
        self.source_types[k, slot].add(a)
        containers = ("数值数组", "数值表格")
        if t == "set_input" and b == "数值" and a == "文本" and prev["name"] == "const":
            if not numeric_input(prev["data"].get("value")):
                self.error(k, f"来源框 #{src} 的文本不是有效数值，请检查常数或使用文本转数值")
        elif t == "reg_set" and b == "布尔" and a in ("数值", "文本"):
            # Keep legacy literal 0/1 and recognized boolean words. A changing numeric
            # source needs an explicit conversion, even if its current value is 0 or 1.
            if prev["name"] == "const":
                try:
                    registers.convert(self.regs[n["data"]["ref"]][0], eng.constant_value(prev["data"]))
                except ValueError:
                    self.error(k, f"来源框 #{src} 的常数不能写入布尔寄存器，请使用布尔值或 0、1")
            else:
                self.error(k, f"来源框 #{src} 为{a}，布尔寄存器需要布尔数据，请先转换")
        elif t in eng.data_ops.OPS and a and a != b:
            self.error(k, f"来源框 #{src} 的{a}不能接入{eng.din_names(n)[slot]}，需要{b}")
        elif t in ("reg_get", "reg_set") and n["data"].get("access", "整体") != "整体" and a and a != b:
            self.error(k, f"来源框 #{src} 的{a}不能接入{eng.din_names(n)[slot]}，需要{b}")
        elif t in ("branch", "wait", "while") and a in containers:
            self.error(k, f"来源框 #{src} 为{a}，条件需要单个值")
        elif a and b and a != b and (a in containers or b in containers or t == "calc" and a == "文本"):
            self.error(k, f"来源框 #{src} 的{a}不能直接接入{b}入口")

    def ports(self, k, n):
        """整理一个框的执行出口、错误出口和数据入口来源，同时检查端口编号和连线是否一致。"""
        typ, d = n["name"], n.get("data") or {}
        configurable = typ in eng.VAR_DIN and (typ != "wait" or d.get("mode") in eng.CONDITION_MODES)
        if configurable and not 0 <= int(d.get("nin", 2)) <= 8:
            raise RuntimeError(f"框 #{k} 数据入口个数应为 0 到 8")
        self.routes[k] = []
        for i in range(1, len(eng.OUTS[typ]) + 1):
            links = (n.get("outputs", {}).get(f"output_{i}") or {}).get("connections") or []
            self.routes[k].append(str(links[0]["node"]) if links else None)
        failure = eng.error_port(n)
        if failure:
            links = n.get("outputs", {}).get(f"output_{failure}", {}).get("connections", [])
            if links:
                self.error_routes[k] = str(links[0]["node"])
        srcs = self.sources[k] = {}
        slots = eng.din_names(n)
        # 当前不显示的可选入口与根本不存在的入口分开处理。
        capacity = max(len(slots), len(eng.DIN.get(typ, ())))
        if typ in eng.VAR_DIN:
            capacity = 8
        elif typ == "calc":
            capacity = 2
        elif typ in eng.data_ops.OPS:
            capacity = len(eng.data_ops.slots(typ, d))
        for port, entry in (n.get("inputs") or {}).items():
            edges = entry.get("connections") or []
            if not edges:
                continue
            idx = int(port.split("_")[1]) - eng.EXEC_IN[typ] - 1
            if port != f"input_{idx+eng.EXEC_IN[typ]+1}" or idx >= capacity:
                self.error(k, f"不存在的输入端口 {port}")
                continue
            if idx < 0:
                if port != "input_1" or not eng.EXEC_IN[typ]:
                    self.error(k, "无效的流程入口")
                    continue
                for edge in edges:
                    src = self.nodes.get(str(edge["node"]))
                    targets = (src or {}).get("outputs", {}).get(edge.get("input"), {}).get("connections", [])
                    valid = {f"output_{j+1}" for j in range(len(eng.OUTS[src["name"]]))} if src else set()
                    if src and eng.error_port(src):
                        valid.add(f"output_{eng.error_port(src)}")
                    if edge.get("input") not in valid or not any(str(c["node"]) == k and c.get("output") == port for c in targets):
                        self.error(k, "执行入口与上游连线不一致")
                continue
            # 只对当前设置下启用的数据入口建立依赖，编号空位不需要取值。
            if idx >= len(slots) or not slots[idx]:
                continue
            for c in edges:
                src = str(c["node"])
                if src not in self.nodes:
                    self.error(k, f"数据来源 #{src} 不存在")
                    continue
                prev = self.nodes[src]
                j = int(c["input"].split("_")[1]) - len(eng.OUTS[prev["name"]]) - 1
                if not 0 <= j < len(eng.dout_names(prev)):
                    self.error(k, f"数据来源 #{src} 的端口无效或属于执行线")
                    continue
                self.check_wire(k, n, src, prev, idx, j)
                srcs.setdefault(idx, []).append(src)

    def check_inputs(self, k, n):
        # 手动检查所有启用的端口，跳过配置为固定值后隐藏的端口和编号空位。
        if eng.EXEC_IN[n["name"]] and not eng.exec_linked(n):
            self.error(k, "执行入口没有连线")
        for slot, label in enumerate(eng.din_names(n)):
            if not label or slot in self.sources[k]:
                continue
            if n["name"] == "calc" and numeric_input(n["data"].get(label.lower())):
                continue  # 填入有效常数后编辑器隐藏该端口
            self.error(k, f"缺少{label}输入连线")

    def fields(self, k, n):
        """按框类型检查各项设置：引用的对象、固定值、循环参数、等待和监控方式、条件等。"""
        t, d = n["name"], n.get("data") or {}
        ref, inputs = d.get("ref"), self.sources[k]
        if not self.mail and t in ("flow_ctl", "mail_reply", "mail_recv"):
            self.error(k, "仅限邮件命令流程")
        if t in ("reg_set", "reg_get") and ref not in self.regs:
            self.error(k, "未选择有效寄存器")
        elif t in ("reg_set", "reg_get"):
            try:
                registers.check_access(*self.regs[ref], d, t == "reg_set")
            except (ValueError, TypeError, OverflowError) as exc:
                self.error(k, str(exc))
            for slot, label in enumerate(eng.din_names(n)):
                if label and label != "值" and slot not in inputs:
                    self.error(k, f"缺少{label}输入连线")
        if (t == "reg_set" and d.get("src") != "固定值" or t == "set_input" and d.get("src") == "数据输入") and 0 not in inputs:
            self.error(k, "缺少值输入连线")
        if t == "set_input":
            o = self.obj(k, ref, "input")
            if o:
                self.check_entry_menus(k, self.ctx.page_of(o))
            src = d.get("src") or "固定值"
            if src == "固定值" and not str(d.get("value") or "").strip() and d.get("value") != 0:
                self.error(k, "未填写固定值")
            if o and P(o, "数据类型", "数字") in ("数字", "滑块"):
                from .controls import numeric_text
                try:
                    # 动态值尚未到达，先检查仪器范围和步进配置。
                    numeric_text(o, d.get("value") if src == "固定值" else 0)
                except ObjError as exc:
                    self.error(k, f"「{o['name']}」{exc}")
            if o and P(o, "数据类型") == "表格" and src == "固定值":
                from .controls import table_values
                try:
                    table_values(o, d.get("value"))
                except ObjError as exc:
                    self.error(k, str(exc))
            if src not in ("固定值", "当前循环的列表值", "列表下一个值", "数据输入"):
                self.error(k, "未知的输入值来源")
            if o and src == "固定值" and P(o, "数据类型") in ("开关", "复选", "下拉", "单选"):
                from .controls import validate_choice_list
                try:
                    validate_choice_list(dict(o, values=[d.get("value", "")]))
                except ObjError as exc:
                    self.error(k, f"「{o['name']}」固定值无效，{exc}")
            if o and P(o, "数据类型") == "下拉" and not P(o, "展开列表范围"):
                self.error(k, f"「{o['name']}」缺少展开列表范围")
            if src == "列表下一个值" and o:
                self.input_list(k, o)
        if t in ("command", "notify", "read_output", "goto_page", "mail_recv"):
            kind = {"goto_page": "page", "read_output": "output", "mail_recv": "notify"}.get(t, t)
            o = self.obj(k, d.get("recv") if t == "mail_recv" else ref, kind)
            if o and kind == "notify" and (t == "mail_recv") != (P(o, "方向") == "接收"):
                self.error(k, "通知方向错误")
            if o and t in ("command", "goto_page"):
                self.check_entry_menus(k, self.ctx.page_of(o) if t == "command" else o)
            if o and t == "goto_page" and P(o, "类型") == "分页面":
                inst = self.ctx.objs[ref][1]
                from .objects import ancestry
                try:
                    parent = ancestry(o, inst)[-2]
                except ObjError as exc:
                    self.error(k, str(exc))
                    return
                for field, page in (("进入命令", parent), ("退出命令", o)):
                    if not P(o, field):
                        continue
                    cmd = self.obj(k, P(o, field), "command")
                    if cmd and self.ctx.page_of(cmd) is not page:
                        self.error(k, f"{field}不在指定页面上")
            if o and t == "read_output" and P(o, "形式") in eng.GRAPH_FORMS:
                if P(o, "采样方式") == "自动":
                    self.error(k, "自动采样的图形不能用来读取数值")
                contour = P(o, "形式") == "康托图"
                qs = eng.qtys_of(d, P(o, "形式"))
                raw = eng.graph_samples
                try:
                    raw.limits(o["props"], contour)
                    if contour:
                        raw.fill_value(o["props"])
                except ValueError as exc:
                    self.error(k, str(exc))
                for q in qs:
                    if q in raw.RAW_TYPES and q not in (raw.MAP if contour else raw.CURVE):
                        self.error(k, f"图形类型不支持{q}")
                    for field in {"指定点的值": ("x", "y"), "指定X处的Y": ("x",), "超过阈值的面积": ("thr",)}.get(q, ()):
                        if not math.isfinite(num(d.get(field), math.nan)):
                            self.error(k, f"{q} 缺少有效的 {field}")
        if t == "error_ack":
            from .error_ack import keywords
            err = self.obj(k, ref, "error")
            if err:
                try:
                    keywords(err)
                except ObjError as exc:
                    self.error(k, f"「{err['name']}」{exc}")
        if t == "go_home":
            insts = self.ctx.cfg.get("instruments") or []
            inst = next((i for i in insts if i["id"] == d.get("inst")), None)
            if not inst and not d.get("inst") and len(insts) == 1:
                inst = insts[0]
            if not inst or not self.ctx.main_page(inst):
                self.error(k, "缺少有效的仪器或主页")
            else:
                self.obj(k, self.ctx.main_page(inst)["id"], "page")
        if t == "flow_ctl" and d.get("missingFlow"):
            self.error(k, "原目标流程已失效，请重新选择")
        elif t == "flow_ctl" and ((d.get("act") or "启动") == "启动" or d.get("flow")):
            if d.get("flow") not in self.mods or d["flow"] == eng.MAIL_FLOW:
                self.error(k, "未选择有效目标流程")
        if t == "loop":
            refs = []
            if d.get("mode") == "固定次数":
                count = num(d.get("n"), math.nan)
                if not count.is_integer() or not 0 < count <= 2**53 - 1:
                    self.error(k, "循环次数须为正整数")
            else:
                refs = d.get("refs") or []
                if not refs or len(set(refs)) != len(refs):
                    self.error(k, "列表参数为空或重复")
                for r in refs:
                    o = self.obj(k, r, "input")
                    if o:
                        self.input_list(k, o, len(refs) > 1 and d.get("combo", "配对") == "配对")
            self.loops[k] = refs
        if t == "const":
            try:
                eng.constant_value(d)
            except (ValueError, ObjError) as exc:
                self.error(k, str(exc))
        if t in eng.data_ops.OPS:
            try:
                eng.data_ops.validate(t, d, inputs)
            except ValueError as exc:
                self.error(k, str(exc))
        if t == "calc":
            if (d.get("op") or "加 A+B") not in eng.CALC:
                self.error(k, "未知计算方式")
            for j, name in enumerate(eng.din_names(n)):
                if not self.manual and j not in inputs and not numeric_input(d.get(name.lower())):
                    self.error(k, f"{name} 缺少有效数字或连线")
        mode = d.get("trig", "页面出现") if t == "monitor" else d.get("mode", "固定时间")
        if t == "monitor":
            try:
                eng.monitor_limit(d.get("max"))
            except ValueError:
                self.error(k, "最大触发次数必须是正整数")
        if t == "monitor" and self.mail and mode != "流程触发":
            self.error(k, "邮件命令只支持流程触发的监控器")
        if t == "while":
            self.loops[k] = []
            limit = num(d.get("max") or 0, math.nan)
            if not math.isfinite(limit) or limit < 0:
                self.error(k, "条件循环最长时间应为非负数")
            if d.get("sense", "成立时继续") not in ("成立时继续", "成立时退出"):
                self.error(k, "条件循环的判断方向无效")
        if t == "wait":
            fixed = mode == "固定时间"
            seconds = num(d.get("sec" if fixed else "max"), math.nan)
            if not math.isfinite(seconds) or seconds < 0 or not fixed and seconds == 0:
                self.error(k, "等待时间无效" if fixed else "最长等待时间必须大于零")
        if t in ("monitor", "wait"):
            if mode == "报错对象":
                self.obj(k, d.get("err"), "error")
            elif mode == "页面出现":
                self.obj(k, d.get("page"), "page")
            elif mode == "图形稳定":
                o = self.obj(k, ref, "output")
                if o and (P(o, "形式") not in eng.GRAPH_FORMS or P(o, "采样方式") == "流程"):
                    self.error(k, "图形稳定需要自动采样的图形")
        if t in ("branch", "while") or t in ("monitor", "wait") and mode in eng.CONDITION_MODES:
            for leaf in eng.leaves(d["cond"]):
                refs = [leaf.get("ref")]
                if leaf.get("rhs") == "输出参数":
                    refs.append(leaf.get("ref2"))
                types = [None, None]
                lamp = False
                for idx, r in enumerate(refs):
                    if str(r).startswith("@"):
                        slot = int(r[1:]) - 1
                        if slot < 0 or slot not in inputs:
                            self.error(k, f"条件使用的 {r} 没有连线")
                        else:
                            kinds = self.source_types[k, slot]
                            if len(kinds) > 1:
                                self.error(k, f"条件入口 {r} 的多个来源类型不一致")
                            types[idx] = next(iter(kinds))
                    elif r in self.regs:
                        reg, initial = self.regs[r]
                        types[idx] = P(reg, "数据类型") or None
                        if r in self.ctx.objs:
                            self.error(k, f"寄存器「{reg['name']}」与仪器对象编号重复")
                        if isinstance(initial, list):
                            self.error(k, f"寄存器「{reg['name']}」为数组或表格，条件需要单个值")
                    else:
                        o = self.obj(k, r, "output")
                        if o and t != "branch":
                            default = "流程" if P(o, "回读来源") else "自动"
                            if P(o, "采样方式", default) != "自动":
                                self.error(k, f"「{o['name']}」不能直接用作条件，请选择寄存器或自动采样的输出参数")
                        types[idx] = self.wire_type({"name": "read_output", "data": {"ref": r}})
                        if idx == 0 and o:
                            lamp = P(o, "形式") == "指示灯"
                        if types[idx] == "数值表格":
                            self.error(k, "表格不能直接作为条件")
                        if o and P(o, "形式") in eng.GRAPH_FORMS:
                            self.error(k, "图形需要先计算数值再参与条件判断")
                try:
                    conditions.check(leaf, *types, lamp=lamp)
                except ValueError as exc:
                    self.error(k, str(exc))

    def handlers(self):
        """为每个监控器展开处理流程，要求各自配对且只配对一个监控结束框。返回 监控器编号 → 路径。"""
        paths, owners = {}, {}
        for mid, n in self.nodes.items():
            if n["name"] != "monitor":
                continue
            if not self.manual and not self.routes[mid][0]:
                self.error(mid, "触发出口没有连接处理步骤")
            targets = [dest for dest in self.routes[mid] if dest]
            graph = paths[mid] = FlowPaths(self, targets, True)
            trigger = n.get("data") or {}
            for k in graph.by_node:
                step = self.nodes[k]
                if (step["name"] == "error_ack" and trigger.get("trig") == "报错对象"
                        and (step.get("data") or {}).get("ref") != trigger.get("err")):
                    self.error(k, f"请选择与监控器 #{mid} 相同的报错对象")
                if step["name"] in eng.FAILABLE and (step.get("data") or {}).get("errmon") not in (None, "", "errorFlow"):
                    self.error(k, f"属于监控器 #{mid} 的处理流程，不能调用出错监控器，请改用本框的错误流程出口")
            ends = [k for k in graph.by_node if self.nodes[k]["name"] == "monitor_end"]
            if self.manual and not ends:
                continue
            if len(ends) != 1:
                self.error(mid, "必须沿流程线配对一个监控结束框，当前可达 " + str(len(ends)) + " 个")
                continue
            end = ends[0]
            if end in owners:
                self.error(mid, f"监控结束框 #{end} 已与监控器 #{owners[end]} 配对，不能共用")
            owners[end] = mid
            self.ctx.monitor_ends[mid] = end
        return paths

    def check_isolation(self, roots, handlers, start_node):
        """检查主流程和各监控处理流程之间没有任何流程线或数据线相连。"""
        # Ownership crosses every physical wire in both directions. This includes
        # fan-out from a shared lazy calculation and control merges, but never
        # monitor boundaries, error references or register IDs.
        links = defaultdict(set)
        def link(a, b):
            if b in self.nodes:
                links[a].add(b)
                links[b].add(a)
        for k, n in self.nodes.items():
            for target in self.routes[k]:
                link(k, target)
            link(k, self.error_routes.get(k))
            for group in self.sources[k].values():
                for source in group:
                    link(k, source)
            # Also check an output saved without its reverse data entry.
            base = len(eng.OUTS[n["name"]])
            for i in range(len(eng.dout_names(n))):
                port = (n.get("outputs") or {}).get(f"output_{base+i+1}", {})
                for edge in port.get("connections", []):
                    dest = str(edge["node"])
                    if dest not in self.nodes:
                        continue
                    dst = self.nodes[dest]
                    slot = int(edge.get("output", "input_0").split("_")[1])-eng.EXEC_IN[dst["name"]]-1
                    labels = eng.din_names(dst)
                    if 0 <= slot < len(labels) and labels[slot]:
                        link(k, dest)
        owners = {k: "主流程" for k in roots}
        owners.update({k: f"监控器 #{k}" for k in handlers})
        todo = deque(owners)
        conflicts = set()
        while todo:
            k = todo.popleft()
            for other in sorted(links[k]):
                if other not in owners:
                    owners[other] = owners[k]
                    todo.append(other)
                elif owners[other] != owners[k]:
                    pair = frozenset((owners[k], owners[other]))
                    if pair not in conflicts:
                        conflicts.add(pair)
                        self.error(k, f"与框 #{other} 的连线跨越{owners[k]}和{owners[other]}，"
                                      "禁止跨流程连接流程线或数据线，请使用独立的读写寄存器框")
        if start_node is not None and owners.get(str(start_node), "主流程") != "主流程":
            self.error(str(start_node), "监控处理流程内的框不能作为主流程起点")

    def run(self, start_node):
        """执行整套预检。有问题时抛出列出全部问题的 RuntimeError，通过则返回起始框号。"""
        eng.Engine._validate_routes(self.nodes, not self.mail and start_node is None)
        self.issues.extend(eng.Engine.errmon_problems(self.nodes))
        for k, n in self.nodes.items():
            self.ports(k, n)
            if self.manual:
                self.check_inputs(k, n)
            self.fields(k, n)
        try:
            self.plan = InputPlan(self.nodes, self.sources)
        except CycleError as exc:
            raise RuntimeError(f"数据连线成环：{exc.args[1]}") from exc
        roots = [k for k, n in self.nodes.items() if n["name"] == ("mail_recv" if self.mail else "start")]
        full_roots = roots
        if start_node is not None:
            if len(roots) > 1:
                raise RuntimeError("流程内不能有多个开始框")
            roots = [str(start_node)]
        if not roots or any(k not in self.nodes for k in roots):
            raise RuntimeError("起始框不存在")
        handlers = self.handlers()
        self.check_isolation(full_roots, handlers, start_node)
        main = FlowPaths(self, roots)
        boundaries = main if roots == full_roots or not full_roots else FlowPaths(self, full_roots)
        self.walk(main)
        for k, graph in handlers.items():
            d = self.nodes[k].get("data") or {}
            if d.get("trig") != "流程触发" and d.get("mtype") != "报错":
                first, last = str(d.get("from")), str(d.get("to"))
                if any(x not in boundaries.by_node or self.nodes[x]["name"] in ("const","monitor","monitor_end","stop")
                       or self.nodes[x]["name"] in eng.EXEC_OPT and not eng.exec_linked(self.nodes[x])
                       for x in (first, last)):
                    self.error(k, "缺少有效的开始或结束监控框，请选择主流程可达的执行框")
                elif not boundaries.postdominates(last, first):
                    self.error(k, f"从 #{first} 出发存在绕过结束监控框 #{last} 的路径，请选择各路径必经的框")
            self.walk(graph)
        if start_node is None:
            for k, n in self.nodes.items():
                if k not in self.reached and n["name"] not in ("monitor","const") and not (
                        n["name"] in eng.EXEC_OPT and not eng.exec_linked(n)):
                    self.error(k, "无法从流程或监控器入口到达")
        if self.issues:
            raise RuntimeError("流程检查未通过：\n" + "\n".join(dict.fromkeys(self.issues)))
        self.ctx.input_plan = self.plan
        self.ctx.flow_warnings = self.sampling_warnings()
        return roots[0]

    def sampling_warnings(self):
        """追溯条件中实际使用的所有候选数据来源。只提示，不改变读取或执行规则。"""
        warnings = []
        for k, n in self.nodes.items():
            if n["name"] not in eng.COND_DIN or not self.sources[k]:
                continue
            direct = {r for leaf in eng.leaves(n["data"].get("cond"))
                      for r in (leaf.get("ref"), leaf.get("ref2") if leaf.get("rhs") == "输出参数" else None)
                      if r in self.ctx.objs}
            if not direct:
                continue
            seen, todo = set(), [k]
            while todo:
                src = todo.pop()
                if src in seen:
                    continue
                seen.add(src)
                step = self.nodes[src]
                if step["name"] == "read_output":
                    ref = step["data"]["ref"]
                    if ref in direct:
                        direct.remove(ref)
                        name = self.ctx.objs[ref][0]["name"]
                        warnings.append(f"警告：框 #{k} 的条件同时直接读取和通过数据线使用「{name}」，两次采样的时刻可能不同。")
                for group in self.sources[src].values():
                    todo.extend(group)
        return warnings

    def live_inputs(self, graph):
        """反向计算每个执行位置后续仍可能读取的快照，保留所有 OR 候选。"""
        live = {}
        for state in graph.edges:
            required = live[state] = set()
            pending, visited = [state[0]], set()
            while pending:
                k = pending.pop()
                if k in visited:
                    continue
                visited.add(k)
                for group in self.sources[k].values():
                    for src in group:
                        if src in self.plan.latched:
                            required.add(src)
                        else:
                            pending.append(src)  # 按需框会间接读取上游快照
        # 沿所有路径反向传播到不再变化，包括循环回边和错误出口。
        todo = deque(state for state in live if live[state])
        while todo:
            state = todo.popleft()
            for prev in graph.reverse.get(state, ()):
                # 执行本框会覆盖或清空自己的快照，后继不再读取它的旧值。
                extra = live[state] - live[prev] - {prev[0]}
                if extra:
                    live[prev].update(extra)
                    todo.append(prev)
        return live

    def walk(self, graph):
        """沿执行路径推演每个框执行时哪些数据已经产生、哪些计时器已经启动，报告取不到值的输入。"""
        # All execution roots start with empty snapshots and local timers.
        todo = deque((root, frozenset(), frozenset()) for root in graph.roots)
        seen = defaultdict(list)
        live = self.live_inputs(graph) if self.plan.multiple else None
        while todo:
            state, ready, running = todo.popleft()
            k, stack = state
            if live is not None:
                ready = ready & live[state]
            paths = seen[state]
            if any(vals <= ready and names <= running for vals, names in paths):
                continue
            if not self.plan.multiple and paths:
                ready, running = paths[0][0] & ready, paths[0][1] & running
            paths[:] = [(v, names) for v, names in paths if not (ready <= v and running <= names)]
            paths.append((ready, running))
            self.reached.add(k)
            n = self.nodes[k]
            t, d = n["name"], n.get("data") or {}
            missing = self.plan.missing(k, ready)
            if missing:
                self.error(k, "数据来源尚未执行，当前路径无法满足输入：" + ", ".join(sorted(missing)))
            if t == "set_input" and d.get("src") == "当前循环的列表值":
                if not any(d.get("ref") in self.loops[x] for x in stack):
                    self.error(k, "不在对应的列表循环内")
            after, absent = self.timer_effect(k, ready, running, {}, {}) if self.has_timers else (running, ())
            for src, name in sorted(absent):
                via = f"（供框 #{k} 取值）" if src != k else ""
                self.error(src, f"计时器「{name}」在此路径上尚未启动{via}，请先启动同名计时器")
            success = ready | {k} if k in self.plan.latched else ready
            for target, failed in graph.edges[state]:
                # 出错时不采用本框的结果，也不能假设计时器已启动。
                published = ready - {k} if failed else success
                # 序号、列表值仅在本层循环体内有值，跳出、零轮完成和错误分支均不可沿用。
                if t in ("loop", "while") and k not in target[1]:
                    published = published - {k}
                elif t == "break" and stack:
                    published = published - {stack[-1]}
                todo.append((target, published, running if failed else after))

    def timer_effect(self, k, ready, running, memo, availability):
        """按实际端口顺序检查按需计算。已连入流程的来源只读快照，不重复执行。"""
        key = k, running
        if key in memo:
            return memo[key]
        absent = set()
        for _, sources in sorted(self.sources[k].items()):
            valid, errors = [], set()
            for src in sources:
                if self.plan.unavailable(src, ready, availability):
                    continue
                if src in self.plan.latched:
                    valid.append(running)
                else:
                    names, missing = self.timer_effect(src, ready, running, memo, availability)
                    if missing:
                        errors.update(missing)
                    else:
                        valid.append(names)
            if valid:
                running = frozenset.intersection(*valid)
            else:
                absent.update(errors)
        n = self.nodes[k]
        if n["name"] == "time_op":
            d = n.get("data") or {}
            name = str(d.get("timer", "计时器1")).strip()
            if d.get("op") == "启动计时器":
                running = running | {name}
            elif d.get("op") == "读取计时器" and name not in running:
                absent.add((k, name))
        memo[key] = running, absent
        return running, absent
