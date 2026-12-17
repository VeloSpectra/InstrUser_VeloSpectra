"""M06 只读联调。项目 Python 运行，--tk 指定能启动 Tk 的 Python。
应用内注入控件事件，项目后端只枚举本次创建的 PID、截屏并识别，无桌面输入。
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))


def panel(folder):
    import ctypes
    import tkinter as tk
    from virtual_menu_lab import Panel
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    ui = Panel(root)
    steps = ["home", "popup", "alarm", "inline", "list", "applied"]
    def advance():
        if not steps:
            root.destroy()
            return
        step = steps[0]
        if step == "popup":
            ui.open_settings()
            ui.hover(ui.layers[0].rows[0])
        if step == "alarm":
            ui.alarm()
        if step == "inline":
            ui.reset()
            ui.separate.set(False)
            ui.open_settings()
            ui.hover(ui.layers[0].rows[0])
        if step == "list":
            ui.apply("Continuous")
            ui.open_list()
        if step == "applied":
            ui.apply("10")
        root.after(240, ready)

    def ready():
        (folder / steps[0]).touch()
        wait()

    def wait():
        if (folder / (steps[0] + ".done")).exists():
            steps.pop(0)
            advance()
        else:
            root.after(40, wait)
    root.after(150, advance)
    root.mainloop()


def inspect(proc, folder):
    from types import SimpleNamespace
    from velo.dpi import set_dpi_aware
    set_dpi_aware()
    from velo import window, capture, vision, inputq, menus, errwatch

    def wait(step):
        end = time.monotonic() + 15
        while not (folder / step).exists():
            if proc.poll() is not None or time.monotonic() > end:
                raise RuntimeError(f"M06 未就绪 {step}")
            time.sleep(.05)

    def done(step):
        (folder / (step + ".done")).touch()
        print("DONE", step, flush=True)

    def read(hwnd, expected):
        assert window.info(hwnd).pid == proc.pid
        frame = capture.print_window(hwnd)
        assert frame is not None and frame.std() > 5, (window.info(hwnd), None if frame is None else (frame.shape,frame.min(),frame.max(),frame.std()))
        texts = [t.strip() for t, _, confidence in vision.ocr_boxes(frame) if confidence > .60]
        for value in expected:
            assert value in texts, (value, texts)
        return texts

    wait("home")
    main, = [w for w in window.process_windows(proc.pid) if w.title.endswith("Virtual instrument M06")]
    root = main.hwnd
    read(root, ["Settings", "Gain", "1", "Single", "40", "0"])
    auxiliaries = inputq.visible_menus(root)
    done("home")
    wait("popup")
    panels = inputq.visible_menus(root)
    panels = {h:s for h,s in panels.items() if h not in auxiliaries}
    assert len(panels) == 2, panels
    words = [word for handle in panels for word in read(handle, [])]
    assert "Continuous" in words and "Error Log" in words, words
    state = menus.MenuState()
    # 人工登记已核对的菜单，仅测试后台报错识别，不模拟执行线程自动标定。
    state.references.update({h: (window.info(h).title, capture.print_window(h)) for h in panels})
    state.windows.update(panels)
    state.roots.update(dict.fromkeys(panels, root))
    ctx = SimpleNamespace(inst_hwnd=lambda _: root, menu_state=state, threshold=.8)
    watch = errwatch.ErrWatch(ctx)
    err = {"props": {"触发类型": "弹窗关键字", "关键字": "Error"}}
    from velo.objects import ObjError
    from unittest.mock import patch
    # 同一组窗口做对照。仅对照组关闭提示窗过滤，正式断言始终使用原始实现。
    indicator = window.input_indicator
    with patch.object(window, "input_indicator", return_value=False):
        aux = [p for p in window.popups(main) if indicator(p["hwnd"], p["cls"])]
        failures = 0
        if aux:
            for _ in range(2):
                try:
                    assert watch.check(err, {}) is None
                except ObjError as exc:
                    if str(exc) != "无法取得可信的弹窗后台截图":
                        raise
                    failures += 1
        print("CONTROL", [p["cls"] for p in aux], "failures", failures)
    for _ in range(2):
        assert watch.check(err, {}) is None
    print("PASS menu samples 2/2")
    done("popup")
    wait("alarm")
    result = watch.check(err, {})
    assert result and "5001" in result, result
    done("alarm")
    wait("inline")
    assert not inputq.visible_menus(root).keys() - auxiliaries.keys()
    read(root, ["Continuous", "Error Log"])
    done("inline")
    wait("list")
    read(root, ["10", "100"])
    done("list")
    wait("applied")
    read(root, ["10", "Continuous", "400", "2"])
    done("applied")
    assert proc.wait(5) == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tk", default=sys.executable)
    parser.add_argument("--panel", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.panel:
        panel(args.panel)
    else:
        with tempfile.TemporaryDirectory(prefix="velo_m06_") as folder:
            child = subprocess.Popen([args.tk, "-B", str(HERE), "--panel", folder])
            try:
                inspect(child, Path(folder))
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(5)
