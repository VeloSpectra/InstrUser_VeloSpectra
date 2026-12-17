# SPDX-License-Identifier: GPL-3.0-only
"""只读对象诊断与一次性操作。诊断页使用和流程相同的窗口、控件及读数代码。"""
from __future__ import annotations

import math
import secrets
import threading
import time

import cv2
import numpy as np

from . import controls, inputq, mailer, objects, registers, vision, window
from .engine import Engine, fmt
from .errwatch import ErrWatch
from .objects import Ctx, ObjError, P, num


def rect(r):
    return [r[k] for k in ("x","y","w","h")] if isinstance(r, dict) else list(r)


def thumbnail(image):
    h, w = image.shape[:2]
    factor = min(1, 1700/w, 1100/h)
    if factor < 1:
        image = cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    return vision.encode_image(image, ".png")


class Report:
    def __init__(self, stop):
        self.stop = stop
        self.started = time.monotonic()
        self.data = dict(ok=False, rows=[], samples=[], marks=[])
        self.frame = self.crop = None
        self.hwnd = self.expected = None

    def check(self):
        if self.stop.is_set():
            raise ObjError("已取消测试")
        inputq.check()

    def wait(self, seconds):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            self.check()
            self.stop.wait(max(0,min(.1,deadline-time.monotonic())))
        self.check()

    def row(self, key, value, ok=None):
        self.data["rows"].append(dict(key=key, value=str(value), ok=ok))

    def note(self, msg):
        self.row("说明", msg)

    def window(self, w):
        self.row("窗口标题", w.title, True)
        self.row("进程", w.process, True)
        self.row("窗口类名", w.cls, True)
        self.data["matchedWindow"] = True

    def labels(self, prefix, details):
        return [dict(rect=d["rect"], kind="label" if d["ok"] else "fail", name=prefix+str(i+1))
                for i,d in enumerate(details) if d["rect"]]

    def page(self, page, img, whole, details):
        self.check()
        self.frame = img
        self.data.update(page=page["name"], whole=whole, labels=details, marks=self.labels("标签", details))

    def target(self, o, img, result, hwnd):
        """记录一次定位结果，并在诊断截图上标出标签、值框和排除区域。"""
        self.check()
        self.hwnd = hwnd
        self.frame = img
        self.crop = None
        self.data.update(marks=[], match=result)
        p = o["props"]
        off = p.get("输入框位置_offset") or p.get("框位置_offset") or {}
        if "ocr" in off:
            area, ref = off["ocr"]["area"], off["ref"]
            h,w = img.shape[:2]
            bounds = [round(x*s) for x,s in zip(rect(area), (w/ref["W"], h/ref["H"])*2)]
            self.mark(bounds, "area", "OCR 范围")
            self.data["text"] = off["ocr"]["text"]
        anchor, box = result.get("label_rect"), result.get("box_rect")
        if anchor and result["found"]:
            self.mark(anchor, "label", "文字" if "ocr" in off else "匹配")
        if box:
            self.mark(box, "box", "值框")
            x,y,w,h = box
            self.crop = img[y:y+h,x:x+w]
            for exclusion in P(o,"排除区域",[]):
                ex,ey,ew,eh=rect(exclusion)
                self.mark([x+ex*w,y+ey*h,ew*w,eh*h],"fail","排除")
        elif anchor and result["found"]:
            x,y,w,h = anchor
            self.crop = img[y:y+h,x:x+w]
        if self.expected is not None and not self.data.get("sent"):
            if not result["found"] or self.position() != self.expected:
                raise ObjError("目标位置或窗口与预览不一致，请重新测试")

    def position(self):
        m = self.data.get("match", {})
        return self.hwnd, tuple(m.get("box_rect") or m.get("label_rect") or ())

    def before_send(self, hwnd):
        self.check()
        if self.expected is None or hwnd != self.expected[0] or self.data.get("match",{}).get("warning"):
            raise ObjError("目标不唯一或已变化，请重新预览")
        self.data["sent"] = True

    def mark(self, box, kind, name):
        self.data["marks"].append(dict(rect=[round(float(v)) for v in box],kind=kind,name=name))

    def raw(self, result):
        self.data["raw"] = result

    def sample(self, value):
        self.check()
        raw = self.data.get("raw", {})
        self.data["samples"].append(dict(value=fmt(value), text=raw.get("text"), score=raw.get("ocr_score")))

    def batch(self, result):
        if self.data["samples"]:
            self.data["samples"][-1]["result"] = fmt(result)

    def readback(self, value):
        self.row("实际回读", fmt(value))

    def finish(self):
        if self.frame is not None:
            self.data.update(image=thumbnail(self.frame),size=list(self.frame.shape[:2][::-1]))
        if self.crop is not None and self.crop.size:
            self.data["crop"] = thumbnail(self.crop)
        self.data["ms"] = round((time.monotonic()-self.started)*1000)
        return self.data


