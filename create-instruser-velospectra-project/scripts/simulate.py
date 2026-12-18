"""Execute selected read-only diagrams against one or two isolated simulators."""
import argparse
from english_spec import decode as decode_spec, message as english_message, display_report, language, ui
from copy import deepcopy
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import random
import sys
import threading
import time
from unittest.mock import patch

from calibration import no_duplicates, require
from velospectra import load_backend

MODEL_KEYS={"spectrometer":("vs_peak","vs_intensity","vs_fwhm","vs_total"),
            "magnet":("vs_amp","vs_volts","vs_fieldNow","vs_polarityNow","vs_completion")}


def fingerprint(project):
    raw=json.dumps(project,sort_keys=True,separators=(",",":"),allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=no_duplicates)


def save(path,data):
    raw=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)
    with path.open("x",encoding="utf-8",newline="\n") as f:
        f.write(raw+"\n")


def launch(args,model,ready,shutdown,display):
    load_backend(args.backend)
    from simulator import simulator
    import tkinter as tk
    from tkinter import ttk
    # The original spectrometer template in both languages was captured in English.
    simulator(args.source,"common").LANGUAGE = "en-US" if model=="spectrometer" else args.lang
    driver=simulator(args.source,model)
    random.seed(71)
    root=tk.Tk()
    ttk.Style(root).theme_use("winnative")
    app=driver.App(root)
    root.geometry("+36+39" if model=="spectrometer" else "+95+64")
    if model=="spectrometer":
        def scan():
            # Never block the Tk message pump while PrintWindow is collecting a frame.
            lock=display.get_lock()
            if not lock.acquire(False):
                root.after(20,scan)
                return
            try:
                app.finish_scan()
                root.update_idletasks()
                display[:]=[float(app.res[k].get()) for k in ("peak_wl","peak_val","fwhm","total")]
            finally:
                lock.release()
            root.after(1250,scan)
        scan()
    else:
        app.B=app.target=args.current*driver.K_MT_PER_A
        # Only change the private simulator's unsubmitted controls.
        app.preset(getattr(args,"field_mt",0))
        app.pol.set("-" if getattr(args,"reverse",False) else "+")
    def watch():
        if shutdown.is_set() or not mp.parent_process().is_alive():
            root.destroy()
        else:
            root.after(150,watch)
    def announce():
        if model=="magnet":
            display[:]=[float(v.get().split()[0]) for v in (app.v_I,app.v_V)] + [
                float(app.v_slider.get()), int(app.pol.get()=="-"), float(app.prog["value"])]
        ready.send(os.getpid())
        ready.close()
    root.after(300,announce)
    root.after(400,watch)
    root.mainloop()


class InvalidDiagram(ValueError):
    def __init__(self,name,error):
        super().__init__(str(error))
        self.name=name


def validate(cfg,args):
    from velo import engine,data_ops
    models=["spectrometer","magnet"] if args.app=="joint" else [args.app]
    require(len(cfg["instruments"])==len(models),"工程仪器数量与模拟器模式不符")
    allowed={"start","end","loop","while","branch","wait","stop","break","monitor","monitor_end",
             "reg_get","reg_set","read_output","calc","const"} | set(data_ops.OPS)
    require(args.flow and len(set(args.flow))==len(args.flow),"请指定不重复的流程名")
    for name in args.flow:
        require(name!=engine.MAIL_FLOW and name in cfg["flow"]["drawflow"],"需要有效的普通流程名")
        module=cfg["flow"]["drawflow"][name]
        bad={n["name"] for n in module["data"].values()}-allowed
        require(not bad,f"只读验证不支持这些框图 {sorted(bad)}")
        for manual in (False,True):
            try:
                ctx,_,_=engine.Engine().preflight(cfg,name,manual=manual)
                require(not ctx.flow_warnings,f"先处理预检警告 {ctx.flow_warnings}")
            except (ValueError,RuntimeError) as e:
                raise InvalidDiagram(name,e) from e
    require(1<=args.timeout<=600,"每条流程的测试时限在 1 至 600 秒之间")
    require(-2<=args.current<=2,"初始模拟电流在 -2 至 2 A 之间")
    field = getattr(args,"field_mt",0)
    require(-1000<=field<=1000 and field%5==0, "模拟滑块需在 ±1000 mT 内且为 5 的倍数")
    require("magnet" in models or not (field or getattr(args,"reverse",False)), "磁场参数仅适用于磁场模拟器")
    return models


