"""五机长测截图离线回放。只计主页比对和控件定位，不计 Windows 截图、OCR 和仪器等待。"""
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from velo import capture, objects, window

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fivelab"


def image(name):
    raw = (FIXTURES / f"{name}.png").read_bytes()
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    assert frame is not None
    return frame


def run(repeats=3):
    cfg = json.loads((FIXTURES / "instruments.json").read_bytes())
    instruments = cfg["instruments"]
    frames = {i: image(d + "end") for i, d in enumerate("SBMCF", 1)}
    wins = [SimpleNamespace(hwnd=i, pid=100+i, hung=False, minimized=False) for i in frames]
    expected = {inst["id"]: i for inst, i in zip(instruments, frames)}
    binding, locating = [], []

    def windows(pid=None):
        return [w for w in wins if pid in (None, w.pid)]

    with patch.object(window, "process_windows", windows), patch.object(window, "verify_owner"), \
            patch.object(window, "verify_process"), patch.object(window, "process_stamp", float), \
            patch.object(objects.Ctx, "_background", staticmethod(lambda w: frames[w.hwnd])), \
            patch.object(objects.Ctx, "grab", lambda ctx, h: (frames[h], (0, 0))):
        for _ in range(repeats):
            ctx = objects.Ctx(cfg)
            for inst in instruments:
                ctx.require_instrument(inst)
            t = perf_counter()
            ctx.bind_homes(return_home=False)
            binding.append(perf_counter() - t)
            assert ctx._hwnd == expected and len(expected) == 5
            t, count = perf_counter(), 0
            for inst in instruments:
                for field, name in [("input", "输入框位置"), ("output", "框位置")]:
                    for obj in inst.get(field, []):
                        if not objects.P(obj, name + "_offset"):
                            continue
                        h, _, _, box = ctx._locate_box(obj, inst, name)
                        saved = objects.P(obj, name + "_rects")["box"]
                        assert h == expected[inst["id"]]
                        assert box == tuple(saved[k] for k in "xywh"), obj["name"]
                        count += 1
            locating.append(perf_counter() - t)
            assert count == 25
            print(f"5 台仪器 {binding[-1]:.4f} s，25 个控件 {locating[-1]:.4f} s")
    print(f"中位耗时 {median(binding):.4f} s / {median(locating):.4f} s")


def replay_cover():
    # 两张图来自不同时间，只验证遮挡、重定位、禁止操作，不推断被遮挡时刻的读数。
    ctx = objects.Ctx(json.loads((FIXTURES / "cover.json").read_bytes()))
    inst = ctx.cfg["instruments"][0]
    home = ctx.main_page(inst)
    assert not ctx._match_page(home, image("Berr"))
    clean = image("Bend")
    info = SimpleNamespace(hwnd=11, hung=False, minimized=False, rect=(0, 0, 1222, 832))
    with patch.object(ctx, "_windows_for", return_value=[11]), patch.object(ctx, "check_target"), \
            patch.object(window, "info", return_value=info), patch.object(window, "window_rect", return_value=info.rect), \
            patch.object(window.win32gui, "GetForegroundWindow", return_value=11), \
            patch.object(capture, "grab_window", side_effect=capture.Covered(info.rect, True)), \
            patch.object(capture, "print_window", return_value=clean) as background:
        h, img, _, box = ctx._locate_box(inst["output"][0], inst, "框位置")
        assert h == 11 and img is clean and box == (1032, 155, 114, 26)
        try:
            ctx.find_page(home, inst)
        except objects.ObjError as exc:
            assert "遮挡" in str(exc)
        else:
            raise AssertionError("遮挡时不应允许前台操作")
        background.assert_called_once()
        print("BeamView 原始标签遮挡、重新取图定位、拦截操作均通过")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("请启用断言")
    run()
    replay_cover()
