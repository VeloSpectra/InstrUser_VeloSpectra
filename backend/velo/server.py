# SPDX-License-Identifier: GPL-3.0-only
"""本机服务：只监听 127.0.0.1；所有 /api 请求必须带启动时生成的令牌。

令牌可放在请求头 X-Token，或查询参数 token。
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Literal
from . import i18n

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import capture, inputq, mailer, vision, window
from .engine import Engine
from .product import APP_NAME, LICENSE_ID, VERSION
from .diagnostics import Tester
from functools import wraps

log = logging.getLogger("velo")


class LanguageRequest(BaseModel):
    choice: Literal["auto", "zh-CN", "en-US"]


class Target(BaseModel):
    pid: int | None = Field(None, gt=0)
    created: float | None = Field(None, gt=0)
    labels: list[str] | None = None
    threshold: float = Field(vision.DEFAULT_THRESHOLD, ge=0, le=1)
    """要操作的窗口：hwnd（本次运行有效）或保存的识别信息。"""
    hwnd: int | None = None
    title: str | None = None
    process: str | None = None
    cls: str | None = None


class SnapshotReq(BaseModel):
    window: Target
    popup_hwnd: int | None = Field(None, description="截这个弹窗（必须属于同一进程），不截主窗口")
    activate: bool = True
    return_focus: bool = True


class LabelRegionReq(BaseModel):
    image: str
    text: str


class MenuSnapshotReq(BaseModel):
    window: Target
    label: str
    offset: dict
    popup_hwnd: int | None = None
    delay: int = Field(5, ge=1, le=15)


class RemoteReq(BaseModel):
    config: dict


class RunReq(BaseModel):
    config: dict = Field(description="前端的整份配置（与保存的 JSON 相同）")
    flow: str = Field(description="流程名")
    start_node: str | None = Field(None, description="从这个框开始；不给则从“开始”框")
    step: bool = Field(False, description="单步：每执行完一个框自动暂停")


class CheckReq(RunReq):
    manual: bool = Field(False, description="编辑器手动检查允许悬空出口，启动预检仍校验可执行路径")


class PassReq(BaseModel):
    password: str = ""
    which: str = "smtp"   # smtp：发送邮箱；imap：单独设置的接收邮箱


class ImapTestReq(BaseModel):
    settings: dict


class MailTestReq(BaseModel):
    settings: dict
    to: str


def create_app(token: str, static_dir: str | None, log_dir: str | None = None) -> FastAPI:
    app = FastAPI(title=f"{APP_NAME} 后台", version=VERSION, docs_url=None, redoc_url=None)
    app.state.token = token
    # 前端可能从磁盘直接打开（file://，Origin 为 null）；安全靠令牌，不靠来源
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def check_token(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.method != "OPTIONS":
            t = request.headers.get("x-token") or request.query_params.get("token")
            if t != app.state.token:
                return JSONResponse({"detail": "令牌错误"}, status_code=401)
        return await call_next(request)

    def _target(t: Target) -> window.WinInfo:
        try:
            if t.pid is not None or t.created is not None:
                if not t.pid or not t.created:
                    raise LookupError("进程绑定信息不完整，请重新选择")
                return window.process_target(t.pid, t.created, t.hwnd)
            return window.resolve(t.model_dump(exclude_none=True))
        except LookupError as e:
            raise HTTPException(404, str(e))

    @app.get("/api/language")
    def language():
        return i18n.status()

    @app.post("/api/language")
    def change_language(req: LanguageRequest):
        try:
            result = i18n.save(req.choice)
        except OSError:
            raise HTTPException(500, i18n.select("无法保存本机语言设置", "Could not save the local language preference."))
        callback = getattr(app.state, "language_changed", None)
        if callback:
            try:
                callback()
            except Exception:
                log.exception("Could not refresh window title")
        return result

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "pid": os.getpid(), "monitors": window.monitors(),
                "app": APP_NAME, "version": VERSION, "license": LICENSE_ID}

    @app.get("/api/selfcheck")
    def selfcheck() -> dict:
        """自检：用一张合成图片跑一次 OCR，确认模型能离线加载（实验室电脑上排查用）。"""
        import cv2
        import numpy as np
        img = np.full((60, 260, 3), 255, np.uint8)
        cv2.putText(img, "-12.345", (8, 44), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 0), 2)
        t0 = time.perf_counter()
        text, score = vision.ocr(vision.prepare(img, 1.0))
        return {"ok": vision.parse_number(text) == -12.345, "text": text, "score": score,
                "ms": round((time.perf_counter() - t0) * 1000), "monitors": window.monitors()}

    @app.get("/api/windows")
    def windows(thumbs: bool = True) -> list[dict[str, Any]]:
        """任务栏窗口列表。缩略图用 PrintWindow 截取，不会把窗口切到前台。"""
        me = os.getpid()
        out = []
        for w in window.list_windows():
            if w.pid == me:
                continue
            d = w.to_dict()
            try:
                d["created"] = window.process_stamp(w.pid)
            except LookupError:
                continue
            d["match"] = window.match_rule(w)
            if thumbs:
                try:
                    img = capture.print_window(w.hwnd)
                    d["thumb"] = vision.thumbnail(img) if img is not None and img.size else None
                except Exception:
                    d["thumb"] = None
            out.append(d)
        return out

    @app.post("/api/windows/process")
    def process_choices(req: SnapshotReq):
        pid, created = req.window.pid, req.window.created
        if not pid or not created:
            raise HTTPException(400, "请先选择仪器进程")
        try:
            window.verify_process(pid, created)
            candidates = window.process_windows(pid)
            result = []
            for w in candidates:
                item = w.to_dict()
                if len(candidates) > 1 and not w.hung and not w.minimized:
                    try:
                        window.verify_owner(w.hwnd, pid, created)
                        img = capture.print_window(w.hwnd)
                        if img is not None:
                            item["thumb"] = vision.thumbnail(img)
                    except Exception:
                        pass
                result.append(item)
            window.verify_process(pid, created)
            return result
        except LookupError as exc:
            raise HTTPException(409, str(exc)) from exc

    def _give_back_focus(prev: int, target: int) -> None:
        """测试完把焦点还给原来的窗口（通常是浏览器），免得用户每次都要切回来。"""
        if prev and prev != target and window.win32gui.IsWindow(prev):
            try:
                window.activate(prev, timeout=1.0)
            except Exception:
                pass

    @app.post("/api/snapshot")
    def snapshot(req: SnapshotReq) -> dict:
        """截取仪器窗口（先置前），返回整张 PNG，供前端框选标签、值框、按钮。"""
        w = _target(req.window)
        hwnd = w.hwnd
        if req.popup_hwnd:
            if not any(p["hwnd"] == req.popup_hwnd for p in window.popups(w)):
                raise HTTPException(404, "这个弹窗已经关闭")
            hwnd = req.popup_hwnd
        prev = window.win32gui.GetForegroundWindow()
        try:
            img, rect, fg = capture.grab_window(hwnd, req.activate)
            if req.window.pid:
                window.verify_owner(hwnd, req.window.pid, req.window.created)
                if req.activate and not fg:
                    raise LookupError("所选窗口无法置前，请检查遮挡或弹窗")
        except (RuntimeError, LookupError, window.win32gui.error) as exc:
            raise HTTPException(409, str(exc)) from exc
        finally:
            if req.return_focus:
                _give_back_focus(prev, hwnd)
        return {"image": vision.encode_image(img), "rect": rect, "foreground": fg,
                "window": w.to_dict() | {"match": window.match_rule(w)},
                "popup": window.info(hwnd).to_dict() if hwnd != w.hwnd else None}

    @app.post("/api/label/ocr")
    def label_ocr(req: LabelRegionReq) -> dict:
        """在编辑器框选的静态截图上校准，不连接窗口或发送操作。"""
        try:
            import cv2
            region = vision.decode_image(req.image)
            (x, y, w, h), score = vision.unique_label(region, req.text)
            return {"rect": dict(x=x, y=y, w=w, h=h), "score": score}
        except (ValueError, cv2.error) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post("/api/snapshot/menu")
    def menu_snapshot(req: MenuSnapshotReq) -> dict:
        def busy():
            return engine.running or engine.remote
        if busy():
            raise HTTPException(409, "请先停止运行并关闭远程控制")
        prev = window.win32gui.GetForegroundWindow()
        main = _target(req.window)
        hwnd = main.hwnd
        if req.popup_hwnd:
            if not any(p["hwnd"] == req.popup_hwnd for p in window.popups(main)):
                raise HTTPException(404, "目标弹窗已关闭")
            hwnd = req.popup_hwnd
        menu_hwnd = None
        try:
            img, rect, menu_hwnd, anchor = capture.delayed_menu(hwnd, req.delay, busy, req.label, req.offset)
            if req.window.pid:
                window.verify_owner(hwnd, req.window.pid, req.window.created)
            return {"image": vision.encode_image(img), "rect": rect, "separate": menu_hwnd is not None, "anchor": anchor}
        except (LookupError, RuntimeError, ValueError, window.win32gui.error) as exc:
            raise HTTPException(400, str(exc)) from exc
        finally:
            fg = window.win32gui.GetForegroundWindow()
            if fg and not busy() and (fg == hwnd or (fg == menu_hwnd and inputq.popup_stamp(fg, hwnd))):
                _give_back_focus(prev, hwnd)

    # ------------------------------------------------------------ 运行流程

    engine = Engine(log_dir)
    hotkey = inputq.Hotkey(engine.emergency_stop)
    hotkey.set(inputq.DEFAULT_HOTKEY)
    engine.hotkey_error = hotkey.error
    app.state.engine, app.state.hotkey = engine, hotkey

    # ---- 邮件：密码（本机加密保存）和测试邮件
    @app.get("/api/smtp/password")
    def smtp_pass_state(which: str = "smtp") -> dict:
        if which not in ("smtp", "imap"):
            raise HTTPException(400, "which 只能是 smtp 或 imap")
        return {"set": mailer.has_password(which)}

    @app.post("/api/smtp/password")
    def smtp_pass_set(req: PassReq) -> dict:
        if req.which not in ("smtp", "imap"):
            raise HTTPException(400, "which 只能是 smtp 或 imap")
        if req.password:
            mailer.save_password(req.password, req.which)
        else:
            mailer.clear_password(req.which)
        return {"set": mailer.has_password(req.which)}

    @app.post("/api/imap/test")
    def imap_test(req: ImapTestReq) -> dict:
        """连一次接收服务器：能登录、能打开邮件夹就算成功，返回邮件数。"""
        t0 = time.perf_counter()
        box = None
        try:
            box = mailer.Inbox(req.settings)
            info = box.start()
        except mailer.MailError as e:
            return {"ok": False, "error": str(e)}
        finally:
            if box:
                box.close()
        return {"ok": True, **info, "folder": box.folder, "ms": round((time.perf_counter() - t0) * 1000)}

    @app.post("/api/smtp/test")
    def smtp_test(req: MailTestReq) -> dict:
        to = mailer.recipients(req.to)
        t0 = time.perf_counter()
        try:
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            mailer.send(req.settings, to,
                        i18n.select("【InstrUser_VeloSpectra】测试邮件", "[InstrUser_VeloSpectra] Test email"),
                        i18n.select(f"这是一封测试邮件，发送时间 {now}。\n能收到说明邮件服务器设置正确。\n\n—— InstrUser_VeloSpectra",
                                    f"Test sent at {now}.\nThis message confirms that outgoing email is working.\n\n—— InstrUser_VeloSpectra"))
        except mailer.MailError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "to": to, "ms": round((time.perf_counter() - t0) * 1000)}

    def ensure_hotkey(hk: str) -> None:
        if (engine.running or engine.remote) and hk != hotkey.combo:
            raise HTTPException(409, "运行或远程控制期间不能切换急停热键")
        try:
            hotkey.probe(hk)
        except ValueError as exc:
            raise HTTPException(409, f"急停热键不可用：{exc}") from exc
        hotkey.set(hk)
        engine.hotkey_error = hotkey.error
        if hotkey.error:
            raise HTTPException(409, f"急停热键不可用：{hotkey.error}")

    tester = Tester()

    def exclusive(fn):
        @wraps(fn)
        def dispatch(*args, **kwargs):
            if not tester.lock.acquire(blocking=False):
                raise HTTPException(409,"正在进行对象测试或启动操作")
            try:
                return fn(*args, **kwargs)
            finally:
                tester.lock.release()
        return dispatch

    @app.post("/api/hotkey/check")
    @exclusive
    def check_hotkey(req: dict):
        try:
            hotkey.probe(req.get("combo",""))
            return {"ok":True}
        except ValueError as exc:
            raise HTTPException(409,str(exc)) from exc

    def idle_for_test():
        if engine.running or engine.remote or engine.snapshot()["busy"]:
            raise HTTPException(409,"请先停止流程并关闭远程控制")
        if inputq.emergency.is_set():
            raise HTTPException(409,"已急停，请先在运行面板解除急停")
        inputq.reset()

    @app.post("/api/test/diagnose")
    @exclusive
    def diagnose(req: dict):
        idle_for_test()
        prev = window.win32gui.GetForegroundWindow()
        try:
            return tester.preview(req)
        finally:
            _give_back_focus(prev, 0)

    @app.post("/api/test/cancel")
    def cancel_test():
        tester.stop.set()
        tester.pending = None
        return {"ok":True}

    @app.post("/api/test/once")
    @exclusive
    def once(req: dict):
        idle_for_test()
        prev = window.win32gui.GetForegroundWindow()
        try:
            return tester.once(req, ensure_hotkey)
        finally:
            _give_back_focus(prev, 0)

    @app.post("/api/run/check")
    def run_check(req: CheckReq) -> dict:
        try:
            ctx, _, _ = engine.preflight(req.config, req.flow, req.start_node, manual=getattr(req, "manual", False))
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "warnings": ctx.flow_warnings}

    @app.post("/api/run/start")
    @exclusive
    def run_start(req: RunReq) -> dict:
        tester.pending = None
        hk = ((req.config.get("settings") or {}).get("hotkey") or inputq.DEFAULT_HOTKEY).strip()
        ensure_hotkey(hk)
        try:
            engine.start(req.config, req.flow, req.start_node, req.step)
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        return engine.snapshot()

    @app.post("/api/remote/on")
    @exclusive
    def remote_on(req: RemoteReq) -> dict:
        tester.pending = None
        hk = ((req.config.get("settings") or {}).get("hotkey") or inputq.DEFAULT_HOTKEY).strip()
        ensure_hotkey(hk)
        try:
            code = engine.remote_on(req.config)
        except RuntimeError as e:
            raise HTTPException(400, str(e))
        return {**engine.snapshot(), "control_code": code}

    @app.post("/api/remote/off")
    def remote_off() -> dict:
        engine.remote_off()
        return engine.snapshot()

    @app.post("/api/run/breakpoints")
    def run_breakpoints(body: dict) -> dict:
        session = engine.main_probes.session
        ids = body.get("nodes")
        if not session or session != body.get("session") or engine.flow_name != body.get("flow"):
            raise HTTPException(409, "运行流程已改变")
        if not isinstance(ids, list) or not all(str(i) in engine.module["data"] for i in ids):
            raise HTTPException(400, "断点包含当前流程中不存在的框")
        engine.breakpoints = frozenset(str(i) for i in ids)
        return {"ok": True}

    @app.post("/api/run/{action}")
    def run_ctl(action: str) -> dict:
        if action == "pause":
            engine.pause()
        elif action == "resume":
            engine.resume(step=False)
        elif action == "step":
            engine.resume(step=True)
        elif action == "reset-emergency":
            try:
                engine.reset_emergency()
            except RuntimeError as e:
                raise HTTPException(409, str(e))
        elif action == "stop":
            engine.stop("已按停止")
        else:
            raise HTTPException(404, "未知操作")
        return engine.snapshot()

    @app.post("/api/register/current")
    def register_current(body: dict) -> dict:
        return engine.register_store.current(str(body.get("project_id") or ""), str(body.get("id") or ""),
                                             body.get("definition"), body.get("revision"))

    @app.get("/api/run/state")
    def run_state(since: int = 0) -> dict:
        return engine.snapshot(since)

    if static_dir and os.path.isdir(static_dir):
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
    return app