def test(args,project=None):
    load_backend(args.backend)
    from velo import engine,window,objects,inputq
    cfg=deepcopy(project) if project is not None else load(args.project)
    identity=fingerprint(cfg)
    from result_checks import assess
    checks=load(args.checks) if args.checks else {}
    if args.checks:
        require(isinstance(checks,dict) and set(checks)==set(args.flow),"检查文件与要执行的流程名需一一匹配")
        ids={o["id"] for inst in cfg["instruments"] for o in inst.get("output",[])}
        for rules in checks.values():
            require(isinstance(rules,list) and rules,"每条流程至少要有一个结果判据")
            for rule in rules:
                require(isinstance(rule,dict),"结果判据需要 JSON 对象")
                if "counts" in rule:
                    require(isinstance(rule["counts"],dict) and rule["counts"] and
                            set(rule["counts"])<=ids,"读取计数检查引用了未知输出")
    meta=dict(app=args.app,current=args.current,capture="Read-only background capture",project_sha256=identity,
              requested=args.flow,checks_sha256=fingerprint(checks) if checks else None)
    if args.app in ("magnet","joint"):
        meta.update(field_mt=getattr(args,"field_mt",0),reverse=getattr(args,"reverse",False))
    try:
        models=validate(cfg,args)
    except InvalidDiagram as e:
        return dict(meta,ok=False,results=[dict(flow=e.name,status="invalid",ok=False,error=str(e),
                    issues=[],events=[],comparisons=[],unchecked=[],assertions=[])])
    cfg.setdefault("settings",{})["english_input"]="否"
    ctx=mp.get_context("spawn")
    done=ctx.Event()
    children=[]
    active={}
    try:
        for model in models:
            receiver,sender=ctx.Pipe(duplex=False)
            display=ctx.Array("d",len(MODEL_KEYS[model]))
            child=ctx.Process(target=launch,args=(args,model,sender,done,display),daemon=True)
            child.start()
            children.append(child)
            sender.close()
            try:
                require(receiver.poll(20),model+" 未就绪，请检查 Tk 环境和源码")
                pid=receiver.recv()
            finally:
                receiver.close()
            require(pid==child.pid and child.is_alive() and pid not in active,"模拟器进程不匹配")
            active[pid]=(child,window.process_stamp(pid),model,display)
        real_windows=window.process_windows
        real_frame=objects.Ctx._background
        frames=threading.local()

        def own(pid=None):
            wins=[]
            for key,(process,stamp,_,_) in active.items():
                if pid in (None,key):
                    require(process.is_alive(),"模拟器已关闭")
                    window.verify_process(key,stamp)
                    wins.extend(real_windows(key))
            return wins

        def snapshot(w):
            require(w.pid in active,"拒绝读取非测试进程")
            process,stamp,model,display=active[w.pid]
            require(process.is_alive(),"模拟器已关闭")
            window.verify_owner(w.hwnd,w.pid,stamp)
            lock=display.get_lock()
            require(lock.acquire(timeout=3),"界面读数核对超时")
            try:
                img=real_frame(w)
                # Ground truth is used only for comparison, never to populate graph values.
                frames.model=model
                frames.values=dict(zip(MODEL_KEYS[model],display[:])) if img is not None else {}
                if "vs_polarityNow" in frames.values:
                    labels = ("Forward (+)", "Reverse (−)") if args.lang=="en-US" else ("正向 (+)", "反向 (−)")
                    frames.values["vs_polarityNow"] = labels[bool(frames.values["vs_polarityNow"])]
                return img
            finally:
                lock.release()

        def reject(*args,**kwargs):
            raise RuntimeError("只读验证禁止发送键鼠事件")

        class AuditedEngine(engine.Engine):
            def __init__(self):
                super().__init__()
                self.comparisons=[]
                self.unchecked=[]

            def _record_parameter(self,oid,value,kind,stamp=None):
                super()._record_parameter(oid,value,kind,stamp)
                if kind!="读取":
                    return
                # Queued monitor samples have no synchronous reference frame.
                values=getattr(frames,"values",{}) if stamp is None else {}
                row=dict(id=oid,node=self.node,read=value)
                if oid in values:
                    expected = values[oid]
                    match = value == expected
                    if frames.model=="magnet" and oid in ("vs_fieldNow","vs_completion"):
                        # One pixel of the fixed reference simulator, never a configurable relaxation.
                        limit = 5.0 if oid=="vs_fieldNow" else 100/(535 if args.lang=="en-US" else 556)
                        match = type(value) in (int,float) and abs(value-expected)<=limit
                        row["pixel_limit"]=limit
                    self.comparisons.append(dict(row,model=frames.model,display=expected,match=match))
                else:
                    self.unchecked.append(row)

        require(all(own(pid) for pid in active),"模拟窗口不可用")
        with patch.object(objects.Ctx,"_passive",True,create=True),patch.object(window,"process_windows",own),\
                patch.object(objects.Ctx,"_background",staticmethod(snapshot)),patch.object(inputq,"_send",reject):
            results=[]
            for name in args.flow:
                run=AuditedEngine()
                start=time.monotonic()
                run.start(deepcopy(cfg),name)
                run.thread.join(args.timeout)
                timed_out=run.thread.is_alive()
                if timed_out:
                    run.stop()
                    run.thread.join(5)
                    require(not run.thread.is_alive(),"验证超时，执行线程尚未退出")
                messages=[e["msg"] for e in run.logs]
                issues=[dict(node=e.get("node"),level=e["level"],message=e["msg"]) for e in run.logs
                        if e["level"] in ("warn","error")]
                status="timeout" if timed_out else run.status
                result=dict(flow=name,status=status,seconds=round(time.monotonic()-start,3),
                            registers=run.regs,monitors=[dict(id=m["id"],count=m["count"]) for m in run.mons],
                            comparisons=run.comparisons,unchecked=run.unchecked,issues=issues,
                            error=run.error,events=messages)
                result["assertions"]=assess(result,checks[name],args.current) if name in checks and status=="finished" else []
                result["ok"]=(status=="finished" and all(c["match"] for c in run.comparisons)
                              and all(c["ok"] for c in result["assertions"]))
                results.append(result)
                if status!="finished":
                    break
            return dict(meta,results=results,ok=len(results)==len(args.flow) and all(r["ok"] for r in results))
    finally:
        done.set()
        for child in children:
            child.join(4)
            if child.is_alive():
                child.terminate()
                child.join(4)


