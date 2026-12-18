"""Diagnose a simulator report or verify a bounded repair against fresh live runs."""
import argparse
from english_spec import decode as decode_spec, message as english_message, display_report, language, ui
from copy import deepcopy
from datetime import datetime,timezone
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

from calibration import fields,require
from simulate import arguments,load,save,fingerprint,test
from velospectra import Builder,load_backend


def findings(cfg,report):
    require(report["project_sha256"]==fingerprint(cfg),"验证日志与工程内容不一致，不能沿用")
    results=[]
    for run in report["results"]:
        flow=run["flow"]
        nodes=cfg["flow"]["drawflow"][flow]["data"]
        def add(kind,detail,action,node=None,**extra):
            n=nodes.get(str(node),{})
            results.append(dict(flow=flow,node=node,block=n.get("name"),ref=n.get("data",{}).get("ref"),
                                kind=kind,evidence=detail,suggestion=action,**extra))
        if run["status"]!="finished":
            error=run.get("error") or (run["events"] or [run["status"]])[-1]
            for line in error.splitlines():
                if not line.strip() or line.strip()=="流程检查未通过：":
                    continue
                m=re.search(r"(?:框\s*)?#(\d+)",line)
                fallback=next((x.get("node") for x in reversed(run["issues"]) if x.get("node")),None)
                node=m[1] if m else fallback
                kind,hint="运行中断","检查报错节点和前序数据，保留原操作条件"
                if "越界" in line or "索引" in line:
                    kind,hint="下标越界","核对行列数与实验方案中的下标，首个元素编号为 1"
                elif "主页" in line or "窗口" in line:
                    kind,hint="窗口或页面","检查进程、主页、遮挡和窗口缩放，不自动降低识别阈值"
                elif "超时" in line or run["status"]=="timeout":
                    kind,hint="超时","核对等待条件、采样方式和监控区间，不自动延长超时"
                elif "连线" in line or "入口" in line or "端口" in line:
                    kind,hint="端口连线","检查输入类型和产生数据的分支"
                elif run["status"]=="invalid":
                    kind,hint="预检失败","按节点检查标定和流程参数"
                add(kind,line,hint,node)
        for item in run["comparisons"]:
            if not item["match"]:
                add("读数不符",f"模拟器显示 {item['display']}，窗口识别为 {item['read']}",
                    "检查数字、正负号与单位的边界，再用多个不同值复测",item["node"],output=item["id"])
        for assertion in run.get("assertions",[]):
            if not assertion["ok"]:
                add("结果不符",assertion["message"],"核对方案中的计算、接线和分支，保留原判据",rule=assertion["rule"])
    return results


def reference(cfg,plan,names):
    """Only the explicitly supplied experiment plan defines intended node settings."""
    from flowplan import compose,make_register
    from velo import engine
    fields(plan,"flows","aliases registers")
    require(all(name in plan["flows"] for name in names),"原实验方案未包含所选流程")
    example=deepcopy(cfg)
    regs={r["id"]:r for r in cfg["registers"]}
    tmp=Builder(Path.cwd())
    for r in plan.get("registers",[]):
        wanted=make_register(tmp,r)
        actual=regs.get(wanted["id"],{})
        require(actual.get("name")==wanted["name"] and
                all(actual.get("props",{}).get(k)==v for k,v in wanted["props"].items()),
                "实验方案中的寄存器定义与工程不一致 "+wanted["name"])
    for name in names:
        require(name in example["flow"]["drawflow"],"工程缺少目标流程")
        del example["flow"]["drawflow"][name]
    generated=compose(Builder(Path.cwd()),example,
                      dict(aliases=plan.get("aliases",{}),flows={n:plan["flows"][n] for n in names}))
    for name in names:
        for manual in (False,True):
            ctx,_,_=engine.Engine().preflight(generated,name,manual=manual)
            require(not ctx.flow_warnings,"原方案有未解决的预检警告")
    return generated


