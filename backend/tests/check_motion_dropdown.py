"""七查01：只驱动测试新建的 MotionPro Tk 实例，不操作桌面键鼠。"""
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
    sys.path.insert(0, str(HERE.parents[2] / 'virtual instruments/src'))
    from motion_stage import tk, ttk, init_dpi, App
    init_dpi()
    root = tk.Tk()
    if 'vista' in ttk.Style(root).theme_names():
        ttk.Style(root).theme_use('vista')
    app = App(root)
    app.step.set('0.1')
    def find(w):
        if isinstance(w, ttk.Combobox):
            yield w
        for c in w.winfo_children():
            yield from find(c)
    combo, = find(root)
    call = root.tk.call
    index = 0

    def poll():
        nonlocal index
        path = folder / f'{index}.in'
        if not path.exists():
            root.after(12, poll)
            return
        op, *args = json.loads(path.read_text())
        if op == 'exit':
            root.destroy()
            return
        if op == 'open':
            call('ttk::combobox::Post', str(combo))
        elif op in ('hover','choose','escape'):
            lb = call('ttk::combobox::PopdownWindow', str(combo)) + '.f.l'
            if op == 'escape':
                call('event','generate',lb,'<Escape>')
            else:
                x, y = args
                opts = ('-x',x-int(call('winfo','rootx',lb)),'-y',y-int(call('winfo','rooty',lb)))
                if op=='hover':
                    call('event','generate',lb,'<Motion>',*opts)
                else:
                    call('event','generate',lb,'<ButtonPress-1>',*opts)
                    call('event','generate',lb,'<ButtonRelease-1>',*opts)
        root.after(60, reply)

    def reply():
        nonlocal index
        data = [combo.winfo_rootx(), combo.winfo_rooty(), combo.winfo_width(), combo.winfo_height(), app.step.get()]
        temp = folder / 'temp'
        temp.write_text(json.dumps(data))
        temp.rename(folder / f'{index}.out')
        index += 1
        poll()
    root.after(220,poll)
    root.mainloop()


def exercise(child,folder):
    from velo.dpi import set_dpi_aware
    set_dpi_aware()
    from velo import window, inputq, objects, controls, capture, vision
    import win32gui,win32con
    seq = iter(range(100))
    def event(op,*args):
        k=next(seq)
        temp=folder/'msg'
        temp.write_text(json.dumps([op,*args]))
        temp.rename(folder/f'{k}.in')
        if op=='exit':
            return
        until=time.monotonic()+8
        while time.monotonic()<until and child.poll() is None:
            try:
                return json.loads((folder/f'{k}.out').read_text())
            except (FileNotFoundError,PermissionError):
                time.sleep(.015)
        raise RuntimeError(op)

    x,y,w,h,initial=event('get')
    main, = [p for p in window.process_windows(child.pid) if p.title.startswith('MotionPro')]
    root=main.hwnd
    pid,_,_,created=window.identity(root)
    inst=dict(id='stage',name='运动台',props={'窗口':dict(pid=pid,created=created)})
    # 只改变本次测试新建的 Tk UI 线程，检查真实的中英文布局来回切换。
    import win32api
    from velo import input_language
    tid=window.identity(root)[1]
    old=win32api.GetKeyboardLayout(tid)
    zh=next((v for v in win32api.GetKeyboardLayoutList() if v & 0x3ff==4),None)
    if zh and input_language.english_layout():
        try:
            input_language.request(root,zh)
            assert win32api.GetKeyboardLayout(tid)==zh
            session = objects.Ctx({})
            session.start_english(print, (root, inst))
            assert win32api.GetKeyboardLayout(tid)&0x3ff==9
            session.stop_english()
            assert win32api.GetKeyboardLayout(tid)==zh
            print('keyboard ZH -> EN -> ZH PASS')
        finally:
            input_language.request(root,old)
    trigger=(x+w-10,y+h//2)
    event('open')
    pop,=[p for p in window.popups(main) if p['title']=='popdown']
    hwnd=pop['hwnd']
    print('Tk',pop['rect'],hex(win32gui.GetWindowLong(hwnd,win32con.GWL_STYLE)&0xffffffff),inputq.popup_stamp(hwnd,root))
    assert inputq.popup_stamp(hwnd,root)
    frame=capture.print_window(hwnd)
    pw,ph=pop['rect'][2:]
    preview=vision.encode_image(frame[1:-1,1:-1])
    assert event('escape')[-1]==initial and not window.popups(main)
    box=(x+2,y+2,w-22,h-4)
    state=[]
    cursor=None
    def grab(target,activate=True,*,guard=False):
        assert window.info(target).pid==child.pid
        return capture.print_window(target),window.window_rect(target),target==root

    def move(point):
        nonlocal cursor
        cursor=point
        if point!=trigger:
            event('hover',*point)

    def send(*events):
        assert [a.u.mi.dwFlags for a in events]==[2,4]
        state.append(event('open') if cursor==trigger else event('choose',*cursor))

    def keys(target,key):
        assert target==root and key=='esc'
        state.append(event('escape'))

    with ExitStack() as stack:
        for o,k,f in [(inputq.win32api,'SetCursorPos',move),(inputq.win32api,'GetCursorPos',lambda:cursor),
                      (win32gui,'GetForegroundWindow',lambda:root),(inputq,'_send',send),
                      (inputq,'keys',keys),(capture,'grab_window',grab)]:
            stack.enter_context(patch.object(o,k,f))
        for val,separate in [('0.001',False),('10',True),('0.1',True),('999',False)]:
            state.clear()
            rule=dict(dx=-1,dy=h-1,w=pw-2,h=ph-2,refW=box[2],refH=box[3],separate=separate)
            if separate:
                rule.update(menuX=1,menuY=1,menuW=pw,menuH=ph)
            obj=dict(id='step',name='点动步长',props={'展开列表范围':rule,'列表预览图':preview})
            ctx=objects.Ctx({})
            ctx.bound_process(inst)
            try:
                controls.dropdown(ctx,obj,inst,root,trigger,val,box)
            except objects.ObjError as e:
                if val!='999' or '匹配到 0 项' not in str(e):
                    raise
            else:
                assert val!='999'
            assert not window.popups(main), '列表没有关闭'
            assert len(state)==2 and state[-1][-1]==('0.1' if val=='999' else val),state
            print(val,separate,state[-1][-1],'closed PASS')
    event('exit')
    assert child.wait(5)==0


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('请启用断言')
    if len(sys.argv) < 2:
        raise SystemExit("用法：python tests/check_motion_dropdown.py <带 Tk 的 Python 路径>")
    if sys.argv[1]=='--panel':
        panel(Path(sys.argv[2]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            proc=subprocess.Popen([sys.argv[1],'-B',str(HERE),'--panel',tmp])
            try:
                exercise(proc,Path(tmp))
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(5)
