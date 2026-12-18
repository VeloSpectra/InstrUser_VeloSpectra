# SPDX-License-Identifier: GPL-3.0-only
"""InstrUser_VeloSpectra 入口。

双击 InstrUser_VeloSpectra.exe：在独立窗口（Edge WebView2）里打开界面，关闭窗口即退出。
开发时：  .venv\\Scripts\\python main.py --token dev --no-browser   （只起后台，用浏览器打开 http://127.0.0.1:8765/?token=dev）
          .venv\\Scripts\\python main.py --browser                  （用系统浏览器打开界面，旧方式）
"""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time

from velo.dpi import set_dpi_aware
from velo.product import APP_NAME, TITLE, LEGACY_TITLE, VERSION
from velo import i18n


TITLE_EN = f"{APP_NAME} {VERSION} · Instrument Automation"


def window_title():
    return i18n.select(TITLE, TITLE_EN)

DPI_MODE = set_dpi_aware()  # 必须最先执行

FROZEN = getattr(sys, "frozen", False)
EXE_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))



def data_dir() -> str:
    """日志放在 EXE 旁边的 logs\\；装在 Program Files 等不可写的位置时改放 %LOCALAPPDATA%\\InstrUser_VeloSpectra\\logs。"""
    d = os.path.join(EXE_DIR, "logs")
    try:
        os.makedirs(d, exist_ok=True)
        t = os.path.join(d, ".w")
        open(t, "w").close()
        os.remove(t)
        return d
    except OSError:
        d = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "InstrUser_VeloSpectra", "logs")
        os.makedirs(d, exist_ok=True)
        return d