def stability(ctx, o, inst, t, timeout):
    """对象测试用：连续采样图形，直到满足稳定时间或测试超时，把每帧的变化比例写入报告。"""
    stable = num(P(o, "稳定时间(秒)"), 5)
    interval = max(.1, num(P(o, "采样间隔(ms)"), 500)/1000)
    if not 0 <= stable < math.inf or not math.isfinite(interval):
        raise ObjError("请检查稳定时间和采样间隔")
    start = since = time.monotonic()
    previous, cache = None, {}
    while True:
        t.check()
        frame = ctx.graph_frame(o, inst, cache)
        now = time.monotonic()
        changed = objects.frames_differ(previous, frame)
        ratio = None
        if previous is not None and previous.pixels.shape == frame.pixels.shape:
            ratio = float((np.any(previous.pixels != frame.pixels, axis=2) & frame.mask).sum()/frame.mask.sum())
        if changed:
            since = now
        t.data.update(stability=dict(valid=int(frame.mask.sum()), tolerance=frame.ratio,
                                    changed=cache[o["id"]].get("changed",False), must=frame.must_change,
                                    duration=round(now-since,3), goal=stable))
        t.data["samples"].append(dict(value="首帧" if ratio is None else f"{ratio:.4%}",
                                      result=f"{now-since:.2f} 秒", text=f"{now-start:.2f} 秒"))
        if now-since >= stable and (not frame.must_change or t.data["stability"]["changed"]):
            t.row("稳定判断", "已稳定", True)
            return
        if now-start >= timeout:
            raise ObjError("测试时间内未观察到首次变化" if frame.must_change and not t.data["stability"]["changed"]
                           else "测试时间内未达到稳定条件")
        previous = frame
        t.wait(min(interval, timeout-(now-start)))


def page_test(ctx, o, inst, t):
    hit = ctx.find_page(o,inst)
    t.row("目标页面", o["name"], bool(hit))
    if hit:
        t.note("当前已在目标页面，无需导航。")
        return
    failed = (t.frame, t.data.copy())
    try:
        pages = [p for p in inst["page"] if p is not o and P(p,"特征图")]
        pop = [p for p in pages if any(P(a,"类型")=="弹窗" for a in objects.ancestry(p,inst))]
        hits = [p for p in pop if ctx.find_page(p,inst)]
        if not hits:
            hits = [p for p in pages if p not in pop and ctx.find_page(p,inst)]
        if len(hits)!=1:
            raise ObjError("目标页面未匹配，无法唯一识别当前页面以预览路径")
        t.row("当前页面",hits[0]["name"])
        plan = ctx.navigation_plan(hits[0],o,inst)
        for idx,(cmd,dest) in enumerate(plan,1):
            t.row(f"路径 {idx}", f"{ctx.page_of(cmd)['name']} → {dest['name']} · {cmd['name']}")
        raise ObjError("目标页面未匹配，以上为导航预览，未执行命令")
    finally:
        t.frame, t.data = failed


def error_test(ctx,o,inst,t):
    watch = ErrWatch(ctx)
    typ = P(o,"触发类型","弹窗关键字")
    t.row("触发类型", typ)
    if typ == "无响应":
        main = watch._main(inst)
        hit = "当前未响应" if main and main.hung else None
        t.note("检查当前状态，不等待超时。")
    else:
        hit = watch.check(o,inst)
    t.row("检测结果",hit or "未触发",not bool(hit))
    t.data["detected"] = bool(hit)


