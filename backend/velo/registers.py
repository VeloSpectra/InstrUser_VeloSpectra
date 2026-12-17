# SPDX-License-Identifier: GPL-3.0-only
"""寄存器的类型校验和运行值存储。工程保存定义，运行值按工程及对象隔离。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from .objects import numeric_input

MODES = ("每次运行流程初始化", "启动程序时初始化", "首次运行流程初始化", "首次创建对象初始化")
LIMIT = 100000


def _number(raw):
    text = str(raw).strip().replace(",", ".")
    if not numeric_input(text):
        raise ValueError("需要有效的有限数值")
    return float(text)


def _grid(raw, table):
    if isinstance(raw, str):
        if raw.lstrip().startswith("["):
            raw = json.loads(raw, parse_float=str)
        elif table:
            raw = [line.split("\t") for line in raw.splitlines()]
        else:
            raw = raw.split()
    if not isinstance(raw, list) or len(raw) > LIMIT:
        raise ValueError("请检查数组格式或长度")
    if not table:
        return [_number(x) for x in raw]
    if raw and (not isinstance(raw[0], list) or not raw[0] or len(raw)*len(raw[0]) > LIMIT
                or any(not isinstance(row, list) or len(row) != len(raw[0]) for row in raw)):
        raise ValueError("表格必须为矩形且不超过 100000 格")
    return [[_number(x) for x in row] for row in raw]


def convert(r, raw):
    """在提交写入之前完成校验。无类型旧工程沿用原先的自动推断。"""
    p = r.get("props") or {}
    kind = p.get("数据类型")
    try:
        if not kind:
            if not isinstance(raw, str):
                return raw
            text = raw.strip()
            if re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", text):
                return _number(text)
            return text
        if kind == "数值":
            return float(raw) if isinstance(raw, bool) else _number(raw)
        if kind == "文本":
            if isinstance(raw, (list, dict)) or raw is None:
                raise ValueError("需要单个文本值")
            return str(raw)
        if kind == "布尔":
            x = str(raw).strip().casefold()
            if x in ("1", "1.0", "true", "开启", "开", "是"):
                return True
            if x in ("0", "0.0", "false", "关闭", "关", "否"):
                return False
            raise ValueError("布尔值只能是开启或关闭")
        if kind in ("数值数组", "数值表格"):
            table = kind == "数值表格"
            value = _grid(raw, table)
            if table and not p["初始值"] and value and p.get("列数") and len(value[0]) != int(p["列数"]):
                raise ValueError("数据列数与初始空表不一致")
            if p.get("尺寸模式") == "固定尺寸":
                initial = _grid(p["初始值"], table)
                if not initial or len(value) != len(initial) or (table and len(value[0]) != len(initial[0])):
                    raise ValueError("写入尺寸与固定尺寸不一致")
            return value
        raise ValueError("不支持的数据类型")
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        raise ValueError(f"寄存器「{r.get('name')}」{exc}") from exc


# 框图中的行、列和元素位置从 1 开始，数据入口的顺序不随固定值切换。
READ = {"数值数组": ("元素", "长度"), "数值表格": ("单元格", "整行", "整列", "行数", "列数")}
WRITE = {"数值数组": ("元素", "追加元素"), "数值表格": ("单元格", "整行", "追加行")}
AXES = {"元素": ("index",), "单元格": ("row", "column"), "整行": ("row",), "整列": ("column",)}
LABEL = {"index": "索引", "row": "行号", "column": "列号"}


def value_kind(kind, access):
    if access == "整体":
        return kind
    return "数值数组" if access in ("整行", "整列", "追加行") else "数值"


def inputs(write, d):
    slots = (["" if d.get("src") == "固定值" else "值"] if write else [])
    for key in AXES.get(d.get("access"), ()):
        slots.append(LABEL[key] if d.get(key + "Src") == "数据输入" else "")
    while slots and not slots[-1]:
        slots.pop()
    return slots


def position(raw, key, size=None):
    label = LABEL[key]
    try:
        number = _number(raw)
    except ValueError:
        raise ValueError(f"{label}需要从 1 开始的正整数") from None
    if not number.is_integer() or not 1 <= number <= LIMIT:
        raise ValueError(f"{label}须为 1 至 {LIMIT} 的整数")
    if size is not None and number > size:
        dimension = {"index": "长度", "row": "行数", "column": "列数"}[key]
        raise ValueError(f"{label} {int(number)} 越界，当前{dimension}为 {size}")
    return int(number) - 1


def width(r, value):
    if value:
        return len(value[0])
    p = r["props"]
    initial = p.get("初始值")
    if isinstance(initial, str):
        initial = _grid(initial, True)
    return len(initial[0]) if initial else int(p.get("列数") or 0)


def coordinates(r, value, access, indices):
    return [position(indices[key], key, width(r, value) if key == "column" else len(value))
            for key in AXES.get(access, ())]


def read_part(r, value, access, indices):
    if access == "整体":
        return value
    if access in ("长度", "行数"):
        return len(value)
    if access == "列数":
        return width(r, value)
    pos = coordinates(r, value, access, indices)
    if access == "单元格":
        return value[pos[0]][pos[1]]
    if access == "整列":
        return [row[pos[0]] for row in value]
    if access in ("元素", "整行"):
        return value[pos[0]]
    raise ValueError("无效的寄存器读取方式")


def part_value(access, raw, columns=0):
    if access not in ("整行", "追加行"):
        return _number(raw)
    row = _grid(raw, False)
    if not row or columns and len(row) != columns:
        raise ValueError(f"写入行需要 {columns} 列，实际 {len(row)} 列" if columns else "不能写入空行")
    return row


def check_access(r, initial, d, write):
    """静态检查读写寄存器框的访问方式、下标来源和固定值是否与寄存器类型相符。"""
    p = r.get("props") or {}
    access = d.get("access", "整体")
    if write and d.get("src", "连入的值") not in ("固定值", "连入的值"):
        raise ValueError("寄存器值来源无效")
    if access == "整体":
        if write and d.get("src") == "固定值":
            convert(r, d.get("value", ""))
        return
    kind = p.get("数据类型")
    if access not in (WRITE if write else READ).get(kind, ()):
        raise ValueError(f"「{kind}」不支持「{access}」，请重新选择操作")
    fixed = p.get("尺寸模式") == "固定尺寸"
    if fixed and access.startswith("追加"):
        raise ValueError("固定尺寸寄存器不允许追加")
    # 动态尺寸在执行前可能被其他框改变，静态校验只使用确定的边界。
    cols = width(r, initial) if kind == "数值表格" and (fixed or not initial) else 0
    for key in AXES.get(access, ()):
        source = d.get(key + "Src", "固定值")
        if source == "固定值":
            size = (cols or None) if key == "column" else (len(initial) if fixed else None)
            position(d.get(key), key, size)
        elif source != "数据输入":
            raise ValueError(f"{LABEL[key]}来源无效")
    if write and d.get("src") == "固定值":
        part_value(access, d.get("value"), cols)


def write_part(r, old, access, indices, raw):
    """仅复制要修改的容器。既有读框快照和持久化前的旧值保持不变。"""
    p = r["props"]
    if access not in WRITE.get(p.get("数据类型"), ()):
        raise ValueError("无效的寄存器写入方式")
    cols = width(r, old) if p["数据类型"] == "数值表格" else 0
    pos = coordinates(r, old, access, indices)
    item = part_value(access, raw, cols)
    if access.startswith("追加"):
        if p.get("尺寸模式") == "固定尺寸":
            raise ValueError("固定尺寸寄存器不允许追加")
        if (len(old) + 1) * (cols or (len(item) if isinstance(item, list) else 1)) > LIMIT:
            raise ValueError(f"追加后超过 {LIMIT} 个元素")
        return old + [item]
    result = old.copy()
    if access == "单元格":
        row, col = pos
        result[row] = old[row].copy()
        result[row][col] = item
    else:
        result[pos[0]] = item
    return result


def definitions(config):
    result, names = {}, set()
    for r in config.get("registers") or []:
        key, name = r.get("id"), str(r.get("name") or "").strip()
        if not key or key in result:
            raise ValueError("寄存器编号为空或重复")
        if not name or name in names:
            raise ValueError(f"寄存器名称为空或重复「{name}」")
        names.add(name)
        p = r.get("props") or {}
        if p.get("初始化方式", MODES[0]) not in MODES:
            raise ValueError(f"寄存器「{name}」初始化方式无效")
        initial = p.get("初始值", "0")
        if not p.get("数据类型") and not str(initial or "").strip():
            initial = 0.0
        result[key] = (r, convert(r, initial))
    return result


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                      separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def flow_signature(module):
    """计算流程结构的摘要，用来判断“首次运行流程初始化”的寄存器是否需要重置。坐标和样式不计入。"""
    # 忽略坐标、显示样式、连线拐点和导出时间。
    def edges(ports):
        result = {}
        for port, info in (ports or {}).items():
            links = [(str(c.get("node")), c.get("input"), c.get("output"))
                     for c in info.get("connections", [])]
            if links:
                # input_1 是流程入口。其余输入按连线顺序取第一个有效值，换序会改变执行结果。
                result[port] = links if port.startswith("input_") and port != "input_1" else sorted(links)
        return result
    def signature_data(node):
        # 仅更改模式显示名称不应导致“首次运行流程初始化”的寄存器重置。
        data = node.get("data")
        if data and "note" in data:
            data = {k: v for k, v in data.items() if k != "note"}
        if node.get("name") in ("reg_get", "reg_set") and data and data.get("errmon") == "errorFlow":
            # 新版自动补出的默认错误出口不改变旧流程的初始化判定。
            return {k: v for k, v in data.items() if k != "errmon"}
        key = {"wait": "mode", "monitor": "trig"}.get(node.get("name"))
        if key and data and data.get(key) == "满足条件":
            return {**data, key: "输出满足条件"}
        return data

    nodes = {key: (node.get("name"), signature_data(node), edges(node.get("inputs")), edges(node.get("outputs")))
             for key, node in module.get("data", {}).items()}
    return digest([module.get("step_interval_s", 1), nodes])


class RegisterStore:
    def __init__(self, path=None):
        self.path = path
        self.memory = {}
        self.lock = threading.RLock()
        self.active = {}
        self.project = None

    def _disk(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        db = sqlite3.connect(self.path, timeout=3)
        db.execute("CREATE TABLE IF NOT EXISTS registers(project TEXT, id TEXT, revision TEXT, "
                   "value TEXT, flows TEXT, PRIMARY KEY(project,id))")
        return db

    @staticmethod
    def _save(db, project, key, record):
        revision, value, flows = record
        db.execute("INSERT OR REPLACE INTO registers VALUES (?,?,?,?,?)",
                   (project, key, revision, json.dumps(value, allow_nan=False, ensure_ascii=False), json.dumps(flows)))

    def start(self, config, flow=None):
        """在首次使用工程时绑定。启动远程控制本身不算运行一次流程。"""
        with self.lock:
            specs = definitions(config)
            project = config.get("project_id") or ""
            sig = flow_signature(config["flow"]["drawflow"][flow]) if flow is not None else None
            records, values = {}, {}
            durable = self.path and project and any(
                (r.get("props") or {}).get("初始化方式") in MODES[2:] for r, _ in specs.values())

            def bind(db):
                prior = {}
                changed = False
                for key, (r, initial) in specs.items():
                    mode = MODES.index((r.get("props") or {}).get("初始化方式", MODES[0]))
                    revision = digest(r)
                    old = self.memory.get((project, key))
                    if db and mode >= 2:
                        row = db.execute("SELECT revision,value,flows FROM registers WHERE project=? AND id=?",
                                         (project, key)).fetchone()
                        old = (row[0], json.loads(row[1]), json.loads(row[2])) if row else None
                    prior[key] = (mode, revision, old)
                    if mode == 3 and (not old or old[0] != revision):
                        changed = True
                for key, (mode, revision, old) in prior.items():
                    initial = specs[key][1]
                    # 修改第四类寄存器会重置前三类，但不重置其他未改动的第四类。
                    event = 2 if changed else (0 if flow is not None else -1)
                    if (project, key) not in self.memory:
                        event = max(1, event)
                    if not old or old[0] != revision:
                        event = 3
                        value, flows = initial, {}
                    else:
                        value, flows = old[1], dict(old[2])
                    if flow is not None and flows.get(flow) != sig:
                        event = max(2, event)
                        flows[flow] = sig
                    values[key] = initial if event >= mode else value
                    record = (revision, values[key], flows)
                    records[project, key] = record
                    if db and mode >= 2 and old != record:
                        self._save(db, project, key, record)
            try:
                if durable:
                    with closing(self._disk()) as db, db:
                        db.execute("BEGIN IMMEDIATE")
                        bind(db)
                else:
                    bind(None)
            except (OSError, sqlite3.Error, ValueError) as exc:
                raise RuntimeError(f"寄存器状态加载失败：{exc}") from exc
            self.memory.update(records)
            self.project, self.active = project, specs
            return values

    def current(self, project, key, definition=None, revision=None):
        """只查询已绑定的值。查看设置不会初始化寄存器或改变当前工程。"""
        if definition is not None:
            revision = digest(definition)
        with self.lock:
            record = self.memory.get((project, key)) if project and key else None
            if record is None and project and key and revision and self.path and os.path.isfile(self.path):
                # 持久化寄存器可在重启后查看。不能调用 start 或填充 memory，
                # 否则可能改变“启动程序时初始化”的首次运行判定。
                uri = Path(self.path).absolute().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                    row = db.execute("SELECT value FROM registers WHERE project=? AND id=? AND revision=?",
                                     (project, key, revision)).fetchone()
                if row:
                    return {"available": True, "revision": revision, "value": json.loads(row[0])}
            available = bool(record and record[0] == revision)
            return {"available": available, "revision": revision,
                    "value": record[1] if available else None}

    def write(self, key, raw, access="整体", indices=None):
        with self.lock:
            r, _ = self.active[key]
            project = self.project
            rev, old, flows = self.memory[project, key]
            value = convert(r, raw) if access == "整体" else write_part(r, old, access, indices or {}, raw)
            record = (rev, value, flows)
            if self.path and project and (r.get("props") or {}).get("初始化方式") in MODES[2:]:
                try:
                    with closing(self._disk()) as db, db:
                        db.execute("BEGIN IMMEDIATE")
                        if not db.execute("SELECT 1 FROM registers WHERE project=? AND id=? AND revision=?",
                                          (project, key, rev)).fetchone():
                            raise ValueError("寄存器定义已发生变化")
                        self._save(db, project, key, record)
                except (OSError, sqlite3.Error) as exc:
                    raise ValueError(f"保存寄存器状态失败：{exc}") from exc
            self.memory[project, key] = record
            return value
