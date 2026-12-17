"""有主页和一个分页面的模拟仪器，用来测试页面导航（跳转页面、返回主页）。

主页：大标题 MAIN PAGE，按钮 Settings（进入分页面，文字和分页面标题 SETTINGS 只差大小写）；分页面：大标题 SETTINGS，按钮 Back（回主页）。
每次切换页面写一行到 --log；当前页面各控件的屏幕位置写到 --geom。

python tests/fake_pages.py --geom g.json --log l.txt --page main
"""
import argparse
import ctypes
import json
import tkinter as tk

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

ap = argparse.ArgumentParser()
ap.add_argument("--geom")
ap.add_argument("--log")
ap.add_argument("--page", default="main")
a = ap.parse_args()

root = tk.Tk()
root.title("Fake Pages")
root.geometry("480x320+300+200")
F = ("Segoe UI", 12)
pages = {
    "main": tk.Frame(root, bg="#dfe9f5"),
    "sub": tk.Frame(root, bg="#f5ecd9"),
}
w = {}
w["main_title"] = tk.Label(pages["main"], text="MAIN PAGE", font=("Segoe UI", 22, "bold"), bg="#dfe9f5")
w["main_title"].place(x=40, y=30)
w["enter"] = tk.Button(pages["main"], text="Settings", font=F, width=10, command=lambda: show("sub"))
w["enter"].place(x=60, y=160)
w["sub_title"] = tk.Label(pages["sub"], text="SETTINGS", font=("Segoe UI", 22, "bold"), bg="#f5ecd9")
w["sub_title"].place(x=200, y=30)
w["back"] = tk.Button(pages["sub"], text="Back", font=F, width=8, command=lambda: show("main"))
w["back"].place(x=300, y=220)
tk.Label(pages["sub"], text="Exposure: 10 ms", font=F, bg="#f5ecd9").place(x=40, y=120)


def show(p, log=True):
    for k, f in pages.items():
        f.place_forget()
    pages[p].place(x=0, y=0, relwidth=1, relheight=1)
    if log and a.log:
        with open(a.log, "a") as fh:
            fh.write(p + "\n")
    root.after(300, dump)


def dump():
    if not a.geom:
        return
    g = {k: [v.winfo_rootx(), v.winfo_rooty(), v.winfo_width(), v.winfo_height()] for k, v in w.items() if v.winfo_ismapped()}
    json.dump(g, open(a.geom, "w"))


show(a.page, log=False)
root.mainloop()