def preview_mail(config, o, inst, ctx, t):
    if P(o,"方向")=="接收":
        t.row("命令标题",P(o,"命令","未填"))
        t.row("正文模式",P(o,"邮件正文","忽略"))
        t.note("接收对象不会发送邮件。连接测试请使用全局设置的收件箱测试。")
        return
    engine = Engine()
    engine.ctx = ctx
    for key,(reg,value) in registers.definitions(config).items():
        engine.reg_names[key], engine.regs[key] = reg["name"], value
    to = mailer.recipients(P(o,"收件人"))
    subject, body, attachments, _ = engine.notification_content(o,inst,"对象测试")
    t.data["mail"] = dict(to=to, subject="【测试】"+subject, body=body,
                          files=[dict(name=n, image=thumbnail(vision.decode_image(raw))) for n,raw in attachments])
    t.note("寄存器使用初始值。预览时没有循环、连线数据或运行记录。")
    if to and ctx.settings.get("smtp_host"):
        return to, "【测试】"+subject, body, attachments
    t.note("发送测试需要收件人和 SMTP 设置。")


def graph_data(c, ms=0, *, props=None):
    """诊断图独立缩略。可复制的采样结果与流程使用相同的点和缺失值规则。"""
    result = _graph_preview(c, ms)
    if props is not None:
        from . import graph_samples
        data = graph_samples.samples(c, props)
        raw = result["sampled"] = {"x": data["x"], "y": data["y"]}
        if "z" in data:
            ok = np.isfinite(data["z"])
            raw["missing"] = int((~ok).sum())
            if raw["missing"] and graph_samples.fill_value(props) is None:
                raw["blocked"] = True
                raw["z"] = np.where(ok, data["z"], None).tolist()
            else:
                raw["z"] = graph_samples.output(data, "强度值表格", props)
            if raw["missing"]:
                raw["mask"] = graph_samples.output(data, "有效性表格", props)
    return result