def arguments(p):
    p.add_argument("--lang",choices=("zh-CN","en-US"),default=language(),
                   help=ui("选择模拟器模板语言，光谱仪标定使用原版英文窗口","Template language. The reference spectrometer uses its original English layout."))
    p.add_argument("app",choices=("spectrometer","magnet","joint"))
    p.add_argument("project",type=Path)
    p.add_argument("--flow",action="append",required=True,help=ui("要测试的只读流程名，可以重复", "Name of a read-only flow to test. Repeat as needed."))
    p.add_argument("--source",required=True,type=Path)
    p.add_argument("--backend",required=True)
    p.add_argument("--timeout",type=int,default=60)
    p.add_argument("--current",type=float,default=.5,help=ui("MagCtrl 模型初始电流，单位 A", "Initial MagCtrl current in A"))
    p.add_argument("--field-mt",type=int,default=0,help=ui("磁场模拟器未提交的滑块预设值，单位 mT", "Uncommitted slider position in mT"))
    p.add_argument("--reverse",action="store_true",help=ui("将独立模拟器的极性设为反向", "Select reverse polarity in the isolated simulator"))
    p.add_argument("--report",type=Path,help=ui("写入新的 JSON 验证日志", "Write a new JSON verification log"))
    p.add_argument("--checks",type=Path,help=ui("独立核对寄存器、采集次数和逐行读数的规则", "Independent checks for registers, sample counts and rows"))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    arguments(p)
    args=p.parse_args()
    try:
        require(not args.report or not args.report.exists(),"验证日志已存在")
        result=test(args)
        if args.report:
            save(args.report,result)
        print(json.dumps(display_report(result),ensure_ascii=False,indent=2,allow_nan=False))
        if not result["ok"]:
            sys.exit(1)
    except (EOFError,RuntimeError,ValueError,OSError,KeyError,TypeError,ImportError,LookupError,AttributeError) as e:
        sys.exit("Validation failed: "+(english_message(e) or "Simulator closed early"))
