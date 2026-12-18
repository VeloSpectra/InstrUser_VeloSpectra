"""Collect calibration images only from a new local instance of a known Tk simulator."""
import argparse
from english_spec import decode as decode_spec, message as english_message, display_report, language, ui
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk
import types

from calibration import require
from velospectra import load_backend


SOURCES = {
    "common":"4ad4ed64ec19262da3164b592174669dd289f94919ffb79046723b4552724b97",
    "spectrometer":"8338359a5a03b0d5ac81e45b158f075219b2781600c180dafb2405cac6649dfe",
    "magnet":"1ba3670946d62173de562f9f310114cf046b044610de9a5f3a0b2cade3e047a9"
}


def simulator(folder,name):
    # Only load the specific local demo revisions this adapter understands.
    path = folder/(name+".py")
    code = path.read_bytes()
    require(hashlib.sha256(code).hexdigest()==SOURCES[name],
            f"{path.name} 版本不匹配，请改用只读取图或先审阅模拟器并更新适配器")
    mod = types.ModuleType(name)
    mod.__file__ = str(path)
    sys.modules[name] = mod
    exec(compile(code,str(path),"exec"),mod.__dict__)
    return mod


def collect(args):
    load_backend(args.backend)
    from velo import window
    import win32gui as wg,win32process as wp,win32con as wc
    import cv2
    from survey import verified_frame
    # The original spectrometer template in both languages was captured in English.
    simulator(args.source,"common").LANGUAGE = "en-US" if args.app=="spectrometer" else args.lang
    driver = simulator(args.source,args.app)
    dest = args.output
    dest.mkdir(parents=True,exist_ok=False)
    random.seed(args.seed)
    root = tk.Tk()
    frames = {}
    pid = os.getpid()
    stamp = window.process_stamp(pid)

    def own(h):
        return wg.IsWindow(h) and wp.GetWindowThreadProcessId(h)[1]==pid

    def settle():
        for _ in range(10):
            root.update()
            time.sleep(.025)

    def save(h,name):
        require(own(h),"不是本次测试窗口")
        w = window.info(h)
        img = verified_frame(w,stamp)
        ok,encoded = cv2.imencode(".png",img)
        require(ok,"图像编码失败")
        with (dest/(name+".png")).open("xb") as f:
            f.write(encoded.tobytes())
        frames[name] = {"image":name+".png","class":w.cls,"size":list(w.rect[2:])}
        return w.rect

    def widgets(p):
        for w in p.winfo_children():
            if isinstance(w,(ttk.Combobox,ttk.Scale)):
                yield w
            elif not isinstance(w,(tk.Menu,tk.Toplevel)):
                yield from widgets(w)

    def controls(p,ref,name):
        found = []
        for i,w in enumerate(widgets(p)):
            item = {"class":w.winfo_class(),"rect":[w.winfo_rootx()-ref[0],w.winfo_rooty()-ref[1],
                                                   w.winfo_width(),w.winfo_height()]}
            found.append(item)
            if isinstance(w,ttk.Scale):
                item.update(low=float(w.cget("from")),high=float(w.cget("to")),position=w.get())
                continue
            item["options"] = list(w["values"])
            before = w.current()
            item["variants"] = []
            try:
                for row in [before]+[n for n in range(len(w["values"])) if n!=before]:
                    if row>=0:
                        w.current(row)
                    root.update()
                    w.tk.call("ttk::combobox::Post",str(w))
                    try:
                        settle()
                        dd = w.tk.call("ttk::combobox::PopdownWindow",str(w))
                        h = int(str(root.tk.call("wm","frame",dd)),0)
                        listing = name+"_combo"+str(i)
                        if row!=before:
                            listing += "_row"+str(row)
                        box = save(h,listing)
                        if row==before:
                            item.update(image=listing+".png",origin=[box[0]-ref[0],box[1]-ref[1]])
                        else:
                            item["variants"].append(listing+".png")
                    finally:
                        w.tk.call("ttk::combobox::Unpost",str(w))
                        root.update()
            finally:
                if before>=0:
                    w.current(before)
                root.update()
        frames[name]["controls"] = found

    class Gui(ctypes.Structure):
        _fields_ = [("size",wintypes.DWORD),("flags",wintypes.DWORD)] + [
            (x,wintypes.HWND) for x in ("active","focus","capture","owner","move","caret")
        ]+[("rect",wintypes.RECT)]

    def menu_snap(menu,name):
        errors = []
        def reader():
            try:
                time.sleep(.25)
                hs = []
                def inspect(h, _):
                    if own(h) and wg.GetClassName(h)=="#32768" and wg.IsWindowVisible(h):
                        hs.append(h)
                    return True
                wg.EnumWindows(inspect,None)
                require(len(hs)==1,"找不到唯一模拟菜单")
                save(hs[0],name)
            except Exception as exc:
                errors.append(exc)
            finally:
                g = Gui()
                g.size = ctypes.sizeof(g)
                if (ctypes.windll.user32.GetGUIThreadInfo(wp.GetWindowThreadProcessId(hwnd)[0],ctypes.byref(g))
                        and g.owner and own(g.owner)):
                    wg.PostMessage(g.owner,wc.WM_CANCELMODE,0,0)
        # Native Tk menus run their own message loop. Stop only this adapter if it hangs.
        timer = threading.Timer(8,lambda:os._exit(2))
        timer.daemon = True
        timer.start()
        try:
            worker = threading.Thread(target=reader,daemon=True)
            worker.start()
            menu.post(205,115)
            worker.join(2)
            require(not worker.is_alive(),"模拟菜单窗口未响应")
            if errors:
                raise errors[0]
            frames[name]["entries"] = [menu.entrycget(i,"label") for i in range(menu.index("end")+1)]
            root.update()
        finally:
            timer.cancel()

    try:
        ttk.Style(root).theme_use("winnative")
        app = driver.App(root)
        root.geometry("+36+39")
        root.update()
        spectra = args.app=="spectrometer"
        if spectra:
            app.finish_scan()
        settle()
        hwnd = wg.GetParent(root.winfo_id())
        name = "spectra" if spectra else "magnet"
        pos = save(hwnd,name)
        controls(root,pos,name)
        if spectra:
            bar = root.nametowidget(root["menu"])
            index = next(i for i in range(bar.index("end")+1) if bar.type(i)=="cascade"
                         and bar.entrycget(i,"label")=="Settings")
            setup = root.nametowidget(bar.entrycget(index,"menu"))
            modes = root.nametowidget(setup.entrycget(1,"menu"))
            menu_snap(setup,"setup")
            menu_snap(modes,"modes")
            require(setup.entrycget(0,"label")=="Device Settings...", "设置入口已变化")
            setup.invoke(0)
            root.update()
            dlg = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
            dlg.geometry("+212+188")
            settle()
            place = save(wg.GetParent(dlg.winfo_id()),"dialog")
            controls(dlg,place,"dialog")
            dlg.destroy()
            root.update()
        else:
            slider = next(w for w in widgets(root) if isinstance(w,ttk.Scale))
            for fraction in (.25,.75):
                lo,hi = float(slider.cget("from")),float(slider.cget("to"))
                slider.set(lo+(hi-lo)*fraction)
                settle()
                save(hwnd,"magnet_"+str(int(fraction*100)))
            app.pol.set("-")
            settle()
            save(hwnd,"magnet_reverse")
    finally:
        root.destroy()
    with (dest/"frames.json").open("x",encoding="utf-8") as f:
        json.dump(frames,f,ensure_ascii=False,indent=2)
    print(dest/"frames.json")
    if args.project:
        create_demo(args,dest,frames)


