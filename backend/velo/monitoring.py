# SPDX-License-Identifier: GPL-3.0-only
"""按运行实例隔离的监控调度器。后台只读，所有流程和仪器写操作由 engine 执行。"""
from __future__ import annotations

from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import count
import math
import threading
import time


# 一次生成器推进只执行底层读操作。配置的稳定间隔、重试等待和处理流程均不计入。
STEP_TIMEOUT = 5.0
HISTORY_LIMIT = 3000
_current = ContextVar("monitor_read", default=None)
_read_order = count()


def reading_time():
    # 各线程读写完成时取序号。Windows 的时钟刻度可能覆盖同一批读写。
    order = next(_read_order)
    now = time.time_ns()
    return order, time.strftime("%H:%M:%S", time.localtime(now // 10**9)) + f".{now // 10**6 % 1000:03d}"


def sampling():
    return _current.get() is not None


def check_sampling():
    current = _current.get()
    if current is not None:
        hub, job = current
        if hub.closed or job.expired or hub.clock() >= job.deadline:
            raise TimeoutError("本次后台采样已取消或超时")


@dataclass
class Job:
    reader: object
    interval: float
    due: float
    cycle: object = None
    busy: bool = False
    pending: bool = False
    closing: bool = False
    first: bool = True
    final: bool = False
    successor: Job | None = None
    failed: bool = False
    deadline: float = math.inf
    expired: bool = False
    snapshot: dict | None = None
    end_snapshot: dict | None = None


class MonitorHub:
    """调度线程只分发到期的采样步骤。每个监控器最多一个在途步骤或一个未处理事件。"""

    def __init__(self, count, regs):
        self.cv = threading.Condition()
        self.signal = threading.Event()
        self.jobs = {}
        self.regs = dict(regs)
        self.requests = deque()
        self.values = deque(maxlen=HISTORY_LIMIT)
        self.notices = {}
        self.closed = False
        self.paused = None
        self.elapsed_pause = 0.
        self.tasks = deque()
        self.running = {}
        self.workers = []
        self.limit = min(count, 16)
        for _ in range(min(4, count)):
            self._add_worker()
        self.scheduler = threading.Thread(target=self._schedule, name="monitor-schedule", daemon=True)
        self.scheduler.start()

    def _add_worker(self):
        thread = threading.Thread(target=self._work, name=f"monitor-read-{len(self.workers)}", daemon=True)
        self.workers.append(thread)
        thread.start()

    def clock(self):
        with self.cv:
            return (time.monotonic() if self.paused is None else self.paused) - self.elapsed_pause

    def pause(self, paused):
        with self.cv:
            if paused and self.paused is None:
                self.paused = time.monotonic()
            elif not paused and self.paused is not None:
                self.elapsed_pause += time.monotonic() - self.paused
                self.paused = None
            self.cv.notify_all()

    def write(self, key, value):
        with self.cv:
            self.regs[key] = value
            for job in self.jobs.values():
                if key in job.reader.registers and not job.busy and job.cycle is None and not job.pending:
                    job.due = self.clock()
            self.cv.notify_all()

    def _snapshot(self, reader):
        # 在调度锁内只复制本监控引用的寄存器，不访问仪器。
        return {key: self.regs[key] for key in reader.registers}

    def register_snapshot(self, ids):
        current = _current.get()
        if current is not None and current[0] is self:
            return current[1].snapshot
        with self.cv:
            return {key: self.regs[key] for key in ids}

    def activate(self, mid, reader, interval):
        """首轮立即提交。每个监控器串行读，避免快速重入时覆盖正在读取的结果。"""
        with self.cv:
            if self.closed:
                return
            job = Job(reader, interval, self.clock(), snapshot=self._snapshot(reader))
            previous = self.jobs.get(mid)
            merged = previous is not None and previous.successor is not None
            if previous is None:
                self.jobs[mid] = job
            else:
                # 上一区间尚未收口时只保留最新的待启动区间，防止短循环无限积压。
                previous.successor = job
            self.cv.notify_all()
            return merged

    def finish(self, ids):
        """只预约末轮，不覆盖首轮或在途读取，也不等待采样线程。"""
        with self.cv:
            for mid in ids:
                current = self.jobs.get(mid)
                if not current:
                    continue
                job = current.successor or current
                if job.closing:
                    continue
                job.closing = True
                job.end_snapshot = self._snapshot(job.reader)
                if job.expired:
                    self._retire(mid, job)
                elif not job.busy and job.cycle is None:
                    job.due = self.clock()
            self.cv.notify_all()

    def _retire(self, mid, job):
        if job.successor is None:
            del self.jobs[mid]
        else:
            self.jobs[mid] = job.successor
            self.jobs[mid].due = self.clock()
        self.cv.notify_all()

    def handled(self, mid, done):
        with self.cv:
            job = self.jobs.get(mid)
            if not job:
                return
            if done:
                del self.jobs[mid]
            elif job.final:
                self._retire(mid, job)
            else:
                job.pending = False
                now = self.clock()
                if job.reader.graph and not job.closing:
                    if job.due <= now:
                        job.due = now + job.interval
                else:
                    job.due = now
            self.cv.notify_all()

    def take(self):
        with self.cv:
            requests, self.requests = self.requests, deque()
            values, self.values = self.values, deque(maxlen=HISTORY_LIMIT)
            notices, self.notices = self.notices, {}
            self.signal.clear()
            return requests, values, notices

    def _report(self, mid, job, error):
        if job.failed != bool(error):
            job.failed = bool(error)
            self.notices[mid] = error
            self.signal.set()

    def _expire(self, mid, job, now):
        # 不终止原生调用。运行中的任务保持隔离，返回前不再给这个监控器派活。
        job.expired = self.running.get(mid) is job
        job.busy = job.expired
        if not job.expired:
            self.tasks.remove((mid, job))
            job.reader.monitor["graph"] = {}
        job.cycle = None
        job.deadline = math.inf
        job.due = now + job.interval
        self._report(mid, job, f"单次后台采样超过 {STEP_TIMEOUT:g} 秒，已丢弃本次结果")
        if job.closing:
            self._retire(mid, job)
        self.signal.set()

    def _schedule(self):
        """调度线程：把到期的监控采样任务放进队列，处理超时任务，必要时增加工作线程。"""
        with self.cv:
            while not self.closed:
                if self.paused is not None:
                    self.cv.wait()
                    continue
                now = self.clock()
                due = math.inf
                for mid, job in list(self.jobs.items()):
                    if job.pending:
                        continue
                    if job.busy and now >= job.deadline:
                        self._expire(mid, job, now)
                        if job.closing:
                            due = now
                            continue
                    if not job.busy and job.due <= now:
                        if job.cycle is None:
                            # 首轮在 activate 固定，末轮在 finish 固定；其余轮次在实际入队时固定。
                            job.final = job.closing and not job.first
                            if not job.first:
                                job.snapshot = job.end_snapshot if job.final else self._snapshot(job.reader)
                        job.busy = True
                        job.deadline = now + STEP_TIMEOUT
                        self.tasks.append((mid, job))
                    due = min(due, job.deadline if job.busy else job.due)
                if self.tasks:
                    # 正常复用四个线程。全部陷入慢调用时才扩容，避免第五个报警等到超时。
                    if len(self.running) == len(self.workers) < self.limit:
                        expand = self.tasks[0][1].deadline - STEP_TIMEOUT + .05
                        if now >= expand:
                            self._add_worker()
                        else:
                            due = min(due, expand)
                    self.cv.notify_all()
                self.cv.wait(None if due == math.inf else min(3600., max(0., due - now)))

    def _work(self):
        """工作线程：取出一个采样任务执行一步，提交读数。条件成立或出错时通知执行线程。"""
        while True:
            with self.cv:
                while not self.closed and (self.paused is not None or not self.tasks):
                    self.cv.wait()
                if self.closed:
                    return
                mid, job = self.tasks[0]
                if self.jobs.get(mid) is not job:
                    self.tasks.popleft()
                    continue
                if self.clock() >= job.deadline:
                    self._expire(mid, job, self.clock())
                    self.cv.notify_all()
                    continue
                self.tasks.popleft()
                if mid in self.running:
                    # 上轮同一监控器仍有超时的原生调用，禁止积累阻塞线程。
                    job.busy = False
                    self._report(mid, job, "上轮后台采样超时，等待底层读取返回")
                    if job.closing:
                        self._retire(mid, job)
                    else:
                        job.due = self.clock() + job.interval
                    self.cv.notify_all()
                    continue
                self.running[mid] = job
                job.deadline = self.clock() + STEP_TIMEOUT
                if job.cycle is None:
                    job.first = False
                    job.cycle = job.reader.sample(final=job.final)
                cycle = job.cycle
                self.cv.notify_all()
            delay = reason = None
            token = _current.set((self, job))
            try:
                check_sampling()
                delay = next(cycle)
            except StopIteration as completed:
                reason = completed.value
            except Exception as exc:
                reason = exc
            finally:
                _current.reset(token)
            with self.cv:
                self.cv.notify_all()
                now = self.clock()
                if self.jobs.get(mid) is job and not job.expired and now >= job.deadline:
                    # 调用恰好在调度线程被唤醒前返回，也不能采用迟到结果。
                    self._expire(mid, job, now)
                del self.running[mid]
                if self.closed:
                    return
                if self.jobs.get(mid) is not job:
                    continue
                job.busy = False
                job.deadline = math.inf
                if job.expired:
                    job.expired = False
                    job.reader.monitor["graph"] = {}
                    job.due = now + job.interval
                    continue
                # 一步内完成的每次读取独立提交。下一条件或下一轮不能覆盖之前的值。
                if job.reader.readings:
                    self.values.extend(job.reader.readings)
                    job.reader.readings.clear()
                if delay is not None:
                    job.due = now + delay
                    continue
                job.cycle = None
                job.due = now if job.closing else now + job.interval
                if not isinstance(reason, Exception):
                    self._report(mid, job, job.reader.error)
                if reason:
                    job.pending = True
                    self.requests.append((mid, reason))
                    self.signal.set()
                elif job.final:
                    self._retire(mid, job)

    def cancel(self):
        """同步封闭提交入口并清空待执行任务，停止按钮无需等待正在进行的原生调用。"""
        with self.cv:
            self.closed = True
            self.tasks.clear()
            self.jobs.clear()
            self.requests.clear()
            self.values.clear()
            self.notices.clear()
            self.cv.notify_all()
            self.signal.set()

    def finish_run(self):
        """与提交操作互斥，保留结束前已确认的事件，未返回的读取不阻塞退出。"""
        with self.cv:
            if self.requests:
                return False
            self.cancel()
            return True

    def close(self):
        self.cancel()