LOG_DIR = data_dir()
if sys.stdout is None or sys.stderr is None:   # 无控制台（窗口程序）：输出写到日志文件
    _f = open(os.path.join(LOG_DIR, "console.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _f
    sys.stderr = sys.stderr or _f

import uvicorn  # noqa: E402

from velo import vision  # noqa: E402
from velo.server import create_app  # noqa: E402

user32 = ctypes.windll.user32
MB_OKCANCEL, MB_ICONWARNING, MB_ICONINFO, MB_TOPMOST, IDOK = 0x1, 0x30, 0x40, 0x40000, 1


def msgbox(text: str, flags: int = MB_ICONINFO, owner: int = 0) -> int:
    return user32.MessageBoxW(owner, text, APP_NAME, flags | MB_TOPMOST)


def base_dir() -> str:
    # PyInstaller 打包后资源在 sys._MEIPASS，源码运行时在本文件旁边
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def frontend_dir() -> str | None:
    for d in (os.path.join(base_dir(), "frontend"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend")):
        if os.path.isfile(os.path.join(d, "index.html")):
            return os.path.abspath(d)
    return None


def pick_port(preferred: int) -> int:
    for p in (preferred, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("没有可用端口")


def open_browser(url: str) -> None:
    # 经 explorer.exe 转交，浏览器以普通用户权限打开（本程序可能以管理员身份运行）
    subprocess.Popen(["explorer.exe", url])


def single_instance() -> bool:
    """同一时间只运行一个（两个实例会抢急停热键）。已在运行时把它的窗口切到前台。"""
    # Use the same mutex as the previous release so Ctrl+Q always has a single owner.
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\VeloSpectra.App")
    if ctypes.windll.kernel32.GetLastError() != 183:   # ERROR_ALREADY_EXISTS
        return True
    h = 0
    for title in (TITLE, TITLE_EN, "InstrUser_VeloSpectra 1.3.0 · 仪器自动化配置",
                  "InstrUser_VeloSpectra 1.3_en · Instrument Automation", LEGACY_TITLE):
        h = user32.FindWindowW(None, title)
        if h:
            break
    if h:
        user32.ShowWindow(h, 9)
        user32.SetForegroundWindow(h)
    else:
        msgbox(i18n.select("InstrUser_VeloSpectra 或旧版 VeloSpectra 已经在运行。", "InstrUser_VeloSpectra or a previous version of VeloSpectra is already running."))
    return False


def main() -> None:
    """程序入口：解析参数，启动本机服务，再打开独立窗口或浏览器。窗口关闭后停止流程并退出。"""
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("--port", type=int, default=8765, help="首选端口，被占用时自动换一个")
    ap.add_argument("--token", help="固定令牌（开发用）；默认每次启动随机生成")
    ap.add_argument("--no-browser", action="store_true", help="只运行后台，不打开界面（开发用）")
    ap.add_argument("--browser", action="store_true", help="用系统浏览器打开界面，不用独立窗口")
    args = ap.parse_args()
    i18n.initialize()

    class LocalizedLog(logging.Formatter):
        def format(self, record):
            return i18n.display(super().format(record))

    handlers = [logging.FileHandler(os.path.join(LOG_DIR, "InstrUser_VeloSpectra.log"), encoding="utf-8")]
    if not FROZEN:
        handlers.append(logging.StreamHandler())
    for handler in handlers:
        handler.setFormatter(LocalizedLog("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)

    windowed = not (args.no_browser or args.browser)
    if windowed and not single_instance():
        return
    token = args.token or secrets.token_urlsafe(16)
    port = pick_port(args.port)
    static = frontend_dir()
    app = create_app(token, static, LOG_DIR)
    url = f"http://127.0.0.1:{port}/?token={token}"
    logging.info("DPI 模式：%s；前端目录：%s；日志：%s", DPI_MODE, static, LOG_DIR)
    logging.info("Local UI http://127.0.0.1:%s/", port)
    threading.Thread(target=vision.warm_up, daemon=True).start()  # 后台预加载 OCR 模型

    if not windowed:
        if args.browser:
            threading.Timer(1.0, open_browser, args=(url,)).start()
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
        return

    # ---- 独立窗口：后台在线程里跑，界面用 WebView2
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True, name="server").start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)

    engine = app.state.engine
    try:
        import webview
        win = webview.create_window(window_title(), url, width=1400, height=900, min_size=(900, 600), text_select=True)

        app.state.language_changed = lambda: win.set_title(window_title())

        def on_closing():
            running = engine.running
            text = ("流程正在运行。关闭窗口会停止流程并退出 InstrUser_VeloSpectra。\n\n确定关闭吗？" if running else
                    "关闭 InstrUser_VeloSpectra？\n\n没有保存的配置修改会丢失。")
            text = i18n.select(text, "A flow is running. Close this window and stop the flow?" if running
                               else "Exit InstrUser_VeloSpectra? Unsaved changes will be lost.")
            hwnd = user32.FindWindowW(None, window_title())
            if msgbox(text, MB_OKCANCEL | MB_ICONWARNING, hwnd) != IDOK:
                return False
            engine.remote_off(quiet=True)
            if running:
                engine.stop("关闭程序，流程已停止")
            return True

        win.events.closing += on_closing
        webview.start(private_mode=False, storage_path=os.path.join(LOG_DIR, "..", "webview"))
    except Exception as e:   # 没有 WebView2 运行库等：退回浏览器
        logging.exception("独立窗口打开失败")
        msgbox(i18n.select(f"无法打开程序窗口（{e}）。\n\n将改用浏览器打开界面。关闭本提示后，请不要关闭任务栏里的 InstrUser_VeloSpectra。\n"
               "如需独立窗口，请安装 Microsoft Edge WebView2 运行库。",
               f"Could not open the desktop window ({e}). Opening the app in your browser. "
               "Keep InstrUser_VeloSpectra running and install Microsoft Edge WebView2 for the desktop window."))
        open_browser(url)
        while True:
            time.sleep(3600)

    # 窗口关闭：停止流程、关后台、退出
    engine.remote_off(quiet=True)
    if engine.running:
        engine.stop("关闭程序，流程已停止")
        engine.thread.join(5)
    server.should_exit = True
    time.sleep(0.5)
    logging.info("程序退出")
    logging.shutdown()
    # 不用 os._exit：已加载的 .NET（WebView2 窗口）在进程退出通知里可能卡住，直接结束本进程
    ctypes.windll.kernel32.TerminateProcess(ctypes.windll.kernel32.GetCurrentProcess(), 0)


if __name__ == "__main__":
    main()