def create_demo(args,dest,frames):
    """Apply bundled calibrations only to this run of the specified known simulator."""
    asset = Path(__file__).resolve().parent.parent/"assets"/(args.app+(".en-US" if args.lang=="en-US" else "")+".json")
    spec = decode_spec(json.loads(asset.read_text(encoding="utf-8")))
    inst = spec["instruments"][0]
    expected = {"spectra":[1182,772],"dialog":[337,185],"magnet":[1202,812]}
    for page in inst["pages"]:
        key = Path(page["image"]).stem
        meta = frames[key]
        require(meta["size"]==expected[key],"模拟窗口尺寸改变，请先按当前图像重新标定")
        widgets = [w for w in meta["controls"] if w["class"]=="TCombobox"]
        if key=="magnet":
            scales=[w for w in meta["controls"] if w["class"]=="TScale"]
            require(len(scales)==1 and scales[0]["low"]==-1000 and scales[0]["high"]==1000
                    and scales[0]["rect"]==next(e["box"] for e in page["inputs"] if e["type"]=="滑块"),
                    "滑块行程或量程与标注不符，请重新框选")
        for entry in page["inputs"]:
            if entry.get("type")=="下拉":
                listing = entry["list"]
                matches = [w for w in widgets if w["options"]==listing["options"]]
                require(len(matches)==1,"模拟列表不匹配")
                w = matches[0]
                x,y,width,height = w["rect"]
                for r in (entry["box"],entry["trigger"]):
                    require(x<=r[0] and y<=r[1] and r[0]+r[2]<=x+width and r[1]+r[3]<=y+height,
                            "模拟下拉框已移位，需要重新标定")
                for prop in ("variants","origin","image"):
                    listing[prop]=w[prop]
    annotation = dest/"annotation.json"
    with annotation.open("x",encoding="utf-8") as f:
        json.dump(spec,f,ensure_ascii=False,indent=2)
    cmd = [sys.executable,"-B","-X","utf8",str(Path(__file__).with_name("velospectra.py")),
           "build",str(annotation),str(dest/"project.json"),"--backend",args.backend,"--read"]
    if args.app=="magnet":
        for step in (25,75,"reverse"):
            cmd.extend(["--test-frame","magHome",str(dest/f"magnet_{step}.png")])
    if args.app!="magnet":
        subprocess.run(cmd,check=True)
        return
    # Check positions and direction independently of text/template recognition.
    candidate=dest/"candidate.json"
    cmd[cmd.index(str(dest/"project.json"))]=str(candidate)
    result=subprocess.run(cmd,capture_output=True,encoding="utf-8")
    require(result.returncode==0, result.stderr.strip() or "标定生成失败")
    report=json.loads(result.stdout)
    reference=[(0,"Forward (+)"),(-500,"Forward (+)"),(500,"Forward (+)"),(500,"Reverse (−)")]
    if args.lang=="zh-CN":
        reference=[(0,"正向 (+)"),(-500,"正向 (+)"),(500,"正向 (+)"),(500,"反向 (−)")]
    frames=[report["offline"]]+[r["result"] for r in report["retests"]]
    require(len(frames)==len(reference),"磁场复测帧数量有误")
    for frame,(value,polarity) in zip(frames,reference):
        data=frame["values"]
        bounds=frame["scales"]["vs_fieldSet"]
        require(float(bounds["left"])==-1000 and float(bounds["right"])==1000,
                "磁场刻度端值与模拟器不符")
        require(abs(data["vs_fieldNow"]-value)<=5 and data["vs_polarityNow"]==polarity
                and data["vs_completion"]==100,"控制器回读与模拟器预设不符，请复查标定")
    target=dest/"project.json"
    require(not target.exists(),"目标工程已存在")
    candidate.rename(target)
    report["output"]=str(target)
    report["verified_states"]=len(frames)
    print(json.dumps(display_report(report),ensure_ascii=False,indent=2))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lang",choices=("zh-CN","en-US"),default=language(),
                   help=ui("选择模拟器模板语言，光谱仪标定使用原版英文窗口","Template language. The reference spectrometer uses its original English layout."))
    p.add_argument("app",choices=("spectrometer","magnet"))
    p.add_argument("--backend",required=True)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--project",action="store_true",help=ui("按已验证布局生成只读流程示例", "Generate a read-only example for a verified layout"))
    p.add_argument("--seed",type=int,default=71)
    try:
        collect(p.parse_args())
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(english_message(exc))
