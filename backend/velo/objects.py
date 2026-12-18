# SPDX-License-Identifier: GPL-3.0-only
"""对象层：把配置里的页面、按钮命令、输入参数、输出参数变成可执行的操作。

配置就是前端保存的 JSON（中文字段名），这里直接按前端的字段读取：
  页面     props: 类型(主页/分页面/弹窗)、父页面、进入命令、退出命令、特征图、特征图_label、特征图_rects.crop
  按钮命令 props: 所在页面、按钮标签图_label、按钮标签图_rects.crop、点击方式（整张图用所在页面的特征图）
  输入参数 props: 所在页面、标签图、输入框位置_offset、数据类型、确认方式；values[]
  输出参数 props: 所在页面、形式、标签图、框位置_offset、数据类型、采样方式、采样间隔(ms)、稳定时间(秒)
下拉框没改过时前端不存值，显示的是第一项，所以这里的默认值与前端下拉框的第一项一致。
"""
from __future__ import annotations

import json
import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import logging
import math
import os
import re
import time

import cv2
import numpy as np

from . import capture, inputq, vision, window
from .input_language import EnglishInput

log = logging.getLogger("velo.objects")


class ObjError(Exception):
    """找不到、点不了、读不出、写入校验失败等：流程里走“失败 / 读取失败”出口。"""


class ConfirmFailed(ObjError):
    """输入已写入，但确认按钮没有成功。按钮可能已经点下，不能自动重做。"""


class ActionCancelled(ObjError):
    """点击在发出前被取消，仪器未收到操作。重新定位后可以重试。"""


class MenuOccluded(ObjError):
    """菜单遮挡使本次判断不可靠，不作为页面不存在。"""


class DesktopOccluded(ObjError):
    """前台被遮挡，不能据此判断页面已消失，也不能直接继续写入。"""
    def __init__(self, reason):
        super().__init__(str(reason))
        self.cover = reason if isinstance(reason, capture.Covered) else None


class RegionChanged(DesktopOccluded):
    """在同次定位的窗口图与屏幕图之间发生变化，只允许重新定位。"""


CANCEL_WAIT = 1.5    # 点击被取消后，鼠标需要连续静止这么多秒才重试
CANCEL_LIMIT = 20.0  # 每次重试前最多等待的秒数


class RefreshInput(Exception):
    """输入准备期间执行过监控处理，实际写入尚未开始。"""


class WindowGone(Exception):
    """仪器窗口找不到（程序关闭或崩溃）：停止整个流程。"""


def P(o: dict, k: str, default=None):
    v = (o.get("props") or {}).get(k)
    return default if v in (None, "") else v


def migrate(config: dict) -> dict:
    """旧配置兼容：输出参数形式“图形框”、等待方式“图形框稳定”等改名为“谱图”。"""
    old = "图" + "形框"
    text = json.dumps(config, ensure_ascii=False)
    if old not in text:
        return config
    def fields(obj):
        for key in ("形式", "mode", "trig"):
            if isinstance(obj.get(key), str):
                obj[key] = obj[key].replace(old, "谱图")
        return obj
    return json.loads(text, object_hook=fields)


def numeric_input(value) -> bool:
    text = str(value).strip()
    match = re.fullmatch(r"[+-]?([0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[Ee][+-]?[0-9]+)?", text)
    if not match:
        return False
    value = float(text.replace(",", "."))
    # Only the significand determines whether the original literal is zero.
    # Reject nonzero values rounded to ±0.0, but retain representable subnormals.
    return math.isfinite(value) and (value != 0 or not re.search("[1-9]", match[1]))