def crop_fix(cfg,issue,lang="zh-CN"):
    """Restore only documented wider legacy crops on the exact MagCtrl template."""
    from velo import objects,vision
    oid=issue.get("output")
    if oid not in ("vs_amp","vs_volts") or issue.get("ref")!=oid:
        return None
    ctx=objects.Ctx(cfg)
    obj,inst=ctx.get(oid,"output")
    props=obj["props"]
    if inst["id"]!="vs_magnet" or props.get("所在页面")!="vs_magHome":
        return None
    pg,_=ctx.get("vs_magHome","page")
    template=load(Path(__file__).resolve().parent.parent/"assets"/("magnet.en-US.json" if lang=="en-US" else "magnet.json"))
    layout=template["instruments"][0]["pages"][0]
    spec=next(x for x in layout["outputs"] if "vs_"+x["key"]==oid)
    box=props["框位置_rects"]["box"]
    offset=props["框位置_offset"]
    label=props["框位置_rects"]["label"]
    x,y,w,h=spec["box"]
    if ([label[k] for k in "xywh"]!=spec["label"] or obj["name"]!=spec["name"]
        or props.get("标签参考尺寸")!={"W":1202,"H":812}
        or [box[k] for k in "xywh"]!=[x,y,94,h] or w>=94 or offset["w"]!=94):
        return None
    img=ctx.img(pg,"特征图")
    corrected=dict(offset,w=w)
    target=vision.locate(img,ctx.img(obj,"标签图"),corrected,ctx.threshold,use_text=False)
    if not target["found"] or tuple(target["box_rect"])!=(x,y,w,h):
        return None
    box["w"]=offset["w"]=w
    return dict(flow=issue["flow"],node=issue["node"],object=oid,field="框位置宽度",before=94,after=w,
                reason="读数与独立模型不符，按相同版面已验证的值框排除单位")


def structure(mod):
    def ports(port):
        return {k:[{a:b for a,b in c.items() if a!="points"} for c in value["connections"]]
                for k,value in port.items()}
    return {k:(v["id"],v["name"],ports(v["inputs"]),ports(v["outputs"])) for k,v in mod["data"].items()}


def deviations(cfg,ref,names):
    if ref is None:
        return []
    diffs=[]
    for name in names:
        mod=cfg["flow"]["drawflow"][name]
        ideal=ref["flow"]["drawflow"][name]
        if structure(mod)!=structure(ideal) or mod.get("step_interval_s")!=ideal.get("step_interval_s"):
            diffs.append(dict(flow=name,node=None,kind="结构差异",evidence="框图、连线或步骤间隔与方案不符",
                              suggestion="核对流程结构，不自动重连"))
            continue
        for key,n in mod["data"].items():
            current=n["data"]
            wanted=ideal["data"][key]["data"]
            for field in sorted(current.keys()|wanted.keys()):
                if current.get(field)!=wanted.get(field):
                    diffs.append(dict(flow=name,node=key,block=n["name"],kind="方案差异",field=field,
                                      evidence=f"框 #{key} 的 {field} 与原实验方案不符",
                                      suggestion="核对参数，禁止自动修改条件、阈值和写入动作"))
    return diffs


def step_fix(cfg,ref,issues):
    if ref is None:
        return None
    candidates=[]
    for flow in dict.fromkeys(i["flow"] for i in issues):
        mod=cfg["flow"]["drawflow"][flow]
        ideal=ref["flow"]["drawflow"][flow]
        if structure(mod)!=structure(ideal) or mod.get("step_interval_s")!=ideal.get("step_interval_s"):
            return None
        for key,n in mod["data"].items():
            data=n["data"]
            target=ideal["data"][key]["data"]
            delta={k for k in data.keys()|target.keys() if data.get(k)!=target.get(k)}
            if not delta:
                continue
            if len(delta)!=1:
                return None
            field=delta.pop()
            if field not in data or field not in target:
                return None
            if n["name"]=="reg_get" and field in ("row","column","index") and data.get(field+"Src")=="固定值":
                relevant=any(i["flow"]==flow and i["node"]==key and i["kind"]=="下标越界" for i in issues)
                reason="越界的固定下标与原方案不符，恢复方案值"
            elif n["name"] in ("calc","stats") and field=="op":
                relevant=any(i["flow"]==flow and i["kind"]=="结果不符" for i in issues)
                reason="独立结果检查失败，恢复原实验方案的运算"
            else:
                return None
            if relevant:
                candidates.append((data,dict(flow=flow,node=key,field=field,before=data[field],
                                              after=target[field],reason=reason)))
    if len(candidates)!=1:
        return None
    data,edit=candidates[0]
    data[edit["field"]]=edit["after"]
    return edit


