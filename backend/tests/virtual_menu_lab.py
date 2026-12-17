"""InstrUser_VeloSpectra GUI 验证仪器。只模拟本地控件，无硬件、邮件或网络访问。
python virtual_menu_lab.py          打开练习面板
python virtual_menu_lab.py --check  在本窗口内复核事件和计数后退出
"""
import argparse
import ctypes
import os
import sys
import tkinter as tk
from tkinter import ttk

NAVY, TEAL, PAPER, LINE = "#152d45", "#007d76", "#edf2f6", "#c9d6e0"
F = ("Microsoft YaHei UI", -15)
B = ("Microsoft YaHei UI", -15, "bold")
NUM = ("Consolas", -23, "bold")
TITLE = "InstrUser_VeloSpectra | Virtual instrument M06"


class Panel:
    def __init__(self, root, check=False):
        self.root, self.check = root, check
        root.title(TITLE)
        root.geometry("790x506+95+80")
        root.resizable(False,False)
        root.configure(bg=PAPER)
        self.layers = []
        self.error = None
        self.jobs = []
        self.mode = tk.StringVar(value="Single")
        self.gain = tk.IntVar(value=1)
        self.signal = tk.IntVar(value=40)
        self.count = tk.IntVar(value=0)
        self.separate = tk.BooleanVar(value=True)
        self.reorder = tk.BooleanVar()
        self.sticky = tk.BooleanVar()
        self.no_esc = tk.BooleanVar()
        self.status = tk.StringVar(value="Ready")
        self.history = tk.StringVar(value="尚未执行命令")
        self.label("M06    /    SPECTRUM MONITOR",0,0,790,58,NAVY,"white",("Segoe UI",-21,"bold"))
        self.label("SIMULATOR    •    PID "+str(os.getpid()),540,8,228,42,NAVY,"#99ede0",("Consolas",-15))
        self.frame(18,74,456,328)
        self.frame(490,74,282,328)
        self.label("仪器控制",36,85,180,30,font=B)
        self.label("故障与中断测试",506,85,230,30,font=B)
        self.button("Settings",self.open_settings,36,127,172,37)
        self.button("Reset",self.reset,350,127,104,37)
        self.label("Gain",36,179,143,35)
        self.button(self.gain,self.open_list,198,179,115,35)
        arrow = self.label("▼",283,182,26,26,TEAL,"white")
        arrow.configure(padx=0, anchor="center")
        arrow.bind("<Button-1>",lambda _:self.open_list())
        for i,(name,var) in enumerate((("Acquisition",self.mode),("Signal",self.signal),("Applied count",self.count))):
            self.label(name,36,225+i*50,160,38)
            self.label(var,198,225+i*50,255,38,"#eaf4f5",NAVY,NUM)
        for i,(label,v) in enumerate((("使用独立弹窗",self.separate),("鼠标移入时交换 10 / 100",self.reorder),
                                       ("选中后菜单保持展开",self.sticky),("忽略 Esc",self.no_esc))):
            tk.Checkbutton(root,text=label,variable=v,anchor="w",font=F,bg="white",activebackground="white",
                           command=self.close).place(x=505,y=125+i*34,width=256,height=30)
        self.button("2 秒后弹出 Error 5001",self.arm,510,273,242,38)
        self.button("收起所有菜单",self.close,510,323,242,38)
        self.label(self.status,18,420,754,34,NAVY,"#aff3e9",("Consolas",-16))
        self.label(self.history,18,454,754,34,"white",NAVY,F)
        root.bind_all("<Escape>", self.escape)

    def frame(self,x,y,w,h):
        tk.Frame(self.root,bg="white",highlightbackground=LINE,highlightthickness=1).place(x=x,y=y,width=w,height=h)

    def label(self,text,x,y,w,h,bg="white",fg=NAVY,font=F):
        opt={"textvariable":text} if isinstance(text,tk.Variable) else {"text":text}
        widget=tk.Label(self.root,**opt,bg=bg,fg=fg,font=font,padx=12,anchor="w")
        widget.place(x=x,y=y,width=w,height=h)
        return widget

    def button(self,text,fn,x,y,w,h):
        opt={"textvariable":text} if isinstance(text,tk.Variable) else {"text":text}
        button=tk.Button(self.root,**opt,command=fn,font=B,bg=TEAL,fg="white",activebackground=TEAL,
                         activeforeground="white",bd=0,relief="flat",cursor="hand2")
        button.place(x=x,y=y,width=w,height=h)
        return button

    def close(self,keep=0):
        while len(self.layers)>keep:
            self.layers.pop().destroy()

    def escape(self,event=None):
        if not self.no_esc.get():
            self.close(max(0,len(self.layers)-1))
        return "break"

    def show(self,x,y,items,level=0):
        self.close(level)
        w,h=187,36*len(items)+4
        if self.separate.get():
            panel=tk.Toplevel(self.root)
            panel.overrideredirect(True)
            panel.title('M06 menu')
            panel.geometry(f"{w}x{h}+{self.root.winfo_rootx()+x}+{self.root.winfo_rooty()+y}")
        else:
            panel=tk.Frame(self.root)
            panel.place(x=x,y=y,width=w,height=h)
        panel.configure(bg=NAVY)
        self.layers.append(panel)
        panel.rows=[]
        for i,name in enumerate(items):
            row=tk.Label(panel,text=name,font=("Segoe UI",-16),anchor="w",padx=12,bg="white",fg=NAVY)
            row.place(x=2,y=i*36+2,width=w-4,height=36)
            row.bind("<Enter>",lambda _,r=row:self.hover(r))
            row.bind("<Leave>",lambda _,r=row:r.configure(bg="white",fg=NAVY))
            row.bind("<ButtonRelease-1>",lambda _,r=row:self.apply(r.cget("text")))
            panel.rows.append(row)
        panel.lift()
        if self.separate.get():
            panel.focus_set()

    def open_settings(self):
        self.list_open=False
        self.show(36,166,["Acquisition   >","Error Log","Cancel"])

    def open_list(self):
        self.list_open=True
        self.swapped=False
        self.show(198,215,["1","10","100"])

    def hover(self,row):
        row.configure(bg=NAVY,fg="white")
        text=row.cget("text")
        if text=="Acquisition   >":
            self.show(223,166,["Single","Continuous"],1)
        elif self.list_open and text in ("10","100") and self.reorder.get() and not self.swapped:
            self.swapped=True
            rows=self.layers[0].rows
            rows[1].configure(text="100")
            rows[2].configure(text="10")
        elif row.master is self.layers[0]:
            self.close(1)

    def apply(self,name):
        if name=="Acquisition   >":
            return
        if name in ("Error Log","Cancel"):
            self.status.set("History only" if name=="Error Log" else "Ready")
            self.close()
            return
        if name in ("Single","Continuous"):
            self.mode.set(name)
        else:
            self.gain.set(int(name))
        self.count.set(self.count.get()+1)
        self.signal.set(self.gain.get()*40)
        self.history.set(f"已执行 {self.count.get()} 次    /    最后一次选择 {name}")
        self.status.set("Applied")
        if not self.sticky.get():
            self.close()

    def alarm(self):
        if self.error and self.error.winfo_exists():
            return
        d=self.error=tk.Toplevel(self.root)
        d.title("Error 5001")
        d.transient(self.root)
        d.geometry(f"285x130+{self.root.winfo_rootx()+470}+{self.root.winfo_rooty()+150}")
        d.configure(bg="white")
        tk.Label(d,text="Error 5001",fg="#b63022",bg="white",font=("Segoe UI",-22,"bold")).pack(pady=14)
        ttk.Button(d,text="OK",command=d.destroy).pack()
        self.status.set("Alarm 5001")

    def arm(self):
        self.status.set("Alarm in 2 s")
        self.jobs.append(self.root.after(2000,self.alarm))

    def reset(self):
        self.close()
        for job in self.jobs:
            self.root.after_cancel(job)
        self.jobs.clear()
        if self.error and self.error.winfo_exists():
            self.error.destroy()
        self.mode.set("Single")
        self.gain.set(1)
        self.count.set(0)
        self.signal.set(40)
        self.status.set("Ready")
        self.history.set("尚未执行命令")
        self.sticky.set(False)
        self.no_esc.set(False)
        self.reorder.set(False)

    def selftest(self):
        for detached in (True,False):
            self.reset()
            self.separate.set(detached)
            self.open_settings()
            self.root.update_idletasks()
            self.layers[0].rows[0].event_generate("<Enter>")
            self.root.update_idletasks()
            self.layers[1].rows[1].event_generate("<ButtonRelease-1>")
            assert self.mode.get()=="Continuous" and self.count.get()==1 and not self.layers
            self.open_list()
            self.root.update_idletasks()
            self.layers[0].rows[1].event_generate("<ButtonRelease-1>")
            assert self.signal.get()==400 and self.count.get()==2
            self.reorder.set(True)
            self.sticky.set(True)
            self.open_list()
            self.root.update_idletasks()
            row=self.layers[0].rows[1]
            row.event_generate("<Enter>")
            row.event_generate("<ButtonRelease-1>")
            assert self.signal.get()==4000 and self.count.get()==3 and self.layers
            self.no_esc.set(True)
            self.escape()
            assert self.layers
            self.no_esc.set(False)
            self.escape()
            assert not self.layers
            self.open_settings()
            self.apply("Error Log")
            assert self.count.get()==3 and self.status.get()=="History only"
            self.alarm()
            assert self.error.title()=="Error 5001"
            print("PASS", "popup" if detached else "inline", "mode, gain, reorder, sticky, esc, log, error")
        self.reset()


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check",action="store_true")
    args=ap.parse_args()
    if sys.platform=="win32":
        ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    app=Panel(root,args.check)
    if args.check:
        try:
            root.update_idletasks()
            app.selftest()
        finally:
            root.destroy()
    else:
        root.mainloop()