def num(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def labels(o, name):
    first = P(o, name + "_label")
    return ([first] if first else []) + [e["image"] for e in P(o, name + "_extras", [])]


def ancestry(page, inst):
    pages = {o["id"]: o for o in inst.get("page", [])}
    homes = [o for o in pages.values() if P(o, "类型", "主页") == "主页"]
    if len(homes) != 1:
        raise ObjError("仪器必须有且仅有一个主页")
    path = []
    while page and page not in path and pages.get(page["id"]) is page:
        path.append(page)
        if page is homes[0]:
            return path[::-1]
        page = pages.get(P(page, "父页面", homes[0]["id"]))
    raise ObjError("页面层级循环或父页面不存在")


def route(current, target, inst):
    src, dst = ancestry(current, inst), ancestry(target, inst)
    n = 0
    while n < min(len(src), len(dst)) and src[n] is dst[n]:
        n += 1
    path = src[n-1:][::-1] + dst[n:]
    steps = []
    for i, (a, b) in enumerate(zip(path, path[1:])):
        up = i < len(src) - n
        if len(path) > 2 and P(b, "允许自动进入", "是") == "否":
            raise ObjError(f"「{b['name']}」只允许从相邻父子页面直接进入")
        if up and P(a, "允许自动退出", "是") == "否":
            raise ObjError(f"「{a['name']}」不允许自动退出")
        steps.append((a, b, P(a, "退出命令") if up else P(b, "进入命令")))
    return steps


class Ctx:
    """一次运行用到的配置、图片缓存、窗口缓存。"""

    def __init__(self, config: dict, logger=None, fail_dir: str | None = None):
        """建立对象索引（编号 → 对象、所属仪器、类别），读取全局设置。编号重复时拒绝加载。"""
        config = migrate(config)
        self.cfg = config
        self.input_plan = None
        self.settings = config.get("settings") or {}
        self.retries = int(num(self.settings.get("retries"), 3))
        inputq.inputguard.guard.enabled = self.settings.get("block_input", "是") == "是"
        self.threshold = float(self.settings.get("threshold", vision.DEFAULT_THRESHOLD))
        if not 0 <= self.threshold <= 1:
            raise ValueError("默认相似度阈值必须在 0 到 1 之间")
        self.trace = None
        self.say = logger or (lambda level, msg: log.info(msg))
        self.fail_dir = fail_dir
        self.objs: dict[str, tuple[dict, dict, str]] = {}   # id → (对象, 所属仪器, 类别)
        self.required = {}
        self._running = False
        self._startup_pages = ()
        self._language = None
        ids = set()
        for inst in config.get("instruments") or []:
            if inst["id"] in ids:
                raise RuntimeError("仪器编号重复，请重新配置")
            ids.add(inst["id"])
            for kind in ("page", "command", "menu", "input", "output", "error", "notify"):
                for o in inst.get(kind) or []:
                    if o["id"] in self.objs:
                        raise RuntimeError(f"对象「{o.get('name', '未命名')}」的内部标识重复")
                    self.objs[o["id"]] = (o, inst, kind)
        # 通知：和仪器、寄存器并列（不属于哪台仪器）；{仪器名} 用所有仪器的名称
        names = "、".join(i.get("name", "") for i in config.get("instruments") or [])
        allinst = {"name": names or "InstrUser_VeloSpectra", "props": {}}
        for o in config.get("notifies") or []:
            self.objs[o["id"]] = (o, allinst, "notify")
        self._img: dict[tuple, np.ndarray | None] = {}
        self._hwnd: dict[str, int] = {}
        self._processes: dict[str, tuple[int, float]] = {}
        self._n_fail = 0
        self.inspect_only = False
        self.handler_revision = 0
        from .menus import MenuState
        self.menu_state = MenuState()

    @property
    def menu_windows(self):
        return self.menu_state.windows

    def block_menu(self, inst, command):
        key = self._processes.get(inst["id"], inst["id"])
        self.menu_state.blocked.add(key)
        self.say("error", f"仪器「{inst['name']}」菜单「{command}」无法确认已收起，"
                 "已禁止本次运行对该仪器发送键鼠操作。请手动收起菜单，核对仪器状态后重新启动。")

    def menu_blocked(self, inst) -> bool:
        return self._processes.get(inst["id"], inst["id"]) in self.menu_state.blocked

    def require_action(self, inst):
        if self._processes.get(inst["id"], inst["id"]) in self.menu_state.blocked:
            raise ObjError(f"仪器「{inst['name']}」菜单未确认收起，本次运行禁止键鼠操作和页面导航")

    def _is_panel(self, h, img=None):
        return self.menu_state.is_panel(h, image=img, threshold=self.threshold)

    # ------------------------------------------------------------ 基础

    def get(self, oid: str, kind: str | None = None) -> tuple[dict, dict]:
        if not oid or oid not in self.objs:
            raise ObjError("引用的对象不存在（可能已被删除）")
        o, inst, k = self.objs[oid]
        if kind and k != kind and not (kind == "command" and k == "menu"):
            raise ObjError(f"「{o['name']}」不是{kind}")
        return o, inst

    def name(self, oid: str) -> str:
        return self.objs[oid][0]["name"] if oid in self.objs else "（已删除）"

    def img(self, o: dict, field: str) -> np.ndarray | None:
        key = (o["id"], field)
        if key not in self._img:
            v = P(o, field)
            self._img[key] = vision.decode_image(v) if isinstance(v, str) and v.startswith("data:") else None
        return self._img[key]

    def page_of(self, o: dict) -> dict | None:
        pid = P(o, "所在页面")
        return self.objs[pid][0] if pid in self.objs else None

    def require_instrument(self, inst):
        if inst["id"] in self.required:
            return
        homes = [p for p in inst.get("page", []) if P(p, "类型", "主页") == "主页"]
        if len(homes) != 1 or not P(homes[0], "特征图"):
            raise ObjError(f"仪器「{inst['name']}」需要唯一的主页和主页截图")
        self.required[inst["id"]] = inst

    def _page_labels(self, page):
        tags = []
        for i, data in enumerate(labels(page, "特征图")):
            key = (page["id"], "page_label", i)
            if key not in self._img:
                self._img[key] = vision.decode_image(data)
            tags.append(self._img[key])
        return tags

    def _match_page(self, page, img, *, report=False):
        whole = self.img(page, "特征图")
        if whole is None:
            raise ObjError(f"页面「{page['name']}」没有有效截图")
        exact = img.shape == whole.shape and np.array_equal(img, whole)
        tags = [] if exact else self._page_labels(page)
        # 有标签的页面始终逐项确认。没有标签时仅容许轻微绘制差异，不能用整图高分跳过标签。
        similar = not exact and not tags and vision.same_page_rendering(img, whole)
        if report and self.trace:
            details = vision.label_details(img, tags, self.threshold)
            self.trace.page(page, img, exact or similar, details)
            matched = bool(details) and all(t["ok"] for t in details)
        else:
            # 仅跳过像素完全相同的主标签，附加标签仍须逐个命中。
            ref = (P(page, "特征图_rects") or {}).get("crop")
            if tags and img.shape == whole.shape and vision.exact_patch(img, tags[0], ref):
                matched = len(tags) == 1 or vision.all_labels(img, tags[1:], self.threshold)
            else:
                matched = bool(tags) and vision.all_labels(img, tags, self.threshold)
        if similar:
            return {"found": True, "method": "整页轻微色差"}
        if exact or matched:
            return {"found": True, "method": "整页" if exact else f"{len(tags)} 个标签全部匹配"}
        return None

    @staticmethod
    def _background(w):
        if w.minimized or w.hung:
            return None
        try:
            img = capture.print_window(w.hwnd)
            if img is not None and img.size and img.max() >= 10:
                return img
        except (RuntimeError, OSError, window.win32gui.error, ValueError):
            pass
        return None

    def _startup_candidates(self, inst, return_home):
        home = self.main_page(inst)
        pages = [home]
        if return_home:
            for page in inst.get("page", []):
                if P(page, "类型") != "分页面" or not P(page, "特征图"):
                    continue
                # 弹窗及其内部页面不能作为启动时自动退出的入口。
                if all(P(p, "类型") != "弹窗" for p in ancestry(page, inst)):
                    pages.append(page)
        for page in pages:
            if self.img(page, "特征图") is None:
                raise ObjError(f"仪器「{inst['name']}」的「{page['name']}」截图无效")
        return pages

    def _scan_startup(self, candidates, checkpoint):
        """在调用线程上每个窗口只取一帧。并行匹配同一帧，保留所有命中，包括整页命中。"""
        targets = [(key, p) for key, pages in candidates.items() for p in pages]
        hits = {key: [] for key in candidates}
        workers = min(4, os.cpu_count() or 1, len(targets))
        if workers > 1:
            for _, page in targets:
                self._page_labels(page)
        with (ThreadPoolExecutor(workers, thread_name_prefix="startup") if workers > 1 else nullcontext()) as pool:
            for w in window.process_windows():
                if checkpoint:
                    checkpoint()
                inputq.check()
                try:
                    stamp = window.process_stamp(w.pid)
                    window.verify_owner(w.hwnd, w.pid, stamp)
                except LookupError:
                    continue
                img = self._background(w)
                if img is None:
                    continue
                match = pool.map if pool else map
                results = match(lambda page: self._match_page(page, img), (p for _, p in targets))
                for (key, page), result in zip(targets, results):
                    inputq.check()
                    if result:
                        hits[key].append((page, w.hwnd, w.pid, stamp))
        inputq.check()
        return hits

    @staticmethod
    def _ambiguous_pages(inst, pages):
        names = "、".join(f"「{p['name']}」" for p in pages)
        return ObjError(f"仪器「{inst['name']}」同时匹配多个页面：{names}，请补充各页面独有的固定标签")

    def bind_homes(self, checkpoint=None, *, return_home=True):
        """先确定所有仪器的唯一窗口、页面和完整退出路径，再逐台返回主页。"""
        self._running = True
        if not self.required:
            return
        return_home = return_home and not self.inspect_only and not getattr(self, "_passive", False)
        pages = {k: self._startup_candidates(inst, return_home) for k, inst in self.required.items()}
        hits = self._scan_startup(pages, checkpoint)
        bound, handles, plans = {}, {}, {}
        for key, matches in hits.items():
            inst = self.required[key]
            name = inst["name"]
            if not matches:
                scope = "主页或分页面" if len(pages[key]) > 1 else "主页"
                raise ObjError(f"未找到仪器「{name}」的{scope}，请恢复窗口并检查截图和固定标签")
            if len({m[1] for m in matches}) > 1:
                raise ObjError(f"仪器「{name}」匹配到多个窗口，请补充能区分仪器的固定标签")
            if len(matches) > 1:
                raise self._ambiguous_pages(inst, [m[0] for m in matches])
            current, h, pid, created = matches[0]
            if (pid, created) in bound.values():
                raise ObjError(f"仪器「{name}」与另一台仪器匹配到同一进程，无法按 PID 区分")
            try:
                window.verify_owner(h, pid, created)
            except LookupError as exc:
                raise ObjError(f"仪器「{name}」初始化期间窗口已变化，请重新启动流程") from exc
            bound[key], handles[key] = (pid, created), h
            home = self.main_page(inst)
            if current is not home:
                try:
                    plans[key] = self.navigation_plan(current, home, inst)
                except ObjError as exc:
                    raise ObjError(f"仪器「{name}」无法从「{current['name']}」返回主页：{exc}") from exc

        # 退出命令也必须在已核实的进程内重新定位。失败或停止时不保留临时绑定。
        self._processes, self._hwnd = bound, handles
        try:
            for key, plan in plans.items():
                inst = self.required[key]
                self._startup_pages = pages[key]
                current = hits[key][0][0]
                self.say("info", f"仪器「{inst['name']}」启动时位于「{current['name']}」，正在逐级返回主页")
                try:
                    handles[key] = self._follow_plan(plan, inst, checkpoint)
                except ObjError as exc:
                    raise ObjError(f"仪器「{inst['name']}」启动时返回主页失败：{exc}") from exc
                self.say("info", f"仪器「{inst['name']}」已返回主页")
        except BaseException:
            self._processes, self._hwnd = {}, {}
            raise
        finally:
            self._startup_pages = ()
        for key, (pid, _) in bound.items():
            self.say("info", f"主页识别成功，仪器「{self.required[key]['name']}」已绑定 PID {pid}")

    def bound_process(self, inst):
        key = inst["id"]
        if key not in self._processes:
            rule = P(inst, "窗口") or {}
            if self._running or not isinstance(rule, dict) or not rule.get("pid") or not rule.get("created"):
                raise WindowGone(f"仪器「{inst['name']}」尚未绑定进程")
            self._processes[key] = (int(rule["pid"]), float(rule["created"]))
        try:
            window.verify_process(*self._processes[key])
        except LookupError as exc:
            raise WindowGone(f"仪器「{inst['name']}」：{exc}") from exc
        return self._processes[key]

    def inst_hwnd(self, inst: dict) -> int:
        """仅供仪器预览和报错监控。实际操作由 find_page 唯一确定目标。"""
        pid, _ = self.bound_process(inst)
        candidates = [w for w in window.process_windows(pid) if not self._is_panel(w.hwnd)]
        if not candidates:
            raise ObjError(f"进程 {pid} 暂无可见窗口")
        key = inst["id"]
        w = next((v for v in candidates if v.hwnd == self._hwnd.get(key)), candidates[0])
        self.check_target(inst, w.hwnd)
        self._hwnd[key] = w.hwnd
        return w.hwnd

    def check_target(self, inst: dict, hwnd: int) -> None:
        try:
            window.verify_owner(hwnd, *self.bound_process(inst))
        except LookupError as exc:
            raise ObjError("所选窗口已关闭或不再属于绑定进程") from exc

    def start_english(self, say, target=None):
        self._language = EnglishInput(self.settings, say)
        if not self._language.enabled:
            return
        if target is not None:
            hwnd, inst = target
            self._language.prepare(hwnd, *self.bound_process(inst))
        else:
            for key, hwnd in self._hwnd.items():
                inputq.check()
                self._language.prepare(hwnd, *self._processes[key])

    def stop_english(self):
        session, self._language = self._language, None
        if session:
            session.restore()

    def monitor_copy(self):
        """共享只读配置和已绑定的进程身份，隔离运行缓存。采样绝不置前或导航。"""
        ctx = copy.copy(self)
        ctx._img = dict(self._img)
        ctx._hwnd = dict(self._hwnd)
        ctx._processes = dict(self._processes)
        ctx.say = lambda *args, **kwargs: None
        ctx.fail_dir = ctx.trace = None
        ctx.read_wait = inputq.sleep
        ctx._language = None
        ctx._passive = True
        return ctx

    def _front_frame(self, hwnd: int, activate: bool = True):
        """前台截图。截图瞬间焦点被别的窗口抢走时重新置前再截，只读操作，重试没有副作用。持续遮挡不重试。"""
        retries = max(0, int(getattr(self, "retries", 0)))
        for attempt in range(retries + 1):
            try:
                return capture.grab_window(hwnd, activate or attempt > 0, guard=True)
            except capture.Covered:
                raise
            except capture.DesktopChanged as exc:
                if attempt >= retries:
                    raise
                log.info("截图时窗口失去焦点，重新置前后再截（第 %d 次）：%s", attempt + 1, exc)
                inputq.sleep(0.3 * (attempt + 1))

    def grab(self, hwnd: int):
        """置前并截图；返回 (图像, 截图区域左上角的屏幕坐标)。"""
        inputq.check()
        try:
            if (getattr(self, "_passive", False) or
                    self.menu_state.blocked and any(isinstance(key, tuple) and key[0] == window.info(hwnd).pid
                                                    for key in self.menu_state.blocked)):
                img = self._background(window.info(hwnd))
                if img is None:
                    raise ObjError("后台无法读取窗口图像")
                return img, window.window_rect(hwnd)[:2]
            img, rect, fg = self._front_frame(hwnd)
            # 不同窗口可有独立的输入布局。只在前台操作已绑定窗口时复核。
            if fg and self._language and self._language.enabled:
                _, pid = window.win32process.GetWindowThreadProcessId(hwnd)
                for owner in self._processes.values():
                    if owner[0] == pid:
                        if self._language.prepare(hwnd, *owner):
                            img, rect, fg = self._front_frame(hwnd, False)
                        break
        except capture.DesktopChanged as e:
            raise DesktopOccluded(e) from e
        except (RuntimeError, capture.mss.exception.ScreenShotError) as e:
            raise ObjError(str(e)) from e
        if not fg:
            raise DesktopOccluded("未能确认仪器窗口在前台，已丢弃本帧")
        return img, rect[:2]

    def save_fail(self, screen, what: str, res: dict | None = None) -> None:
        """识别失败时保存当时的截图（画出找到的位置），便于事后排查。"""
        if not self.fail_dir or screen is None:
            return
        try:
            os.makedirs(self.fail_dir, exist_ok=True)
            self._n_fail += 1
            safe = re.sub(r"[^\w]+", "_", what)[:40]
            fn = os.path.join(self.fail_dir, f"{self._n_fail:03d}-{safe}.png")
            cv2.imencode(".png", vision.annotate(screen, res or {}))[1].tofile(fn)
            self.say("info", f"失败截图已保存：{fn}")
        except Exception:
            log.exception("保存失败截图出错")

    # ------------------------------------------------------------ 找窗口（主窗口 / 弹窗）

    def _windows_for(self, page, inst):
        pid, _ = self.bound_process(inst)
        return [w.hwnd for w in window.process_windows(pid) if not self._is_panel(w.hwnd)]

    @staticmethod
    def verify_regions(img, *rects):
        for rect in rects:
            if rect is not None:
                try:
                    capture.verify_region(img, rect)
                except capture.Covered as exc:
                    raise RegionChanged("操作区域被遮挡或正在变化，已丢弃本帧") from exc

    def _visible_match(self, page, h, img, snapshot, report=False):
        """在一帧画面上确认页面。被浮窗或窗口内菜单遮挡而无法判断时抛出异常，不给出误判。"""
        if isinstance(img, capture.ComparedFrame):
            if not self._match_page(page, img.reference):
                return None
            if not self._match_page(page, img):
                raise DesktopOccluded("前台页面标签被浮窗遮挡，已丢弃本帧")
        if self._is_panel(h, img):
            return None
        result = self._match_page(page, img, report=report)
        if self._is_panel(h):
            return None
        overlay = self.menu_state.frame_overlay(h, snapshot, img)
        if overlay is None:
            return result
        if not result:
            if not self._match_page(page, overlay.before):
                return None
            raise MenuOccluded("窗口内菜单遮挡页面特征，暂时无法确认页面")
        if result["method"] == "整页轻微色差":
            raise MenuOccluded("窗口内有菜单遮挡，无固定标签时无法确认页面")
        if result["method"] != "整页":
            # 不能把菜单自身的文字当成页面标签。未被遮挡的完整标签组仍可用。
            for i, _ in enumerate(labels(page, "特征图")):
                tag = self._img[page["id"], "page_label", i]
                hit = vision.label_match(img, tag, self.threshold)
                if not hit["ok"] or overlay.covers(hit["rect"]):
                    raise MenuOccluded("页面特征与窗口内菜单重叠，暂时无法确认页面")
        self.menu_state.verify(h, snapshot)
        return result

    def page_status(self, page, inst):
        """只判断页面是否可见。定位点击目标仍由 find_page 要求唯一匹配。"""
        if self.img(page, "特征图") is None:
            raise ObjError(f"页面「{page['name']}」没有特征图，无法确认页面")
        inputq.check()
        try:
            handles = self._windows_for(page, inst)
        except (window.win32gui.error, OSError):
            return 0
        uncertain = None
        for h in handles:
            inputq.check()
            snapshot = self.menu_state.snapshot(h)
            try:
                self.check_target(inst, h)
                if len(handles) > 1 or getattr(self, "_passive", False):
                    img = self._background(window.info(h))
                else:
                    img, _ = self.grab(h)
                if img is None or not img.size or img.max() < 10:
                    continue
                self.check_target(inst, h)
            except DesktopOccluded:
                raise
            except (ObjError, window.win32gui.error, capture.win32ui.error, OSError, RuntimeError):
                # 一个候选窗口不可读时，仍要检查其余窗口。进程失效和急停继续向外传递。
                continue
            try:
                if self._visible_match(page, h, img, snapshot, report=True):
                    return 1
            except MenuOccluded as exc:
                uncertain = exc
        if uncertain:
            raise uncertain
        return 0

    def _output_frame(self, h, inst, page, snapshot):
        try:
            return self.grab(h)
        except DesktopOccluded as exc:
            cover = exc.cover
            if (not cover or not cover.external or snapshot[1] is not None
                    or self.menu_state.opening or self.menu_state.windows or self.menu_state.blocked):
                raise
            # 只有读取输出可以回退。使用新截取的窗口图，再由 find_page 复核全部特征。
            self.check_target(inst, h)
            info = window.info(h)
            if (info.rect != cover.bounds or window.win32gui.GetForegroundWindow() != h
                    or self._windows_for(page, inst) != [h]):
                raise
            image = self._background(info)
            self.check_target(inst, h)
            self.menu_state.verify(h, snapshot)
            if (image is None or image.shape[:2] != (info.rect[3], info.rect[2])
                    or window.window_rect(h) != info.rect or window.win32gui.GetForegroundWindow() != h
                    or self._windows_for(page, inst) != [h]):
                raise
            self.say("info", f"仪器「{inst['name']}」被外部窗口遮挡，本次输出改用新采集的窗口图像")
            return image, info.rect[:2]

    def find_page(self, page, inst, quiet=False, *, output=False):
        """在仪器进程的窗口中查找页面，返回 (窗口句柄, 截图, 窗口原点, 匹配信息)，未找到返回 None。"""
        if self.img(page, "特征图") is None:
            raise ObjError(f"页面「{page['name']}」没有特征图，无法确认页面")
        handles = self._windows_for(page, inst)
        if not handles:
            return None
        if len(handles) > 1:
            matched = []
            competing = []
            uncertain = None
            for h in handles:
                inputq.check()
                snapshot = self.menu_state.snapshot(h)
                try:
                    self.check_target(inst, h)
                    img = self._background(window.info(h))
                except (ObjError, window.win32gui.error, OSError):
                    continue
                try:
                    if img is None:
                        continue
                    if self._visible_match(page, h, img, snapshot):
                        matched.append(h)
                    # 退出过程中同一进程也可能新开一个窗口，不能只检查预期页面。
                    competing.extend(p for p in self._startup_pages if p is not page and self._match_page(p, img))
                except MenuOccluded as exc:
                    uncertain = exc
            if matched and competing:
                raise self._ambiguous_pages(inst, [page, *competing])
            if not matched:
                if uncertain:
                    raise uncertain
                return None
            if len(matched) != 1:
                raise ObjError(f"同一进程内多个窗口匹配页面「{page['name']}」，请增加固定标签")
            handles = matched
        h = handles[0]
        snapshot = self.menu_state.snapshot(h)
        try:
            self.check_target(inst, h)
            img, org = self._output_frame(h, inst, page, snapshot) if output else self.grab(h)
            self.check_target(inst, h)
        except (ObjError, window.win32gui.error, OSError) as exc:
            if quiet and h not in self._windows_for(page, inst):
                return None
            raise ObjError(f"页面「{page['name']}」截图失败：{exc}") from exc
        result = self._visible_match(page, h, img, snapshot, report=True)
        if result:
            # 启动退出命令和切页确认都使用本次定位的同一帧，防止画面变化后误认主页。
            if self._startup_pages:
                others = [p for p in self._startup_pages if p is not page and self._match_page(p, img)]
                if others:
                    raise self._ambiguous_pages(inst, [page, *others])
            if self.trace and not self.trace.data.get("matchedWindow"):
                self.trace.window(window.info(h))
            return h, img, org, dict(result, _menu_snapshot=snapshot)
        return None

    def main_page(self, inst):
        return next((p for p in inst.get("page", []) if P(p, "类型", "主页") == "主页"), None)

    def action_checkpoint(self):
        """只在流程线程的可重定位边界处理中断。采样副本不得执行处理分支。"""
        if getattr(self, "_passive", False) or self.trace or not getattr(self, "menu_pending", lambda: False)():
            return False
        self.menu_dispatch()
        return True

    def _wait_page(self, page, inst, after):
        """命令发出后等待页面出现并保持稳定，返回窗口句柄。监控处理占用的时间不计入超时。"""
        timeout = num(P(page, "加载超时(秒)"), 10)
        stable = num(P(page, "稳定时间(ms)"), 300) / 1000
        if not 0 <= stable < timeout < math.inf:
            raise ObjError("页面稳定时间必须非负并小于加载超时")
        end, since = time.monotonic() + timeout, None
        while time.monotonic() < end:
            start = time.monotonic()
            if self.action_checkpoint():
                end += time.monotonic() - start
                since = None
            inputq.sleep(0.1)
            found = self.find_page(page, inst, True)
            start = time.monotonic()
            if self.action_checkpoint():
                end += time.monotonic() - start
                since = None
                continue
            if found:
                since = since or time.monotonic()
                if time.monotonic() - since >= stable:
                    inputq.check()
                    return found[0]
            else:
                since = None
        raise ObjError(f"{after}后 {timeout:g} 秒内未确认页面「{page['name']}」稳定")

    def go_home(self, inst):
        home = self.main_page(inst)
        if not home:
            raise ObjError("没有主页")
        self.goto_page(home, inst)

    def goto_page(self, page, inst, depth=0):
        """确保仪器停在指定页面。已在该页则不操作，否则识别当前页并按导航路径逐步跳转。"""
        self.require_action(inst)
        # 弹窗可能禁用主窗口。优先识别前景弹窗，避免在其背后误认父页面。
        pages = inst.get("page", [])
        # 命令之后原窗口可能先销毁。仅等待窗口，不重复发送命令。
        timeout = num(P(page, "加载超时(秒)"), 10)
        if not 0 < timeout < math.inf:
            raise ObjError("页面加载超时必须是有限正数")
        until = time.monotonic() + timeout
        while True:
            start = time.monotonic()
            if self.action_checkpoint():
                until += time.monotonic() - start
            if self._windows_for(page, inst):
                break
            if time.monotonic() >= until:
                raise ObjError(f"等待页面「{page['name']}」的窗口超时")
            inputq.sleep(.1)
        popup_pages = [p for p in pages if P(p, "特征图") and
                       any(P(parent, "类型") == "弹窗" for parent in ancestry(p, inst))]
        hits = [p for p in popup_pages if self.find_page(p, inst, True)]
        if not hits and page not in popup_pages and self.find_page(page, inst, True):
            return
        if len(hits) == 1 and hits[0] is page:
            return
        if self.inspect_only:
            raise ObjError("当前页面不匹配，测试不会执行导航")
        if not hits:
            hits = [p for p in pages if p is not page and p not in popup_pages and P(p, "特征图")
                    and self.find_page(p, inst, True)]
        if len(hits) != 1:
            raise ObjError("无法唯一确定当前页面，请检查各页面的固定标签")
        self._follow_plan(self.navigation_plan(hits[0], page, inst), inst)

    def _follow_plan(self, plan, inst, checkpoint=None):
        hwnd = None
        for cmd, dest in plan:
            if checkpoint:
                checkpoint()
            inputq.check()
            self.click_command(cmd, inst, navigate=False)
            hwnd = self._wait_page(dest, inst, cmd["name"])
        return hwnd

    def navigation_plan(self, current, page, inst):
        plan = []
        for a, b, cid in route(current, page, inst):
            if not cid:
                raise ObjError(f"未设置从「{a['name']}」到「{b['name']}」的命令")
            cmd, owner = self.get(cid, "command")
            if owner is not inst or self.page_of(cmd) is not a or not P(b, "特征图"):
                raise ObjError(f"导航命令「{cmd['name']}」所在页面错误或目标缺少截图")
            if not 0 <= num(P(b, "稳定时间(ms)"), 300)/1000 < num(P(b, "加载超时(秒)"), 10) < math.inf:
                raise ObjError("页面稳定时间必须非负并小于加载超时")
            if self.is_menu(cmd):
                from .menus import validate
                validate(cmd)
            elif P(cmd, "点击方式") == "快捷键":
                try:
                    inputq.shortcut(P(cmd, "快捷键"))
                except inputq.InputError as exc:
                    raise ObjError(str(exc)) from exc
            elif not P(cmd, "按钮标签图_label"):
                raise ObjError(f"导航命令「{cmd['name']}」缺少按钮截图")
            plan.append((cmd, b))
        return plan

    def _retry(self, what, o, inst, fn):
        """只允许只读操作重试，不在监控中发出导航命令。"""
        for k in range(max(0, self.retries) + 1):
            try:
                return fn()
            except ObjError as exc:
                if k >= self.retries:
                    raise
                self.say("warn", f"{what}失败：{exc}")
                inputq.sleep(0.7)

    def is_menu(self, cmd):
        return self.objs.get(cmd["id"], (None, None, None))[2] == "menu"

    def command_target(self, cmd, inst, navigate=False):
        """定位命令按钮但不点击，返回 (窗口句柄, 动作)。动作是快捷键文本，或 (屏幕 x, y, 点击方式, 长按毫秒)。"""
        self.require_action(inst)
        page = self.page_of(cmd)
        if not page or page not in inst.get("page", []):
            raise ObjError("命令没有有效的所属页面")
        if navigate:
            self.goto_page(page, inst)
        hit = self.find_page(page, inst)
        if not hit:
            raise ObjError("命令所在页面未匹配")
        h, img, org, _ = hit
        how = P(cmd, "点击方式", "单击")
        if how == "快捷键":
            try:
                return h, inputq.shortcut(P(cmd, "快捷键"))
            except inputq.InputError as exc:
                raise ObjError(str(exc)) from exc
        if how not in ("单击", "双击", "右键", "长按") and not (how == "悬停" and self.is_menu(cmd)):
            raise ObjError("未知操作")
        hold = num(P(cmd, "长按时长(ms)"), 800)
        if how == "长按" and not 0 < hold < math.inf:
            raise ObjError("长按时长必须为正数")
        btn = self.img(cmd, "按钮标签图_label")
        if btn is None:
            raise ObjError("还没有框选按钮")
        if hit[3]["method"] == "整页" and P(cmd, "按钮标签图_rects", {}).get("crop"):
            rect = P(cmd, "按钮标签图_rects")["crop"]
            region = tuple(rect[k] for k in ("x","y","w","h"))
            x, y, w, ht = region
            aligned = np.array_equal(img[y:y+ht, x:x+w], btn)
        else:
            aligned = False
        if self.is_menu(cmd):
            from .menus import entry_rect
            region = entry_rect(img, btn, self.threshold)
            aligned = True
        method = "整页坐标" if aligned else "按钮图形"
        if aligned:
            res = {"found":True, "label_rect":region}
        else:
            score, region, _ = vision.match_multiscale(img, btn, self.threshold)
            res = {"found":score >= self.threshold, "label_rect":region}
            if not res["found"]:
                # 刚点过的按钮会留下键盘焦点框，整体相似度下降。只放行多出一圈细线的原按钮。
                focused = vision.focus_variant(img, btn, self.threshold, P(cmd, "按钮标签图_rects", {}).get("crop"))
                if focused:
                    res, method = {"found":True, "label_rect":focused}, "按钮图形（带焦点框）"
        if self.trace:
            self.trace.target(cmd, img, {**res, "score":1.0 if aligned else score, "method":method}, h)
        if not res["found"] or not res.get("label_rect"):
            self.save_fail(img, f"按钮_{cmd['name']}", {**res, "found":False})
            raise ObjError(f"找不到按钮「{cmd['name']}」（图像相似度 {score:.2f}，阈值 {self.threshold:.2f}）")
        self.verify_regions(img, res["label_rect"])
        x, y, w, ht = res["label_rect"]
        return h, (org[0]+x+w//2, org[1]+y+ht//2, how, hold)

    def click_command(self, cmd, inst, navigate=True):
        self.require_action(inst)
        if self.is_menu(cmd):
            from .menus import run
            return run(self, cmd, inst, navigate)
        for attempt in range(max(0, self.retries) + 1):
            mark = self.desktop_mark()
            try:
                while True:
                    self.action_checkpoint()
                    h, action = self.command_target(cmd, inst, navigate)
                    if self.trace:
                        self.trace.before_send(h)
                    self.check_target(inst, h)
                    if not self.action_checkpoint():
                        break
            except ObjError as exc:
                # 还在定位按钮，什么都没发出。别的程序弹出窗口挡住或抢走前台时，重新置前后再定位。
                new = self.intruders(mark) if attempt < self.retries else []
                if not new or self.menu_blocked(inst):
                    raise
                self.say("warn", f"命令「{cmd['name']}」定位时出现新窗口「{new[0]}」（{exc}），重新置前后重试（第 {attempt + 1} 次）")
                inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)
                continue
            try:
                if isinstance(action, str):
                    inputq.keys(h, action)
                else:
                    inputq.click(h, *action)
                    inputq.move_away(h)
                break
            except (inputq.Cancelled, inputq.FocusLost) as exc:
                # 点击或按键尚未发出：等一下，重新定位按钮后再操作，不会造成重复操作。
                if attempt >= self.retries:
                    raise ObjError(str(exc)) from exc
                self.say("warn", f"命令「{cmd['name']}」{exc}，等鼠标静止后重试（第 {attempt + 1} 次）")
                inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)
            except inputq.InputError as exc:
                raise ObjError(str(exc)) from exc
        self.say("info", f"已执行命令「{cmd['name']}」")
        page = self.page_of(cmd)
        if page and P(page, "类型", "主页") == "弹窗":
            self._settle_after_popup(h, inst)

    def _settle_after_popup(self, popup: int, inst: dict, close_wait: float = 2.0, settle: float = 1.5):
        """弹窗内的命令执行后：弹窗若随之关闭，等它从屏幕上消失、其余窗口画面稳定后再继续。

        关闭动画期间屏幕上仍残留弹窗图像，紧接着截图会把残影当成父页面内容，造成静默读错。
        按钮没有关闭弹窗（如“应用”）时只等 close_wait 秒，不报错。"""
        end = time.monotonic() + close_wait
        while time.monotonic() < end:
            if not window.win32gui.IsWindow(popup) or not window.win32gui.IsWindowVisible(popup):
                break
            inputq.sleep(0.05)
        else:
            return
        try:
            pid, _ = self.bound_process(inst)
        except ObjError:
            return
        inputq.sleep(0.25)
        prev, end = None, time.monotonic() + settle
        while time.monotonic() < end:
            try:
                frames = []
                for w in window.process_windows(pid):
                    if self._is_panel(w.hwnd):
                        continue
                    img = capture.grab_window(w.hwnd, False)[0]
                    frames.append((w.hwnd, hash(img.tobytes()) if img is not None else None))
                sig = tuple(frames)
            except (window.win32gui.error, OSError, RuntimeError, ObjError, capture.DesktopChanged,
                    capture.mss.exception.ScreenShotError):
                sig = None
            if sig is not None and sig == prev:
                return
            prev = sig
            inputq.sleep(0.1)
        log.info("弹窗关闭后 %.1f 秒内画面仍在变化，继续执行", settle)

    def _locate_box(self, o: dict, inst: dict, pos_field: str):
        # 光标闪烁或读数刷新可能会落在两份图之间。重取整个定位结果，不重放点击或写入。
        for delay in (.04, .08, .16, .32):
            try:
                return self._locate_box_once(o, inst, pos_field)
            except RegionChanged:
                if getattr(self, "_passive", False):
                    raise
                log.info("控件「%s」前台区域正在变化，仅重新取图", o["name"])
                inputq.sleep(delay)
        return self._locate_box_once(o, inst, pos_field)

    def _locate_box_once(self, o: dict, inst: dict, pos_field: str):
        """找标签并按偏移得到值框。返回 (hwnd, 截图, 原点, 值框矩形)。"""
        label = self.img(o, "标签图")
        off = P(o, pos_field + "_offset")
        if P(o, "标签识别方式") == "区域 OCR":
            try:
                vision.check_ocr_offset(off, P(o, "标签文本"))
            except ValueError as exc:
                raise ObjError(str(exc)) from exc
        if label is None or not off:
            raise ObjError(f"「{o['name']}」还没有框选标签和值框")
        page = self.page_of(o)
        if not page or page not in inst.get("page", []):
            raise ObjError("没有有效的所属页面")
        hit = self.find_page(page, inst, True, output=pos_field == "框位置")
        if not hit:
            raise ObjError(f"未匹配所在页面「{page['name']}」")
        h, img, org, match = hit
        snapshot = match["_menu_snapshot"]
        res = vision.locate(img, label, off, self.threshold)
        if self.trace:
            self.trace.target(o, img, res, h)
        if res["found"] and res.get("box_rect"):
            regions = [res.get("label_rect"), res["box_rect"]]
            if (P(o,"数据类型") == "滑块" or P(o,"形式") == "进度条") and P(o,"数值模式") == "自动读取刻度":
                from .controls import scale_spec, scale_rect
                scale_spec(o)
                regions.append(scale_rect(o, res["box_rect"]))
            self.verify_regions(img, *regions)
            overlay = self.menu_state.frame_overlay(h, snapshot, img)
            if overlay and any(overlay.covers(rect) for rect in regions if rect):
                raise MenuOccluded("窗口内菜单遮挡控件，无法确认输出")
            self.menu_state.verify(h, snapshot)
            return h, img, org, res["box_rect"]
        self.save_fail(img, o["name"], res)
        raise ObjError(f"找不到「{o['name']}」：" + res.get("error", "定位失败"))

    def read_input(self, o, inst):
        from .controls import read_series
        return read_series(self, o, inst, True)

    def read_output(self, o, inst):
        from .controls import run_steps
        return run_steps(self, self.output_steps(o, inst))

    def output_steps(self, o, inst):
        from .controls import series_steps
        src = None
        if P(o, "回读来源"):
            src, owner = self.get(P(o, "回读来源"), "input")
            if owner is not inst:
                raise ObjError("回读来源不属于当前仪器")
        # 回读输出与普通输出一样按全局重试次数重读，例如弹窗刚关闭、页面暂未稳定时。
        for k in range(max(0, self.retries) + 1):
            try:
                return (yield from series_steps(self, o, inst, source=src))
            except ObjError as exc:
                if k >= self.retries:
                    raise
                self.say("warn", f"读取「{o['name']}」失败：{exc}")
                yield 0.7

    def desktop_mark(self):
        """动作开始前的桌面状态：(可见窗口, 时间)。只在流程运行时记录。"""
        if not getattr(self, "_running", False):
            return None
        try:
            from .desktopwatch import watch
            watch.start()
            return window.desktop_mark(), time.monotonic()
        except Exception:  # noqa: BLE001  枚举失败时不做新窗口判断
            return None

    def intruders(self, mark) -> list[str]:
        """mark 之后是否有别的程序的窗口冒出来或抢走前台。本工程各仪器自己的窗口（弹窗、菜单）不算。"""
        # 只在流程运行时判断。界面上的单次对象测试由人看着，失败就直接报给人。
        if mark is None or not getattr(self, "_running", False):
            return []
        import os
        own = {os.getpid(), *(pid for pid, _ in getattr(self, "_processes", {}).values())}
        try:
            from .desktopwatch import watch
            # 一闪而过的窗口事后枚举不到，靠前台切换记录补上。
            return window.intruders(mark[0], own) or watch.since(mark[1], own)
        except Exception:  # noqa: BLE001
            return []

    def write_input(self, o, inst, value, verify=True):
        self.require_action(inst)
        from .controls import write_control
        for attempt in range(max(0, self.retries) + 1):
            mark = self.desktop_mark()
            try:
                return write_control(self, o, inst, value, verify)
            except ActionCancelled as exc:
                # 第一下点击或拖动没有发出，或键入中途失去焦点。整个写入从头重做，输入框会先清空。
                if attempt >= self.retries:
                    raise
                self.say("warn", f"设置「{o['name']}」{exc}，等鼠标静止后重试（第 {attempt + 1} 次）")
                inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)
            except (ConfirmFailed, RefreshInput):
                raise
            except ObjError as exc:
                # 写入期间别的程序弹出窗口或抢走了前台。写入的是绝对值，从头重做是安全的。
                new = self.intruders(mark) if attempt < self.retries else []
                if not new or self.menu_blocked(inst):
                    raise
                self.say("warn", f"设置「{o['name']}」时出现新窗口「{new[0]}」（{exc}），重新置前后重试（第 {attempt + 1} 次）")
                inputq.wait_quiet(CANCEL_WAIT, CANCEL_LIMIT)

    def read_curve(self, o: dict, inst: dict) -> dict:
        """读谱图里的 x-y 曲线：按坐标刻度（OCR 自动读，或手动填写的范围）把曲线颜色的像素换算成数值。
        返回 {"x": [...], "y": [...], "how": 说明}。"""
        return self._retry(f"读取曲线「{o['name']}」", o, inst, lambda: self._curve_once(o, inst))

    def _tick_rect(self, o: dict, box, key: str):
        """框位置_ticks 里的刻度区、色条（相对标签保存）换算成整张截图里的矩形；没框时返回 None。"""
        t = (P(o, "框位置_ticks") or {}).get(key)
        if not t:
            return None
        off = P(o, "框位置_offset") or {}
        if off.get("ocr"):
            scale = box[2] / off["w"]
            return (round(box[0]+(t["dx"]-off["dx"])*scale), round(box[1]+(t["dy"]-off["dy"])*scale),
                    round(t["w"]*scale), round(t["h"]*scale))
        lx, ly = box[0] - off.get("dx", 0), box[1] - off.get("dy", 0)   # 标签位置
        return (lx + t["dx"], ly + t["dy"], t["w"], t["h"])

    def _axes(self, o: dict, img, box):
        """谱图、康托图的 X、Y 坐标：按刻度 OCR 或手动范围得到 像素→数值 的函数。返回 (fx, fy, 说明)。"""
        bx, by, bw, bh = box
        xlog, ylog = P(o, "X轴类型") == "对数", P(o, "Y轴类型") == "对数"
        if P(o, "坐标轴", "自动读取刻度") == "手动填写范围":
            rng = [num(P(o, k), float("nan")) for k in ("X最小", "X最大", "Y最小", "Y最大")]
            if any(v != v for v in rng):
                raise ObjError(f"「{o['name']}」没有填全坐标范围（X最小/X最大/Y最小/Y最大）")
            fx, _ = vision.fit_axis([(bx, rng[0]), (bx + bw - 1, rng[1])], xlog)
            fy, _ = vision.fit_axis([(by + bh - 1, rng[2]), (by, rng[3])], ylog)
            return fx, fy, "手动范围"
        rx, ry = self._tick_rect(o, box, "xt"), self._tick_rect(o, box, "yt")
        if not rx or not ry:
            raise ObjError(f"「{o['name']}」还没有框选 X、Y 轴的刻度区")
        tx = vision.axis_ticks(img, rx, "x")
        ty = vision.axis_ticks(img, ry, "y")
        try:
            fx, nx = vision.fit_axis(tx, xlog)
        except ValueError as e:
            raise ObjError(f"X 轴刻度：{e}（读到 {[v for _, v in tx]}）")
        try:
            fy, ny = vision.fit_axis(ty, ylog)
        except ValueError as e:
            raise ObjError(f"Y 轴刻度：{e}（读到 {[v for _, v in ty]}）")
        return fx, fy, f"X 轴 {nx}、Y 轴 {ny}"

    def _curve_once(self, o: dict, inst: dict) -> dict:
        _, img, _, box = self._locate_box(o, inst, "框位置")
        try:
            fx, fy, how = self._axes(o, img, box)
            pts = vision.curve_points(img, box, P(o, "曲线颜色"), num(P(o, "曲线颜色容差"), 40))
        except ValueError as e:
            raise ObjError(f"「{o['name']}」：{e}")
        if len(pts) < 3:
            self.save_fail(img, o["name"] + "_曲线", {"box_rect": box, "found": True})
            raise ObjError(f"「{o['name']}」里没找到曲线颜色 {P(o, '曲线颜色')} 的像素（检查曲线颜色和容差）")
        xs = [fx(px) for px, _ in pts]
        ys = [fy(py) for _, py in pts]
        order = sorted(range(len(xs)), key=xs.__getitem__)
        return {"x": [xs[i] for i in order], "y": [ys[i] for i in order], "how": how}

    # ------------------------------------------------------------ 康托图：每个像素的颜色换成数值

    def read_contour(self, o: dict, inst: dict) -> dict:
        """读康托图（填色）：X、Y 按坐标刻度或手动范围，颜色按色条（OCR 读色条刻度或手填范围）或预设色表换成 Z。
        返回 {"x": 每列 X, "y": 每行 Y, "z": h×w 数组（NaN 为无效像素）, "how": 说明, "valid": 有效像素比例}。"""
        return self._retry(f"读取康托图「{o['name']}」", o, inst, lambda: self._contour_once(o, inst))

    def _zrange(self, o: dict):
        lo, hi = num(P(o, "Z最小"), float("nan")), num(P(o, "Z最大"), float("nan"))
        if lo != lo or hi != hi:
            raise ObjError(f"「{o['name']}」没有填 Z最小、Z最大")
        if lo == hi:
            raise ObjError(f"「{o['name']}」的 Z最小 和 Z最大 一样")
        return lo, hi

    def _contour_once(self, o: dict, inst: dict) -> dict:
        """读取一次康托图：标定 X、Y 轴和颜色到 Z 值的映射，把图内像素还原成 Z 网格。"""
        _, img, _, box = self._locate_box(o, inst, "框位置")
        zlog = P(o, "Z轴类型") == "对数"
        cm = P(o, "色表") or "读取图中的色条"
        try:
            fx, fy, how = self._axes(o, img, box)
            if cm == "读取图中的色条":
                rc = self._tick_rect(o, box, "cb")
                if not rc:
                    raise ObjError(f"「{o['name']}」还没有框选色条")
                pos, colors, vert = vision.colorbar_samples(img, rc)
                if P(o, "色条刻度", "自动读取刻度") == "手动填写范围":
                    lo, hi = self._zrange(o)
                    low, high = (pos[-1], pos[0]) if vert else (pos[0], pos[-1])   # 竖放：下低上高；横放：左低右高
                    fz, _ = vision.fit_axis([(low, lo), (high, hi)], zlog)
                    zhow = "色条 + 手填 Z 范围"
                else:
                    rz = self._tick_rect(o, box, "zt")
                    if not rz:
                        raise ObjError(f"「{o['name']}」还没有框选色条的刻度数字")
                    tz = vision.axis_ticks(img, rz, "y" if vert else "x")
                    try:
                        fz, nz = vision.fit_axis(tz, zlog)
                    except ValueError as e:
                        raise ObjError(f"色条刻度：{e}（读到 {[v for _, v in tz]}）")
                    zhow = f"色条 {nz}"
                zs = [fz(p) for p in pos]
            else:
                lo, hi = self._zrange(o)
                colors = vision.preset_colors(cm)
                t = np.linspace(0, 1, len(colors))
                if zlog:
                    if lo <= 0 or hi <= 0:
                        raise ObjError(f"「{o['name']}」Z 轴是对数时，Z最小、Z最大 必须大于 0")
                    zs = 10 ** (math.log10(lo) + t * (math.log10(hi) - math.log10(lo)))
                else:
                    zs = lo + t * (hi - lo)
                zhow = f"{cm} 色表"
            Z = vision.contour_grid(img, box, colors, zs, num(P(o, "色表容差"), 30))
        except ValueError as e:
            raise ObjError(f"「{o['name']}」：{e}")
        valid = float((~np.isnan(Z)).mean())
        if valid < 0.05:
            self.save_fail(img, o["name"] + "_康托图", {"box_rect": box, "found": True})
            raise ObjError(f"「{o['name']}」里只有 {valid:.0%} 的像素对得上色表（检查色表、色条位置和色表容差）")
        bx, by = box[0], box[1]
        xs = [fx(bx + i) for i in range(Z.shape[1])]
        ys = [fy(by + j) for j in range(Z.shape[0])]
        return {"x": xs, "y": ys, "z": Z, "how": f"{how}；{zhow}；有效像素 {valid:.0%}", "valid": valid}

    # ------------------------------------------------------------ 谱图

    def graph_frame(self, o, inst, box_cache):
        handles = self._windows_for(self.page_of(o), inst)
        h = handles[0] if len(handles) == 1 else None
        wr = window.window_rect(h) if h else None
        c = box_cache.setdefault(o["id"], {})
        snapshot = self.menu_state.snapshot(h)
        if (h and not self.trace and snapshot[1] is None and not self.menu_state.opening
                and P(o, "标签识别方式") != "区域 OCR" and
                c.get("wr") == wr and c.get("hwnd") == h):
            self.check_target(inst, h)
            img, _ = self.grab(h)
            self.check_target(inst, h)
            self.menu_state.verify(h, snapshot)
            box = c["box"]
        else:
            hw, img, _, box = self._locate_box(o, inst, "框位置")
            c.update(wr=wr if hw==h else None, hwnd=hw, box=box)
        x, y, w, ht = box
        if tuple(box) != vision.clip(box, img.shape):
            raise ObjError("图形范围越界")
        self.verify_regions(img, box)
        return GraphFrame(img[y:y+ht, x:x+w].copy(), o, c)


