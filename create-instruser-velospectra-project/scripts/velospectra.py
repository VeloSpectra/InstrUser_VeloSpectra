"""Build an offline InstrUser_VeloSpectra 1.4.0 project from pixel annotations."""
import argparse
from english_spec import decode as decode_spec, message as english_message, display_report, language, ui
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

from calibration import (check_value, fields, frame, input_props, items, menu_steps, no_duplicates,
                         nonempty, number, output_props, overlap, png, require, shot, tag)


class Builder:
    def __init__(self, folder):
        self.folder = folder
        self.refs = {}
        self.names = set()
        self.notes = []
        self.comparisons = []

    def add(self, kind, spec, inst=None, page=None, **props):
        k = nonempty(spec["key"])
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,55}", k) and k == spec["key"] and k not in self.refs,
                f"对象 key 非法或重复 {k}")
        name = nonempty(spec["name"])
        scope = ((inst or {}).get("id"), kind, name)
        require(scope not in self.names, f"同一仪器内同类对象重名 {name}")
        self.names.add(scope)
        if page:
            props["所在页面"] = page["id"]
        obj = dict(id="vs_"+k, name=name, props={"名称":name, **props})
        self.refs[k] = (kind, obj, inst)
        if inst:
            inst[kind].append(obj)
        return obj

    def get(self, k, kind, inst=None):
        require(isinstance(k,str) and k in self.refs, f"引用不存在 {k}")
        found, obj, owner = self.refs[k]
        require((found == kind or (kind=="command" and found=="menu")) and (inst is None or owner is inst), f"对象类型或仪器不符 {k}")
        return obj

    def linked_output(self, source, inst, spec=None, page=None):
        p = source["props"]
        require(p.get("允许读取当前值") == "是", source["name"]+" 未启用读取当前值")
        if page is not None:
            require(p.get("所在页面") == page["id"], "关联输出与输入必须在同一页面")
        matches = [o for o in inst.get("output",[]) if o["props"].get("回读来源")==source["id"]]
        if spec is None and matches:
            require(len(matches)==1,"同一输入有多个关联输出，请用 read 指定输出")
            return matches[0]
        if spec is None:
            # Deterministic for repeated readback steps, including imported (non-vs_) IDs.
            from hashlib import sha256
            suffix = sha256(source["id"].encode()).hexdigest()[:12]
            spec = {"key":"rb_"+suffix, "name":source["name"]+" · 当前值"}
        require(not matches, "已有关联输出，请直接引用")
        require(p.get("数据类型","数字") in ("数字","文本","单选","下拉","滑块"),
                "该类型暂不支持自动生成回读对象")
        dtype = "文本" if p.get("数据类型") in ("下拉","单选","文本") else "数字"
        inst.setdefault("output",[])
        return self.add("output", spec, inst, 所在页面=p["所在页面"], 回读来源=source["id"],
                        形式="输出框", 数据类型=dtype, 采样方式="流程", 读取方式="单次读取", 稳定判据="不判断")

    def instrument(self, spec):
        fields(spec, "key name pages", "errors")
        inst = self.add("instrument",spec)
        inst.update({k:[] for k in ("page","command","menu","input","output","error")})
        pages = items(spec,"pages",True)
        for i,s in enumerate(pages):
            fields(s, "key image labels", "name type parent enter exit commands menus inputs outputs")
            img = frame(self.folder / nonempty(s["image"]))
            page_type = s.get("type", "主页" if not i else "分页面")
            require(page_type in (("主页",) if not i else ("分页面","弹窗")), "仅第一页必须是主页")
            if not i:
                require(not any(k in s for k in ("parent","enter","exit")) and s.get("name","主页")=="主页",
                        "主页名称固定，不能配置导航命令")
            else:
                require("name" in s and "parent" in s, "子页需要 name 与 parent")
            labels = items(s,"labels",True)
            require(len(set(map(str,labels)))==len(labels), "页面标签重复")
            props = {"类型":page_type,"特征图":png(img),**shot(img,labels[0],"特征图")}
            if len(labels)>1:
                props["特征图_extras"] = [tag(img,r) for r in labels[1:]]
            pg = self.add("page",{"name":"主页", **s},inst,**props)
            if i:
                parent = self.get(s["parent"],"page",inst)
                require(parent is not pg, "页面不能引用自身")
                props = pg["props"]
                props["父页面"] = parent["id"]
            for cmd in items(s,"commands"):
                fields(cmd, "key name rect", "action")
                click = cmd.get("action","单击")
                require(click in ("单击","双击","右键"), "未知点击方式")
                self.add("command",cmd,inst,pg,点击方式=click,**shot(img,cmd["rect"],"按钮标签图"))
            for cmd in items(s,"menus"):
                steps = menu_steps(img,cmd,self.folder)
                entry = self.add("menu",cmd,inst,pg,点击方式=cmd.get("action","单击"),
                                 **shot(img,cmd["rect"],"按钮标签图"))
                entry["steps"] = steps
            if i:
                for ref,field,owner in (("enter","进入命令",parent), ("exit","退出命令",pg)):
                    if ref not in s and page_type == "弹窗":
                        continue
                    require(ref in s, s["key"] + " 需要明确的 " + field)
                    cmd = self.get(s[ref],"command",inst)
                    require(cmd["props"]["所在页面"] == owner["id"], field+"的所属页面错误")
                    props[field] = cmd["id"]
            for inp in items(s,"inputs"):
                obj = self.add("input",inp,inst,pg,**input_props(img,inp,self.folder))
                obj["values"] = [check_value(obj["props"],v) for v in items(inp,"values")]
                if "confirm" not in inp and inp.get("type") not in ("下拉","滑块","单选"):
                    obj["reviewPage"] = pg["id"]
                    self.notes.append(inp["key"]+" needs confirmation settings before it can be written.")
            for out in items(s,"outputs"):
                if "readback" in out:
                    fields(out,"key name readback")
                    self.linked_output(self.get(out["readback"],"input",inst),inst,out,pg)
                    continue
                props=output_props(img,{k:v for k,v in out.items() if k!="sampleMs"})
                if "sampleMs" in out:
                    ms=out["sampleMs"]
                    require(type(ms) is int and ms>0,"sampleMs 必须为正整数")
                    props.update({"采样方式":"自动","采样间隔(ms)":str(ms),"稳定判据":"不判断"})
                self.add("output",out,inst,pg,**props)
            for obj in s.get("inputs",[])+s.get("outputs",[]):
                if "box" in obj:
                    require(not any(overlap(r,obj["box"]) for r in labels),
                            obj["key"]+" 值框与页面固定标签重叠")
        for err in items(spec,"errors"):
            fields(err, "key name keyword", "ack")
            props = {"触发类型":"弹窗关键字","关键字":nonempty(err["keyword"]),"自动点击":"否"}
            require(any(k.strip() for k in props["关键字"].replace("，",",").split(",")), "空报错关键字")
            if "ack" in err:
                ack = nonempty(err["ack"])
                require(not re.search("[,，]",ack),"ack 只接受一个明确的按钮名称")
                props.update({"自动点击":"是","错误确认关键字":ack})
            self.add("error",err,inst,**props)
        return inst

    def action(self, step):
        require(isinstance(step,dict) and len(step)==1, "每步只能有一个动作")
        op, key = next(iter(step.items()))
        data = {"errmon":"errorFlow"}
        if op=="wait":
            require(number(key) > 0, "等待秒数必须大于零")
            return "wait",dict(data, mode="固定时间", sec=str(key))
        if op=="curve":
            require(isinstance(key,list) and len(key)>=2,"curve 需要 [输出 key, 量1, ...]")
            obj = self.get(key[0],"output")
            require(obj["props"]["形式"]=="谱图","curve 只读谱图")
            valid = ("峰值","峰位","最小值","最小值位置","平均值","面积","半高宽","X值数组","Y值数组")
            require(all(q in valid for q in key[1:]) and len(set(key[1:]))==len(key)-1,
                    "谱图输出量无效或重复")
            return "read_output",dict(data,ref=obj["id"],qtys=key[1:])
        if op=="readback":
            source = self.get(key,"input")
            linked = self.linked_output(source,self.refs[key][2])
            return "read_output",dict(data,ref=linked["id"])
        if op=="set":
            require(isinstance(key,list) and len(key)==2,"set 需要 [key,value]")
            obj = self.get(key[0],"input")
            require("reviewPage" not in obj, "输入确认方式未核实 "+key[0])
            return "set_input",dict(data,ref=obj["id"],src="固定值",
                                    value=check_value(obj["props"],key[1]), verify=True)
        kinds = {"read":("read_output","output"), "click":("command","command"),
                 "goto":("goto_page","page"), "home":("go_home","instrument"),
                 "ack":("error_ack","error")}
        require(op in kinds,"未知流程动作 "+op)
        node,kind = kinds[op]
        obj = self.get(key,kind)
        if op=="read" and obj["props"].get("形式")=="谱图":
            data["qtys"] = ["峰值"]
        if op=="goto":
            require(obj["props"]["类型"]=="分页面","goto 只用于分页面")
        if op=="ack":
            require(obj["props"]["自动点击"]=="是","未指定确认按钮 "+key)
        data["inst" if op=="home" else "ref"] = obj["id"]
        return node,data

    def flow(self, steps):
        require(isinstance(steps, list), "流程步骤应为列表")
        actions = [("start",{})] + [self.action(s) for s in steps] + [("end",{})]
        nodes = {}
        for n,(kind,data) in enumerate(actions,1):
            ins = {} if n==1 else {"input_1":{"connections":[{"node":str(n-1),"input":"output_1"}]}}
            count = {"start":1,"end":0,"read_output":2+len(data.get("qtys",[None]))}.get(kind,2)
            outs = {"output_"+str(i+1):{"connections":[]} for i in range(count)}
            if count:
                outs["output_1"]["connections"].append({"node":str(n+1),"output":"input_1"})
            nodes[str(n)] = {"id":n, "name":kind,"class":kind,"data":data,"html":"","typenode":False,
                             "inputs":ins,"outputs":outs,"pos_x":60+260*(n-1),"pos_y":100}
        return dict(data=nodes, step_interval_s=1)

    def build(self,spec,backend=False):
        fields(spec,"instruments","flows registers")
        insts = [self.instrument(inst) for inst in items(spec,"instruments",True)]
        for inst in spec["instruments"]:
            for pg in inst["pages"]:
                for out in pg.get("outputs",[]):
                    for test in items(out,"compare"):
                        fields(test,"quantity ref tolerance")
                        curve = self.get(out["key"],"output")
                        target = self.get(test["ref"],"output")
                        p = target["props"]
                        require(p["形式"]=="输出框" and p["数据类型"]=="数字" and
                                p["所在页面"]==curve["props"]["所在页面"],"交叉验证需要同页面的数字输出框")
                        require(test["quantity"] in ("峰位","峰值","半高宽","最小值","平均值","面积","最小值位置")
                                and number(test["tolerance"])>=0,"曲线复核量或误差不正确")
                        self.comparisons.append((curve["id"],test["quantity"],target["id"],float(test["tolerance"])))
        flows = spec.get("flows",{ui("主流程","Main flow"):[]})
        require(isinstance(flows,dict) and flows, "flows 应为非空映射")
        for name in flows:
            require(nonempty(name)==name and name not in ("__proto__","constructor","prototype")
                    and not re.search("[<>]",name), "不支持的流程名")
        cfg=dict(schema_version=2, project_id=str(uuid4()),
                    saved_at=datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
                    settings=dict(english_input="是",retries="3",threshold="0.9",hotkey="Ctrl+Q"),
                    instruments=insts,registers=[],notifies=[],
                    flow={"drawflow":{}})
        if backend:
            from flowplan import apply_plan
            return apply_plan(self,cfg,spec)
        require("registers" not in spec and all(isinstance(v,list) for v in flows.values()),"复杂框图需要 --backend")
        cfg["flow"]["drawflow"]={k:self.flow(v) for k,v in flows.items()}
        return cfg


