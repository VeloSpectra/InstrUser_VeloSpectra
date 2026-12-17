"""M06 下拉输入端到端回归。通过文件向本次启动的 Tk 模拟器投递控件事件。
不移动桌面鼠标，不向桌面或其他程序发送键盘和鼠标输入。
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))


def panel(folder):
    import ctypes
    import tkinter as tk
    from virtual_menu_lab import Panel
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    ui = Panel(root)
    index = 0

    def poll():
        nonlocal index
        request = folder / f"{index}.in"
        if not request.exists():
            root.after(10, poll)
            return
        try:
            op, *args = json.loads(request.read_text())
        except PermissionError:
            root.after(10, poll)
            return
        if op == "exit":
            root.destroy()
            return
        if op == "reset":
            ui.reset()
            ui.separate.set(args[0])
            ui.reorder.set(args[1] == "swap")
            ui.sticky.set(args[1] == "sticky")
            ui.no_esc.set(True)
        elif op == "open":
            ui.open_list()
        elif op in ("hover", "click"):
            row = ui.layers[0].rows[args[0]]
            row.event_generate("<Enter>" if op == "hover" else "<ButtonRelease-1>")
        else:
            raise AssertionError(op)
        root.after(60, reply)

    def reply():
        nonlocal index
        payload = [root.winfo_rootx(), root.winfo_rooty(), ui.gain.get(), ui.signal.get(),
                   ui.count.get(), len(ui.layers), getattr(ui, "swapped", False)]
        temp = folder / "reply"
        temp.write_text(json.dumps(payload))
        temp.rename(folder / f"{index}.out")
        index += 1
        poll()

    root.after(150, poll)
    root.mainloop()


def exercise(child, folder):
    from velo.dpi import set_dpi_aware
    set_dpi_aware()
    from velo import capture, controls, inputq, objects, vision, window
    import win32gui
    sequence = iter(range(1000))

    def event(op, *args):
        key = next(sequence)
        request = folder / "request"
        request.write_text(json.dumps([op, *args]))
        request.rename(folder / f"{key}.in")
        if op == "exit":
            return
        reply = folder / f"{key}.out"
        end = time.monotonic() + 8
        while child.poll() is None and time.monotonic() < end:
            try:
                return json.loads(reply.read_text())
            except (FileNotFoundError, PermissionError):
                time.sleep(.01)
        raise RuntimeError(f"M06 没有响应 {op}")

    x, y, *_ = event("reset", True, "")
    main, = [w for w in window.process_windows(child.pid) if w.title.endswith("Virtual instrument M06")]
    h = main.hwnd
    pid, _, _, created = window.identity(h)
    assert pid == child.pid
    inst = dict(id="m06", name="M06", props={"窗口": dict(pid=pid, created=created)})
    box, trigger = (x+198, y+179, 115, 35), (x+249, y+196)
    px, py = x+198, y+215
    event("reset", False, "")
    event("open")
    left, top = window.window_rect(h)[:2]
    preview = capture.print_window(h)[py-top:py-top+112, px-left:px-left+187].copy()
    assert preview.shape == (112, 187, 3)
    cursor = None
    state = []
    sent = []

    def row():
        assert px <= cursor[0] < px+187
        n = (cursor[1] - py - 2)//36
        assert 0 <= n < 3, cursor
        return n

    def move(point):
        nonlocal cursor, state
        cursor = point
        if point != trigger:
            state = event("hover", row())

    def send(*events):
        nonlocal state
        assert [ev.u.mi.dwFlags for ev in events] == [2, 4]
        sent.append(cursor)
        state = event("open") if cursor == trigger else event("click", row())

    def grab(target, activate=True, *, guard=False):
        assert window.info(target).pid == pid
        return capture.print_window(target), window.window_rect(target), target == h

    with ExitStack() as stack:
        for obj, attr, func in (
            (inputq.win32api, "SetCursorPos", move),
            (inputq.win32api, "GetCursorPos", lambda: cursor),
            (win32gui, "GetForegroundWindow", lambda: h),
            (inputq, "_send", send),
            (capture, "grab_window", grab),
        ):
            stack.enter_context(patch.object(obj, attr, func))
        for detached in (True, False):
            rule = dict(dx=0, dy=36, w=187, h=112, refW=115, refH=35, separate=detached)
            if detached:
                rule.update(menuX=0, menuY=0, menuW=187, menuH=112)
            for case in ("normal", "swap", "sticky"):
                state = event("reset", detached, case)
                sent.clear()
                obj = dict(id="gain", name="Gain", props={"展开列表范围":rule,
                           "列表预览图":vision.encode_image(preview)})
                ctx = objects.Ctx({})
                ctx.bound_process(inst)
                ctx._running = True
                try:
                    controls.dropdown(ctx, obj, inst, h, trigger, "10", box)
                except objects.ObjError as exc:
                    if case == "normal":
                        raise
                    assert ("鼠标移入后" if case == "swap" else "无法确认菜单已收起") in str(exc), exc
                    try:
                        ctx.require_action(inst)
                    except objects.ObjError:
                        pass
                    else:
                        raise AssertionError("残留列表未禁止后续输入")
                else:
                    assert case == "normal"
                    ctx.require_action(inst)
                assert len(sent) == (1 if case == "swap" else 2), sent
                expected = {"normal":[10,400,1,0,False], "swap":[1,40,0,1,True],
                            "sticky":[10,400,1,1,False]}
                assert state[2:] == expected[case], state
                print("popup" if detached else "inline", case, state[2:], "PASS", flush=True)
    event("exit")
    assert child.wait(5) == 0


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("回归测试必须启用断言")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tk", default=sys.executable)
    parser.add_argument("--panel", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.panel:
        panel(args.panel)
    else:
        with tempfile.TemporaryDirectory(prefix="velo_gain_") as path:
            child = subprocess.Popen([args.tk, "-B", str(HERE), "--panel", path])
            try:
                exercise(child, Path(path))
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(5)