class GraphFrame:
    def __init__(self, pixels, o, cache):
        self.pixels, self.cache = pixels, cache
        self.ratio = num(P(o, "变化像素比例"), 0)
        self.must_change = P(o, "必须先发生变化") == "是"
        if self.must_change and num(P(o, "稳定时间(秒)"), 5) <= 0:
            raise ObjError("必须先发生变化时，稳定时间要大于 0")
        if not 0 <= self.ratio <= 1:
            raise ObjError("变化像素比例必须在 0 到 1 之间")
        h, w = pixels.shape[:2]
        mask = np.ones((h, w), dtype=bool)
        for r in P(o, "排除区域", []):
            x0, y0 = round(w*r["x"]), round(h*r["y"])
            x1, y1 = round(w*(r["x"]+r["w"])), round(h*(r["y"]+r["h"]))
            mask[max(0,y0):y1, max(0,x0):x1] = False
        if not mask.any():
            raise ObjError("排除区域覆盖了整个绘图区")
        self.mask = mask


def frames_differ(a, b):
    if a is None or b is None:
        return True
    if not isinstance(b, GraphFrame):
        return not np.array_equal(a, b)
    if a.pixels.shape != b.pixels.shape:
        return True
    changed = np.any(a.pixels != b.pixels, axis=2) & b.mask
    if changed.sum() / b.mask.sum() > b.ratio:
        b.cache["changed"] = True
        return True
    return b.must_change and not b.cache.get("changed", False)
