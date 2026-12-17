"""验证模拟器的滑块和同名 Apply 按钮。事件只发给测试实例，不移动系统鼠标。"""
import sys
import importlib
import tkinter as tk
from tkinter import ttk
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import win32con
import win32gui
from velo import capture, controls, inputq, objects, vision, window
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"virtual instruments/src"))


def all_widgets(obj):
    for cw in obj.winfo_children():
        yield cw
        yield from all_widgets(cw)
def open_app(name):
    module=importlib.import_module(name)
    root=tk.Tk()
    root.withdraw()
    ui=module.App(root)
    root.geometry('+12+12')
    root.deiconify()
    root.update()
    for w in all_widgets(root):
        if isinstance(w,ttk.Notebook):
            w.select(1)
    root.update()
    return root,ui

def exercise(root, w, name):
    hwnd=win32gui.GetAncestor(root.winfo_id(),win32con.GA_ROOT)
    bounds=window.window_rect(hwnd)
    x0,y0=w.winfo_rootx(),w.winfo_rooty()
    ox,oy=x0-bounds[0],y0-bounds[1]
    lo,hi=float(w["from"]),float(w["to"])
    left,cy=w.coords(lo)
    right,_=w.coords(hi)
    # 用测试控件的真实几何位置生成标定图，运行时只允许图像匹配。
    xs=[x for x in range(w.winfo_width()) if w.identify(x,cy)=="slider"]
    tw=len(xs)
    assert tw>0 and right>left
    box=(ox+left-tw//2,oy+cy-7,right-left+tw,14)
    def frame():
        root.update()
        return capture.print_window(hwnd)
    tpl=frame()[oy+cy-7:oy+cy+7,ox+xs[0]:ox+xs[-1]+1]
    inst=dict(id="sim",page=[dict(id="pg",props={})])
    o=dict(id="s",name=name,props=dict(所在页面="pg",数据类型="滑块",输入方式="拖动",
            滑块图_label=vision.encode_image(tpl),回读校验="是"))
    ctx=objects.Ctx(dict(instruments=[inst]))
    pos=[(0,0)]
    held=[False]
    def event(kind):
        w.event_generate(kind,x=pos[0][0]-x0,y=pos[0][1]-y0,state=256 if held[0] else 0)
        root.update()
    def move(point):
        pos[0]=point
        event("<Motion>")
    def send(mouse,**kwargs):
        down=mouse.u.mi.dwFlags==2
        event("<ButtonPress-1>" if down else "<ButtonRelease-1>")
        held[0]=down
    with ExitStack() as stack:
        def mock(module,key,**kwargs):
            return stack.enter_context(patch.object(module,key,**kwargs))
        mock(ctx,"goto_page")
        mock(ctx,"check_target")
        mock(ctx,"_locate_box",side_effect=lambda *a:(hwnd,frame(),bounds[:2],box))
        mock(capture,"grab_window",side_effect=lambda *a,**kw:(frame(),bounds,True))
        mock(inputq,"_ensure_front")
        mock(inputq.win32gui,"GetForegroundWindow",return_value=hwnd)
        mock(inputq.win32gui,"WindowFromPoint",return_value=hwnd)
        mock(inputq.win32api,"GetAsyncKeyState",return_value=0)
        mock(inputq.win32api,"SetCursorPos",side_effect=move)
        mock(inputq.win32api,"GetCursorPos",side_effect=lambda:pos[0])
        mock(inputq,"_send",side_effect=send)
        mock(inputq,"move_away",side_effect=lambda _:w.event_generate("<Leave>"))
        mock(inputq,"sleep",side_effect=lambda _:root.update())
        mock(inputq,"click",side_effect=AssertionError("unexpected click"))
        for ratio in (.83,.16,1,0,.5):
            ctx.write_input(o,inst,ratio)
            result=(w.get()-lo)/(hi-lo)
            print(name,w["variable"],ratio,round(result,5),flush=True)
            assert not held[0] and abs(result-ratio)<=1/(right-left)+1e-6

def check_apply(root, ui):
    hwnd=win32gui.GetAncestor(root.winfo_id(),win32con.GA_ROOT)
    bounds=window.window_rect(hwnd)
    def frame():
        root.update()
        return capture.print_window(hwnd)
    image=frame()
    def box(w):
        return w.winfo_rootx()-bounds[0],w.winfo_rooty()-bounds[1],w.winfo_width(),w.winfo_height()
    entry=next(w for w in all_widgets(root) if isinstance(w,ttk.Entry) and str(w["textvariable"])==str(ui.v_it))
    buttons=[w for w in all_widgets(root) if isinstance(w,ttk.Button) and w["text"]=="Apply"]
    assert len(buttons)==2
    apply=min(buttons,key=lambda w:abs(w.winfo_rooty()-entry.winfo_rooty()))
    x,y,w,h=box(apply)
    o=dict(id="time",name="Integration time",props=dict(所在页面="home",数据类型="数字",确认方式="按钮命令",
           确认按钮_label=vision.encode_image(image[y:y+h,x:x+w]),确认按钮_rects=dict(crop=dict(x=x,y=y,w=w,h=h))))
    page=dict(name="主页面",id="home",props=dict(特征图=vision.encode_image(image),特征图_label=vision.encode_image(image[:33,:260])))
    inst=dict(id="spectrometer",page=[page])
    ctx=objects.Ctx(dict(instruments=[inst]))
    pressed=[]
    def click(handle,cx,cy,*,before_commit=None):
        if not before_commit:
            assert handle==hwnd and not pressed
            return
        assert (cx,cy)==(x+bounds[0]+w//2,y+bounds[1]+h//2)
        apply.event_generate("<Enter>",x=w//2,y=h//2)
        root.update()
        before_commit()
        pressed.append(True)
        apply.invoke()
    def enter(handle,value):
        entry.delete(0,"end")
        entry.insert(0,value)
    with patch.object(ctx,"goto_page"), patch.object(ctx,"check_target"), \
         patch.object(ctx,"_locate_box",return_value=(hwnd,image,bounds[:2],box(entry))), \
         patch.object(capture,"grab_window",side_effect=lambda *a,**kw:(frame(),bounds,True)), \
         patch.object(inputq,"click",side_effect=click),patch.object(inputq,"keys") as keys, \
         patch.object(inputq,"type_text",side_effect=enter),patch.object(inputq,"move_away"):
        ctx.write_input(o,inst,125,verify=False)
        assert ui.it_ms==125 and len(pressed)==1 and keys.call_count==1
        print("spectrometer two Apply buttons, integration time",ui.it_ms,"OK")


if __name__=="__main__":
    for name in ["spectrometer","motion_stage","magnet","beam_profiler"]:
        root,ui=open_app(name)
        try:
            if name=="spectrometer":
                check_apply(root,ui)
                continue
            for w in all_widgets(root):
                if isinstance(w,(tk.Scale,ttk.Scale)):
                    exercise(root,w,name)
        finally:
            for task in root.tk.call('after','info'):
                root.after_cancel(task)
            root.destroy()
