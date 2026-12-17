"""Bounded read-only capture of one Windows instrument and its transient windows."""
import hashlib
import json
import time
from calibration import nonempty, require


def verified_frame(w, stamp):
    from velo import capture, window
    import win32gui
    for retry in (0, .07, .14):
        if retry:
            time.sleep(retry)
        window.verify_owner(w.hwnd,w.pid,stamp)
        require(not w.hung and not w.minimized and win32gui.IsWindowVisible(w.hwnd),
                "目标窗口已隐藏或没有响应")
        img = capture.print_window(w.hwnd)
        window.verify_owner(w.hwnd,w.pid,stamp)
        require(window.info(w.hwnd)==w and win32gui.IsWindowVisible(w.hwnd),
                "取图期间窗口身份或位置发生变化")
        if (img is not None and img.size and img.max()>=10 and img.std()>=1
                and img.shape[:2]==(w.rect[3],w.rect[2])):
            return img
    raise ValueError("后台截图空白或大小不符，请提供原始窗口截图")


def panels(main):
    from velo import window
    import win32gui, win32process
    ids = {p["hwnd"] for p in window.popups(main) if p["cls"] not in
           ("SysShadow","tooltips_class32","Progman","WorkerW","Shell_TrayWnd")}
    # Native menus can have a hidden owner. Restrict these to a single app window on this thread.
    thread = win32process.GetWindowThreadProcessId(main.hwnd)
    if sum(1 for w in window.list_windows() if w.pid==main.pid)==1:
        def enum(h, _):
            try:
                if (win32gui.IsWindowVisible(h) and win32process.GetWindowThreadProcessId(h)==thread
                        and win32gui.GetClassName(h)=="#32768"):
                    ids.add(h)
            except win32gui.error:
                pass
            return True
        win32gui.EnumWindows(enum,None)
    return sorted(ids)


def survey(args):
    from velo import window
    import cv2,win32gui
    require(1 <= args.seconds <= 120 and .25<=args.interval<=20,"时长 1–120 秒，采样间隔 0.25–20 秒")
    match = nonempty(args.match).casefold()
    wins = [w for w in window.list_windows() if w.pid==args.pid and w.hwnd==args.hwnd
            and match in (w.process+" "+w.title).casefold()]
    require(len(wins)==1,"窗口与 PID、句柄或标题不符。请重新列出候选")
    base = wins[0]
    stamp = window.process_stamp(base.pid)
    args.output.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    seen = set()
    frames = []
    skipped = set()
    while time.monotonic()-start<args.seconds and len(frames)<80:
        window.verify_owner(base.hwnd,base.pid,stamp)
        main = window.info(base.hwnd)
        require(main.cls==base.cls and match in (main.process+" "+main.title).casefold(),
                "主窗口已变更，请用稳定的进程名或标题重新筛选")
        for hwnd in [main.hwnd,*panels(main)]:
            if len(frames)>=80:
                break
            try:
                w = window.info(hwnd)
                require(w.pid==base.pid,"窗口归属变化")
                img = verified_frame(w,stamp)
                require(window.info(main.hwnd)==main,"主窗口在取图时移动")
                if hwnd!=main.hwnd:
                    require(hwnd in panels(main),"弹窗已关闭")
                origin = [w.rect[0]-main.rect[0], w.rect[1]-main.rect[1]]
                key = (w.cls,*origin,*img.shape,hashlib.sha256(img.tobytes()).digest())
                if key in seen:
                    continue
                seen.add(key)
                filename = f"frame-{len(frames)+1:03d}.png"
                ok,buf = cv2.imencode(".png",img)
                require(ok,"PNG 编码失败")
                with (args.output/filename).open("xb") as f:
                    f.write(buf.tobytes())
                frames.append({"image":filename,"ms":round((time.monotonic()-start)*1000),
                               "main":hwnd==main.hwnd,"class":w.cls,"origin":origin,"size":list(w.rect[2:])})
            except (LookupError,RuntimeError,ValueError,win32gui.error) as e:
                skipped.add(str(e))
        time.sleep(min(args.interval,max(0,args.seconds-(time.monotonic()-start))))
    report = dict(frames=frames,skipped=sorted(skipped),limit_reached=len(frames)>=80)
    with (args.output/"frames.json").open("x",encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    require(any(f["main"] for f in frames),"未能取得可信的主窗口图像")
    return report
