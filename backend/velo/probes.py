# SPDX-License-Identifier: GPL-3.0-only
"""End-point samples from data already evaluated by the execution thread."""
from __future__ import annotations

import math
import threading
import time


def preview(value):
    """Keep bounded, JSON-safe copies. Never retain a mutable register or a full large table."""
    if isinstance(value, list):
        rows = len(value)
        if rows and isinstance(value[0], list):
            cols = len(value[0])
            return {"value": [row[:8] for row in value[:6]], "shape": [rows, cols],
                    "truncated": rows > 6 or cols > 8}
        return {"value": value[:32], "shape": [rows], "truncated": rows > 32}
    if isinstance(value, str):
        return {"value": value[:512], "truncated": len(value) > 512}
    if isinstance(value, float) and not math.isfinite(value):
        return {"error": "非有限数值"}
    return {"value": value}


class ProbeTrace:
    """A separate latest-value map for each main run or mail invocation."""

    def __init__(self, config, flow):
        self.project = config.get("project_id")
        self.session = config.get("_probe_session")
        self.flow = flow
        self.points = {}
        self.wires = {}
        self.lock = threading.Lock()

    def record(self, node, port, value=None, *, error=None, wire=None):
        key = (str(node), port)
        sample = {"error": str(error)[:512]} if error is not None else preview(value)
        with self.lock:
            self.points[key] = {**sample, "node": key[0], "port": port,
                                "time": time.time_ns() // 1_000_000,
                                "count": self.points.get(key, {}).get("count", 0) + 1}
            if wire:
                edge = (*wire, *key)
                self.wires[edge] = {**self.points[key], "source": wire[0], "output": wire[1],
                                    "count": self.wires.get(edge, {}).get("count", 0) + 1}

    def snapshot(self):
        with self.lock:
            return {"project": self.project, "session": self.session, "flow": self.flow,
                    "points": list(self.points.values()), "wires": list(self.wires.values())}