def load_backend(path):
    source = Path(path).resolve()
    require((source/"velo"/"vision.py").is_file(), "--backend 需要可信源码的 backend 目录")
    sys.path.insert(0,str(source))
    from velo.dpi import set_dpi_aware
    set_dpi_aware()


def check(project, read, comparisons=(), test_frame=None):
    """Static flow checks, all-vs-all page recognition and real template location on embedded PNGs."""
    from velo import controls, engine, objects, vision
    from verify import validate_menu, validate_dropdown, read_curve
    ctx = objects.Ctx(project)
    report = dict(preflight={}, pages={}, menus={}, lists={}, values={}, scales={}, radio={}, linked={})
    for flow,module in project["flow"]["drawflow"].items():
        if flow==engine.MAIL_FLOW:
            from flowplan import default_mail
            require(default_mail(module),"含自定义邮件命令，请单独核对后再合并")
            report["inactive_mail_template"]=True
            continue
        for manual in (False,True):
            checked,_,start = engine.Engine().preflight(project,flow,manual=manual)
            report["preflight"][flow+(ui("（手动检查）"," (manual)") if manual else "")] = dict(start=start, warnings=checked.flow_warnings)
    pages = {p["id"]:p for inst in project["instruments"] for p in inst["page"]}
    images = {k:ctx.img(p,"特征图") for k,p in pages.items()}
    if test_frame:
        target,image = test_frame
        require(target in pages,"未标定页面 "+target)
        images = {target:vision.decode_image(png(frame(image)))}
    for key,img in images.items():
        hits = [k for k,pg in pages.items() if ctx._match_page(pg,img)]
        require(hits==[key],f"{key} 不能唯一匹配，命中 {hits}，请补充独有固定标签")
        require(vision.all_labels(img,ctx._page_labels(pages[key]),ctx.threshold),key+" 标签匹配失败")
        report["pages"][key]=hits
    for inst in project["instruments"]:
        for obj in inst["menu"]:
            if obj["props"]["所在页面"] not in images:
                continue
            report["menus"][obj["id"]] = validate_menu(ctx,obj,images[obj["props"]["所在页面"]])
        for kind in ("command","input","output"):
            for obj in inst[kind]:
                props = obj["props"]
                if props["所在页面"] not in images:
                    continue
                key = obj["id"]
                img = images[props["所在页面"]]
                if kind=="output" and props.get("回读来源"):
                    ref = props["回读来源"]
                    src,owner = ctx.get(ref,"input")
                    require(owner is inst and src["props"].get("所在页面")==props["所在页面"]
                            and src["props"].get("允许读取当前值")=="是", key+" 关联来源无效")
                    report["linked"][key] = ref
                    if read:
                        report["values"][key] = report["values"][ref]
                    continue
                for field in ("按钮标签图","确认按钮"):
                    if field+"_label" in props:
                        found = controls.match_control(ctx,img,ctx.img(obj,field+"_label"),key,unique=True)
                        r = props[field+"_rects"]["crop"]
                        require(tuple(found)==tuple(r[k] for k in "xywh"), key+" 按钮位置不唯一")
                if kind=="command" or props.get("形式")=="页面状态":
                    continue
                field = "输入框位置" if kind=="input" else "框位置"
                offset = props[field+"_offset"]
                template = ctx.img(obj,"标签图")
                controls.match_control(ctx,img,template,key+" 标签",unique=True)
                hit = vision.locate(img,template,offset,ctx.threshold,use_text=False)
                r = props[field+"_rects"]["box"]
                box = tuple(r[k] for k in "xywh")
                require(hit["found"] and tuple(hit["box_rect"])==box,key+" 值框复核失败")
                x,y,w,h = box
                if kind=="input" and props["数据类型"]=="下拉":
                    report["lists"][key] = validate_dropdown(ctx,obj,box)
                form = controls.kind_of(obj,kind=="input")
                if form in ("滑块","进度条"):
                    if props.get("识别方式")=="滑块图形" or props.get("输入方式")=="拖动":
                        controls.slider_thumb(ctx,obj,img[y:y+h,x:x+w],unique=True)
                    from verify import verify_scale
                    report["scales"][key] = verify_scale(ctx,obj,img,box,project)
                if form=="单选":
                    rows,cols = controls.radio_shape(obj)
                    chosen = controls._read_crop(ctx,obj,form,img,box,img[y:y+h,x:x+w],inp=True)
                    index = controls.option_names(obj).index(chosen)
                    report["radio"][key] = dict(rows=rows,cols=cols,selected=chosen,
                                               row=index//cols+1,column=index%cols+1)
                    if read:
                        report["values"][key] = chosen
                    continue
                if read and props.get("形式")=="谱图":
                    report["values"][key] = read_curve(ctx,obj,img,box,project,comparisons)
                elif read:
                    try:
                        report["values"][key] = controls._read_crop(ctx,obj,controls.kind_of(obj,kind=="input"),
                            img,box,img[y:y+h,x:x+w],inp=kind=="input")
                    except objects.ObjError as e:
                        raise ValueError(f"{key} 截图回读失败 {e}") from e
    if read:
        values = report["values"]
        report["comparisons"] = []
        for curve,q,target,tol in comparisons:
            if curve not in values:
                continue
            delta = abs(values[curve][q]-values[target])
            report["comparisons"].append(dict(curve=curve, quantity=q, target=target, delta=delta, limit=tol,
                                              within_limit=delta<=tol))
            if delta>tol:
                raise ValueError(f"{curve} {q} 与 {target} 相差 {delta:g}，超过 {tol:g}。请核对标定或优先读取结果框")
    return report


def capture(args):
    from velo import window
    import cv2
    match = nonempty(args.match).casefold()
    wins = [w for w in window.list_windows() if match in (w.process+" "+w.title).casefold()
            and (args.pid is None or w.pid==args.pid) and (args.hwnd is None or w.hwnd==args.hwnd)]
    if args.output is None:
        return [w.to_dict() for w in wins]
    require(len(wins)==1, f"找到 {len(wins)} 个候选窗口，请核实标题、PID 和句柄")
    w = wins[0]
    require(not w.hung and not w.minimized,"窗口无响应或已最小化")
    require(args.output.suffix.lower()==".png","窗口截图必须保存为 PNG")
    stamp = window.process_stamp(w.pid)
    window.verify_owner(w.hwnd,w.pid,stamp)
    from survey import verified_frame
    img = verified_frame(w,stamp)
    ok,buf = cv2.imencode(".png",img)
    require(ok,"截图编码失败")
    with args.output.open("xb") as f:
        f.write(buf.tobytes())
    return dict(image=str(args.output),size=img.shape[:2][::-1])


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd",required=True)
    cap = commands.add_parser("capture",help=ui("只读查找窗口，指定 --output 后抓取唯一窗口", "Find windows or capture a unique target with --output"))
    cap.add_argument("--backend",required=True)
    cap.add_argument("--match",required=True)
    cap.add_argument("--pid",type=int)
    cap.add_argument("--hwnd",type=int)
    cap.add_argument("--output",type=Path)
    survey = commands.add_parser("survey",help=ui("只读记录选定仪器的窗口、弹窗和菜单，不发送键鼠", "Observe the selected window, dialogs and menus without sending input"))
    survey.add_argument("--backend",required=True)
    survey.add_argument("--pid",required=True,type=int)
    survey.add_argument("--hwnd",required=True,type=int)
    survey.add_argument("--match",required=True)
    survey.add_argument("--output",required=True,type=Path)
    survey.add_argument("--seconds",type=int,default=10)
    survey.add_argument("--interval",type=float,default=1.5)
    inspect = commands.add_parser("inspect",help=ui("原始像素尺寸，提供 --backend 时定位 OCR 文字", "Inspect pixel dimensions and use --backend for OCR"))
    inspect.add_argument("image",type=Path)
    inspect.add_argument("--backend")
    inspect.add_argument("--scale",type=float,default=1.0)
    build = commands.add_parser("build",help=ui("从标注生成新工程，已有文件不会覆盖", "Build a new project without overwriting existing files"))
    build.add_argument("spec",type=Path)
    build.add_argument("output",type=Path)
    build.add_argument("--backend")
    build.add_argument("--read",action="store_true",help=ui("离线回读所有值框", "Read all value fields offline"))
    build.add_argument("--test-frame",nargs=2,action="append",metavar=("PAGE","PNG"),
                       help=ui("用其他同尺寸截图复测指定页面，可重复传入", "Retest a page with another same-size frame. Repeat as needed."))
    catalog = commands.add_parser("catalog",help=ui("列出已有工程可用的对象、寄存器和流程名，不输出截图", "List objects, registers and flows without screenshots"))
    catalog.add_argument("base",type=Path)
    catalog.set_defaults(backend=None)
    compose = commands.add_parser("compose",help=ui("保留已有工程和标定，在副本上添加实验流程", "Add flows to a copy and preserve calibration"))
    compose.add_argument("base",type=Path)
    compose.add_argument("spec",type=Path)
    compose.add_argument("output",type=Path)
    compose.add_argument("--backend",required=True)
    compose.add_argument("--include",type=Path,action="append",default=[],help=ui("同时引入另一份无冲突的仪器工程，可重复指定", "Merge another compatible project. Repeat as needed."))
    compose.set_defaults(read=False,test_frame=None)
    args = parser.parse_args()
    if args.backend:
        load_backend(args.backend)
    if args.cmd=="catalog":
        base=json.loads(args.base.read_text(encoding="utf-8-sig"),object_pairs_hook=no_duplicates)
        rows=[]
        def item(kind,obj,inst=None):
            p=obj.get("props",{})
            row=dict(id=obj["id"],key=obj["id"].removeprefix("vs_"),kind=kind,name=obj["name"])
            if inst:
                row["instrument"]=inst["id"]
            row.update({k:p[k] for k in ("所在页面","形式","数据类型","采样方式","自动点击","回读来源","数值模式","左端值","右端值","回读误差") if k in p})
            if kind=="input":
                row["count"]=len(obj.get("values") or [])
                if p.get("数据类型")=="单选":
                    row.update({k:p[k] for k in ("行数","列数","排列","选项") if k in p})
            rows.append(row)
        for inst in base["instruments"]:
            item("instrument",inst)
            for k in ("page","command","menu","input","output","error"):
                for o in inst.get(k,[]):
                    item(k,o,inst)
        for r in base.get("registers",[]):
            item("register",r)
        for row in rows:
            if sum(r["key"]==row["key"] for r in rows)>1:
                row["key"]=None
        return dict(objects=rows,flows=list(base["flow"]["drawflow"]))
    if args.cmd=="survey":
        from survey import survey
        return survey(args)
    if args.cmd=="capture":
        return capture(args)
    if args.cmd=="inspect":
        img = frame(args.image)
        info = dict(size=img.size)
        if args.backend:
            from velo import vision
            require(.5<=args.scale<=3 and img.width*img.height*args.scale**2<=40000000,"OCR 缩放超出范围")
            info["text"] = [[t,r,round(s,3)] for t,r,s in vision.ocr_boxes(vision.decode_image(png(img)),args.scale)]
        return info
    require(not args.read or args.backend, "--read 需要指定 --backend")
    require(args.output.suffix.lower()==".json", "输出文件名必须以 .json 结尾")
    require(not args.output.exists(),"目标已存在，请换一个输出文件名")
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"),object_pairs_hook=no_duplicates)
    spec = decode_spec(spec)
    builder = Builder(args.spec.parent)
    if args.cmd=="compose":
        from flowplan import compose
        base=json.loads(args.base.read_text(encoding="utf-8-sig"),object_pairs_hook=no_duplicates)
        if args.include:
            from flowplan import combine
            extra=[json.loads(p.read_text(encoding="utf-8-sig"),object_pairs_hook=no_duplicates) for p in args.include]
            base=combine(base,extra)
        project=compose(builder,base,spec)
        if args.include:
            modules=project["flow"]["drawflow"]
            project["flow"]["drawflow"]={**{k:modules[k] for k in spec["flows"]},**modules}
    else:
        project=builder.build(spec,bool(args.backend))
    require(not (args.test_frame or builder.comparisons) or (args.read and args.backend),
            "复测与交叉验证需要 --backend 和 --read")
    raw = json.dumps(project,ensure_ascii=False,indent=2,allow_nan=False)
    report = dict(output=str(args.output), objects=len({o["id"] for _,o,_ in builder.refs.values() if o}),notes=builder.notes)
    if args.cmd=="compose":
        from velo import engine
        checks=report["preflight"]={}
        reloaded=json.loads(raw)
        if args.include:
            report["merged"]=check(reloaded,False)
        from verify import verify_planned_scales
        report["scales"]=verify_planned_scales(reloaded, spec["flows"])
        for name in spec["flows"]:
            result=checks[name]={"nodes":len(project["flow"]["drawflow"][name]["data"])}
            for mode in (False,True):
                ctx,_,start=engine.Engine().preflight(reloaded,name,manual=mode)
                result["manual" if mode else "auto"]=dict(start=start,warnings=ctx.flow_warnings)
    elif args.backend:
        report["offline"] = check(json.loads(raw),args.read,builder.comparisons)
        if args.test_frame:
            report["retests"] = [dict(image=image, result=check(project,True,builder.comparisons,
                                      (builder.get(key,"page")["id"],image))) for key,image in args.test_frame]
    else:
        require(not any(o["props"].get("数值模式")=="自动读取刻度"
                        for inst in project["instruments"] for kind in ("input","output") for o in inst[kind]),
                "自动读取刻度必须提供 --backend 核对刻度范围")
        report["notes"].append("Only structure and coordinates were checked. No backend preflight, matching or readings.")
    with args.output.open("x",encoding="utf-8",newline="\n") as f:
        f.write(raw+"\n")
    return report


if __name__=="__main__":
    try:
        print(json.dumps(display_report(run()),ensure_ascii=False,indent=2,default=str))
    except (ValueError,TypeError,RuntimeError,ImportError,OSError,LookupError,OverflowError,AttributeError,RecursionError) as exc:
        sys.exit(ui("生成或校验失败：","Build or validation failed: ") + english_message(exc))