def _graph_preview(c, ms):
    """把谱图或康托图的读取结果压缩成界面预览用的数据（抽样点、统计量、缩小的网格）。"""
    if "z" not in c:
        xs, ys = c["x"], c["y"]
        step = max(1, len(xs) // 300)
        st = {}
        for q in ("峰值", "峰位", "最小值", "半高宽"):
            try:
                st[q] = vision.curve_stats(xs, ys, q)
            except ValueError as e:
                st[q] = str(e)
        return {"ok": True, "how": c["how"], "n": len(xs), "x": list(map(float,xs[::step])),
                "y": list(map(float,ys[::step])), "stats": st, "ms": ms}

    Z = c["z"]
    st = {}
    for q in ("最大值", "最大值处X", "最大值处Y", "最小值", "平均值"):
        try:
            st[q] = vision.contour_stats(c["x"], c["y"], Z, q)
        except ValueError as e:
            st[q] = str(e)
    sx, sy = max(1, -(-Z.shape[1] // 160)), max(1, -(-Z.shape[0] // 120))
    small = Z[::sy, ::sx]
    grid = [[None if v != v else round(float(v), 6) for v in row] for row in small]
    return {"ok": True, "valid": float(c["valid"]), "how": c["how"], "w": Z.shape[1], "h": Z.shape[0],
            "x": [float(c["x"][0]), float(c["x"][-1])],
            "y": [float(c["y"][0]), float(c["y"][-1])], "zmin": float(np.nanmin(Z)), "zmax": float(np.nanmax(Z)),
            "grid": grid, "stats": st, "ms": ms}

class Tester:
    """发放一次性预览凭证。凭证绑定本次配置、窗口身份及位置，重测或超时即失效。"""
    def __init__(self):
        self.stop = threading.Event()
        self.pending = None
        self.lock = threading.Lock()

    def preview(self, req):
        """对象测试第一步：只定位和读取，不操作仪器。可以继续执行操作的对象会得到一张一次性票据。"""
        self.pending = None
        self.stop.clear()
        t = Report(self.stop)
        try:
            config = req["config"]
            ctx = Ctx(config)
            ctx.trace, ctx.inspect_only, ctx.retries = t, True, 0
            kind = req["type"]
            if kind == "instrument":
                inst = o = config["instruments"][0]
            else:
                o, inst = ctx.get(req["id"], kind)
            t.data["title"] = o["name"]
            t.row("图形匹配阈值",f"{ctx.threshold:g}")
            mail = None
            action = False
            if kind == "notify":
                mail = preview_mail(config,o,inst,ctx,t)
                action = bool(mail)
            else:
                if kind != "error" or P(o,"触发类型") != "崩溃":
                    pid, _ = ctx.bound_process(inst)
                    t.row("进程 ID", pid)
                if kind == "instrument":
                    candidates = window.process_windows(pid)
                    t.row("进程窗口数", len(candidates))
                    for w in candidates:
                        t.row(w.process, w.title or "（无标题）")
                    t.note("这里只检查配置进程。请在主页测试截图和标签。")
                elif kind == "page":
                    page_test(ctx,o,inst,t)
                elif kind == "error":
                    error_test(ctx,o,inst,t)
                elif kind in ("command", "menu"):
                    if ctx.is_menu(o):
                        if kind != "menu":
                            raise ObjError("请使用菜单命令测试")
                        from .menus import validate
                        mode = req.get("menuMode", "entry")
                        index = req.get("index")
                        if mode not in ("entry", "preview", "capture", "manual", "run"):
                            raise ObjError("未知菜单操作")
                        delay = req.get("delay", 5)
                        if mode == "manual":
                            if type(index) is not int or not 0 <= index < len(o.get("steps") or []):
                                raise ObjError("待标定层级无效")
                            if type(delay) is not int or not 1 <= delay <= 60:
                                raise ObjError("手动标定延时应为 1 至 60 秒的整数")
                        elif mode != "entry":
                            if (mode == "capture") != (index is not None):
                                raise ObjError("标定层级无效")
                            validate(o, index)
                        ctx.menu_test = mode, index, delay
                    if kind == "menu" and mode == "manual":
                        page = ctx.page_of(o)
                        hit = ctx.find_page(page, inst) if page and page in inst.get("page", []) else None
                        if not hit:
                            raise ObjError("请先返回菜单入口所在页面")
                        t.hwnd = hit[0]
                        t.row("手动标定", f"第 {index+1} 级，延时 {delay} 秒")
                    else:
                        target, op = ctx.command_target(o,inst,False)
                        t.hwnd = target
                        t.row("操作", P(o,"点击方式","单击"))
                        t.row("快捷键" if isinstance(op,str) else "屏幕坐标",op if isinstance(op,str) else str(op[:2]))
                        if P(o,"点击方式")=="长按":
                            t.row("长按", f"{op[-1]:g} ms")
                    action = kind != "menu" or mode != "entry"
                elif kind == "input":
                    loc = controls.locate(ctx,o,inst,True)
                    slider = controls.slider_mode(o) if controls.kind_of(o,True) == "滑块" else None
                    if slider:
                        t.row("输入方式", slider)
                    action = True
                    try:
                        if P(o,"允许读取当前值")=="是":
                            val = ctx.read_input(o, inst)
                        else:
                            val = controls.read_once(ctx,o,inst,True,loc)
                        t.row("当前值",fmt(val),True)
                    except ObjError as exc:
                        t.row("当前值",str(exc),False)
                        t.data["partial"] = True
                        t.note("值框已定位，未能读取当前值。")
                        if slider == "拖动" or controls.kind_of(o,True) in ("开关","单选"):
                            raise
                    if controls.button_confirm(o):
                        t.row("确认方式", "按钮命令 · 写入完成后单击一次")
                        rect = controls.confirmation_rect(ctx, o, loc[1], loc[3])
                        t.mark(rect, "label", "确认按钮")
                    t.row("回读校验",P(o,"回读校验","是"))
                elif kind == "output":
                    form = P(o,"形式")
                    if form in ("谱图","康托图"):
                        if P(o,"采样方式","自动")=="自动":
                            stability(ctx,o,inst,t,min(600,max(1,float(req.get("timeout",15)))))
                        else:
                            c = ctx.read_curve(o,inst) if form=="谱图" else ctx.read_contour(o,inst)
                            t.data["graph"] = graph_data(c, props=o["props"])
                    else:
                        src = ctx.get(P(o,"回读来源"),"input")[0] if P(o,"回读来源") else None
                        _,method,rule = controls.output_settings(o,src)
                        t.row("读取方式",method)
                        if not src and controls.kind_of(o,False) == "文本":
                            mode, tail = controls.text_settings(o)
                            t.row("文本模式",f"最后 {tail} 行" if mode == "最后 N 行" else mode)
                        if P(o,"采样方式","流程" if src else "自动")=="自动":
                            t.row("稳定判据",rule)
                        value = ctx.read_output(o,inst)
                        if "line_count" in t.data.get("raw",{}):
                            t.row("输出行数",len(value.splitlines()))
                        t.row("最终读数",fmt(value),True)
                else:
                    raise ObjError("未知测试类型")
            t.check()
            if action and kind!="notify":
                if t.data.get("match",{}).get("warning"):
                    raise ObjError("存在多个候选标签，请消除歧义后再执行操作")
                ctx.check_target(inst, t.hwnd)
            if action:
                key = secrets.token_urlsafe(20)
                self.pending = (key,time.monotonic(),ctx,o,inst,kind,t.position(),mail)
                t.data["ticket"] = key
            t.data["ok"] = True
        except Exception as exc:
            t.data.update(error=str(exc) or type(exc).__name__)
        return t.finish()

    def once(self, req, ensure_hotkey):
        """对象测试第二步：凭预览票据真正执行一次命令、菜单、写入或发信。失败后不自动重试。"""
        old, self.pending = self.pending, None
        ctx = None
        t = Report(self.stop)
        try:
            if not old or old[0]!=req.get("ticket") or time.monotonic()-old[1]>180:
                raise ObjError("预览已失效，请重新测试")
            _,_,ctx,o,inst,kind,t.expected,mail = old
            ctx.trace = t
            t.check()
            if kind=="notify":
                mailer.send(ctx.settings,*mail)
                t.row("发送结果","已发送本次预览的测试邮件",True)
            else:
                ensure_hotkey(ctx.settings.get("hotkey") or inputq.DEFAULT_HOTKEY)
                ctx.start_english(lambda level, msg: t.note(msg), (t.expected[0], inst))
                if kind=="command":
                    ctx.click_command(o, inst, navigate=False)
                    t.row("命令","已执行一次",True)
                elif kind=="menu":
                    from .menus import manual_capture, run
                    mode, index, delay = ctx.menu_test
                    if mode == "manual":
                        result = manual_capture(ctx, o, inst, delay)
                    else:
                        result = run(ctx, o, inst, navigate=False, mode=mode, capture_index=index)
                    if mode in ("capture", "manual"):
                        t.data["capture"] = result
                    t.row("菜单", {"manual":"已手动截取", "capture":"已截取", "preview":"已定位，未点击末级", "run":"已发送末级点击"}[mode], True)
                elif kind=="input":
                    value = req.get("value")
                    if not isinstance(value,str):
                        raise ObjError("请指定测试值")
                    t.row("指定值",value)
                    if controls.kind_of(o,True) == "滑块":
                        t.row("输入方式",controls.slider_mode(o))
                    ctx.write_input(o,inst,value)
                    t.row("结果","已完成并校验" if P(o,"回读校验","是")=="是" else "已完成，回读校验关闭",True)
                else:
                    raise ObjError("此对象不支持操作")
            t.data["ok"] = True
        except Exception as exc:
            t.data["error"] = str(getattr(exc,"detail",None) or exc) or type(exc).__name__
            t.note("未自动重试，请核实实际状态。")
        finally:
            if ctx is not None:
                ctx.stop_english()
        return t.finish()