def verify(args):
    load_backend(args.backend)
    cfg=load(args.project)
    output=args.repair_to
    require(args.report is not None,"需要 --report 用于保存逐轮验证依据")
    require(not args.report.exists(),"验证记录已存在")
    if output:
        require(not output.exists() and output.suffix.lower()==".json" and
                output.resolve()!=args.report.resolve(),"修正副本必须是独立的新 JSON 文件")
        require(args.checks,"自动修正需要独立结果检查文件 --checks")
    ref=reference(cfg,decode_spec(load(args.plan)),args.flow) if args.plan else None
    summary=dict(ok=False,original_sha256=fingerprint(cfg),attempts=[],changes=[],output=None)
    rules_hash=fingerprint(load(args.checks)) if args.checks else None
    for attempt in range(4 if output else 1):
        run=test(args,cfg)
        require(rules_hash==run["checks_sha256"],"复测时独立检查规则发生变化")
        issues=findings(cfg,run)
        diff=deviations(cfg,ref,args.flow)
        summary["attempts"].append(dict(result=run,findings=issues,plan_differences=diff))
        if run["ok"] and not diff:
            summary["ok"]=True
            if summary["changes"]:
                save(output,cfg)
                summary["output"]=str(output)
            break
        if not output or attempt==3:
            break
        candidate=deepcopy(cfg)
        edit=None
        mismatches=[i for i in issues if i["kind"]=="读数不符"]
        if mismatches:
            for issue in mismatches:
                edit=crop_fix(candidate,issue,args.lang)
                if edit:
                    break
        else:
            edit=step_fix(candidate,ref,issues)
        if not edit or edit in summary["changes"]:
            break
        candidate.update(project_id=str(uuid4()),saved_at=datetime.now(timezone.utc).isoformat().replace("+00:00","Z"))
        summary["changes"].append(edit)
        cfg=candidate
    save(args.report,summary)
    return dict(ok=summary["ok"],rounds=len(summary["attempts"]),changes=summary["changes"],
                remaining=summary["attempts"][-1]["findings"]+summary["attempts"][-1]["plan_differences"],output=summary["output"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__,epilog="For an existing log use doctor.py diagnose project.json run.json")
    if sys.argv[1:2]==["diagnose"]:
        cli.add_argument("command")
        cli.add_argument("project",type=Path)
        cli.add_argument("log",type=Path)
    else:
        arguments(cli)
        cli.add_argument("--plan",type=Path,help=ui("已确认的原实验方案，不从日志猜测目标", "Original approved experiment plan"))
        cli.add_argument("--repair-to",type=Path,help=ui("仅修正且复测通过后写出新副本", "Save a corrected copy only after successful retesting"))
    args=cli.parse_args()
    try:
        if hasattr(args,"log"):
            answer=dict(findings=findings(load(args.project),load(args.log)))
        else:
            answer=verify(args)
        print(json.dumps(display_report(answer),ensure_ascii=False,indent=2))
        if answer.get("ok") is False:
            sys.exit(1)
    except (ValueError,RuntimeError,TypeError,AttributeError,LookupError,EOFError,OSError,ImportError,OverflowError) as e:
        sys.exit("无法完成诊断或修正 "+(str(e) or "模拟器进程提前退出"))
