"""Test matching and measurements using only the pixels embedded in a generated project."""
from calibration import require


def xywh(r):
    return tuple(r[k] for k in "xywh")


def verify_scale(ctx, obj, img, box, project, flows=None):
    """Check static writes against the actual displayed span before generating a file."""
    from velo import controls
    p = obj["props"]
    left, right = controls.scale_limits(ctx, obj, img, box)
    lo,hi = sorted((left,right))
    def bound(v):
        require(lo <= controls.number(v) <= hi,
                f"{obj['name']} 的目标 {v} 超出当前范围 {lo} 到 {hi}，请复核单位与量程")
    if p.get("数据类型")=="滑块":
        for _,v in controls.list_rows(obj):
            bound(v)
        modules = project["flow"]["drawflow"]
        for name in (modules if flows is None else flows):
            for node in modules[name]["data"].values():
                d = node["data"]
                if node["name"]=="set_input" and d["ref"]==obj["id"] and (d.get("src") or "固定值")=="固定值":
                    bound(d["value"])
    return dict(mode=p.get("数值模式") or "比例",left=str(left),right=str(right))


def verify_planned_scales(project, flows):
    """Only inspect controls referenced by the newly composed writes."""
    from velo import objects
    modules = project["flow"]["drawflow"]
    refs = {n["data"]["ref"] for name in flows for n in modules[name]["data"].values()
            if n["name"]=="set_input"}
    ctx = objects.Ctx(project)
    results = {}
    for ref in sorted(refs):
        obj,inst = ctx.get(ref,"input")
        p = obj["props"]
        if p.get("数据类型")!="滑块":
            continue
        img = box = None
        if p.get("数值模式")=="自动读取刻度":
            page = ctx.page_of(obj)
            img = ctx.img(page,"特征图")
            require(img is not None and p.get("输入框位置_rects",{}).get("box"),
                    obj["name"]+" 缺少行程标定原图或选区")
            box = xywh(p["输入框位置_rects"]["box"])
        results[ref] = verify_scale(ctx,obj,img,box,project,flows)
    return results


def validate_menu(ctx,obj,img):
    from velo import menus,vision
    menus.validate(obj)
    entry = menus.entry_rect(img,ctx.img(obj,"按钮标签图_label"),ctx.threshold)
    require(entry==xywh(obj["props"]["按钮标签图_rects"]["crop"]),obj["name"]+" 入口位置与标定不符")
    path = []
    for step in obj["steps"]:
        p = step["props"]
        frame = vision.decode_image(step["frame"])
        x,y,w,h = xywh(p["菜单项_rects"]["crop"])
        if not step["separate"]:
            u,v,a,b = xywh(p["菜单范围_rects"]["crop"])
            frame = frame[v:v+b,u:u+a]
            x,y = x-u,y-v
        i,j,s,t = menus.locate(step,frame,ctx.threshold)
        require(x<=i+s//2<x+w and y<=j+t//2<y+h,"菜单项实际中心与标定不符")
        path.append(step["text"] or [i,j,s,t])
    return path


def validate_dropdown(ctx,obj,box):
    from velo import controls
    img = ctx.img(obj,"列表预览图")
    props = obj["props"]
    rule = props["展开列表范围"]
    area = controls.menu_bounds(obj,box)
    require(img.shape[:2]==(area[3],area[2]),"列表预览尺寸不符")
    if rule["separate"]:
        u,v,w,h = xywh(props["输入框位置_rects"]["trigger"])
        origin = (area[0]-rule["menuX"],area[1]-rule["menuY"])
        shape = (rule["menuW"],rule["menuH"])
        require(abs(origin[0]-u)<=shape[0]+box[2] and abs(origin[1]-v)<=shape[1]+2*box[3],
                "列表窗口离所属控件过远")
        require(controls.menu_region(rule,area,box,(u+w//2,v+h//2),origin+shape)==area,
                "独立列表无法按窗口位置还原")
    names = controls.option_names(obj)
    last = -1
    for label in names:
        field = "选项图_"+label
        template = ctx.img(obj,field+"_label")
        rects = controls.option_rects(img,template,label,ctx.threshold)
        require(len(rects)==1,f"{obj['name']} 的选项 {label} 不能唯一识别，请检查文字或框选整行")
        x,y,w,h = rects[0]
        require(y+h//2>last,"列表选项不按从上到下的顺序排列")
        if template is not None:
            require(tuple(rects[0])==xywh(props[field+"_rects"]["crop"]),label+" 位置不符")
        last = y+h//2
    return names


def read_curve(ctx,obj,img,box,project,comparisons=()):
    from velo import graph_samples,vision
    props = obj["props"]
    fx,fy,method = ctx._axes(obj,img,box)
    points = vision.curve_points(img,box,props["曲线颜色"],float(props["曲线颜色容差"]))
    require(len(points)>=3,"未取得有效曲线")
    pts = sorted((fx(x),fy(y)) for x,y in points)
    curve = {"x":[p[0] for p in pts],"y":[p[1] for p in pts]}
    data = graph_samples.samples(curve,props)
    result = {"axes":method,"color":props["曲线颜色"],"columns":len(pts),"samples":len(data["x"]),
              "coverage":round(len(pts)/box[2],3),"x":[float(pts[0][0]),float(pts[-1][0])]}
    for q in sorted({"峰位","峰值"} | {q for k,q,_,_ in comparisons if k==obj["id"]} | {q for flow in project["flow"]["drawflow"].values()
        for node in flow["data"].values() if node["name"]=="read_output" and node["data"].get("ref")==obj["id"]
        for q in node["data"].get("qtys",[])}):
        if q in graph_samples.CURVE:
            result[q] = len(graph_samples.output(data,q,props))
        else:
            result[q] = float(vision.curve_stats(curve["x"],curve["y"],q))
    return result
