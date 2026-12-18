"""Screenshot geometry, PNG embedding and InstrUser_VeloSpectra widget definitions."""
import base64
from io import BytesIO
import math
import re
from PIL import Image, ImageStat

def require(test, message):
    if not test:
        raise ValueError(message)


def fields(obj, required, optional=""):
    require(isinstance(obj, dict), "应为 JSON 对象")
    missing = set(required.split()) - obj.keys()
    extra = set(obj) - set((required + " " + optional).split())
    require(not missing, f"缺少字段 {sorted(missing)}")
    require(not extra, f"未知字段 {sorted(extra)}")


def no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"JSON 重复字段 {key}")
        obj[key] = value
    return obj


def nonempty(text):
    require(isinstance(text, str) and text.strip(), f"需要非空字符串，收到 {text!r}")
    return text.strip()


def items(record, field, required=False):
    values = record.get(field, [])
    require(isinstance(values, list) and (values or not required), field + " 应为列表，必填时至少提供一项")
    return values


def number(v):
    require(type(v) in (str, int, float) and re.fullmatch(
        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", str(v)) and math.isfinite(float(v)),
        f"无效数字 {v!r}")
    return float(v)


def frame(path):
    with Image.open(path) as im:
        require(im.format in ("PNG", "BMP", "JPEG", "WEBP") and im.width * im.height <= 40000000,
                "请提供原始窗口 PNG、BMP、WebP 或 JPEG，最多 4000 万像素")
        require(im.convert("RGBA").getchannel("A").getextrema()[0] == 255, "请避免透明窗口截图")
        return im.convert("RGB")


def png(img):
    buf = BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def rect(img, coords):
    require(isinstance(coords, list) and len(coords) == 4 and all(type(n) is int for n in coords),
            f"矩形需要四个整数 [x,y,w,h]，收到 {coords}")
    x,y,w,h = coords
    require(min(x,y) >= 0 and min(w,h) >= 3 and x+w <= img.width and y+h <= img.height,
            f"矩形越界或过小 {coords}，截图大小 {img.size}")
    return dict(x=x, y=y, w=w, h=h)


def tag(img, coords):
    area = rect(img, coords)
    x,y,w,h = coords
    crop = img.crop((x,y,x+w,y+h))
    require(ImageStat.Stat(crop.convert("L")).stddev[0] >= 1,
            f"标签 {coords} 缺少可识别纹理")
    return dict(rect=area, image=png(crop))


def shot(img, coords, field):
    t = tag(img, coords)
    return {field+"_label": t["image"], field+"_rects": {"crop": t["rect"]}}


def overlap(a,b):
    x,y,w,h = a
    u,v,s,t = b
    return x < u+s and u < x+w and y < v+t and v < y+h


def field_props(img, spec, input_field):
    prefix = "输入框位置" if input_field else "框位置"
    label = tag(img, spec["label"])
    box = rect(img, spec["box"])
    x,y = spec["label"][:2]
    u,v,w,h = spec["box"]
    require(not overlap(spec["label"], spec["box"]), spec["key"] + " 标签不能包含动态值框")
    return {"标签参考尺寸": dict(W=img.width,H=img.height), "标签图": label["image"], "标签识别方式":"图形匹配",
            prefix+"_rects": dict(label=label["rect"], box=box),
            prefix+"_offset": dict(dx=u-x, dy=v-y, w=w, h=h,
                                   ref=dict(x=x,y=y,W=img.width,H=img.height))}


def option_matrix(options):
    """Rows of names, either a rectangular array or a single semicolon-delimited string."""
    if isinstance(options, str):
        options = [line.replace("；", ";").split(";") for line in options.strip().splitlines()]
    require(isinstance(options, list) and options, "单选 options 需要二维数组或分号分列的多行文字")
    grid = []
    seen = set()
    for i, row in enumerate(options, 1):
        require(isinstance(row, list) and row and (not grid or len(row) == len(grid[0])),
                f"单选组第 {i} 行列数有误")
        cells = []
        for j, raw in enumerate(row, 1):
            name = nonempty(raw)
            require(len(name.splitlines()) == 1 and not re.search("[;；]", name),
                    f"单选组第 {i} 行第 {j} 列名称不能含分号或换行")
            require(name not in seen, "单选名称重复 "+name)
            seen.add(name)
            cells.append(name)
        grid.append(cells)
    require(len(seen) <= 100000, "单选项过多")
    return grid


def radio_props(img, s):
    fields(s,"key name type label box marker options","rows cols values")
    props = field_props(img, s, True)
    grid = option_matrix(s["options"])
    rows, cols = len(grid), len(grid[0])
    for k, n in (("rows", rows), ("cols", cols)):
        require(k not in s or type(s[k]) is int and s[k] == n, f"单选 {k} 与选项不一致，应为 {n}")
    # The desktop editor requires the base template, and the backend accepts its crop.
    props["选中标记图"] = tag(img, s["marker"])["image"]
    inside(s["marker"], s["box"])
    x,y,w,h = s["box"]
    u,v,m,n = s["marker"]
    require(w >= cols and h >= rows, "单选范围小于行列数")
    # Exact same floor-rounded cell boundaries as InstrUser_VeloSpectra controls.radio_cells.
    for base,span,pos,size,count in ((x,w,u,m,cols),(y,h,v,n,rows)):
        require(any(base+i*span//count <= pos and pos+size <= base+(i+1)*span//count
                    for i in range(count)), "选中标记跨越分格，请核对整组范围")
    props.update({"数据类型":"单选", "行数":str(rows), "列数":str(cols),
                  "选项":"\n".join("; ".join(row) for row in grid),
                  "回读校验":"是", "允许读取当前值":"是", "读取方式":"单次读取"})
    return props


def scale_props(img, s, props, prefix):
    if "scale" not in s:
        props["数值模式"] = "比例"
        return
    scale = s["scale"]
    require(isinstance(scale,dict), "scale 需要 ticks 或 left、right")
    if "ticks" in scale:
        fields(scale, "ticks")
        coords = scale["ticks"]
        tick = tag(img, coords)
        x,y,w,h = coords
        u,v,bw,bh = s["box"]
        require(y+h <= v or y >= v+bh, "刻度区须在行程上方或下方，不能包含轨道")
        require(x <= u+bw*.12 and x+w >= u+bw*.88, "刻度区没有覆盖左右端")
        require(not overlap(coords,s["label"]), "刻度区与定位标签重叠")
        props["数值模式"] = "自动读取刻度"
        props["行程刻度图"] = tick["image"]
        props[prefix+"_rects"]["scale"] = tick["rect"]
        props[prefix+"_ticks"] = {"scale":dict(dx=x-s["label"][0],dy=y-s["label"][1],w=w,h=h)}
    else:
        fields(scale,"left right")
        require(number(scale["left"]) != number(scale["right"]), "刻度左右端值不能相同")
        props.update({"数值模式":"手动填写范围","左端值":str(scale["left"]),"右端值":str(scale["right"])})


def bar_props(img,s,props,prefix):
    require(("thumb" in s) != ("fill" in s),"滑块或进度条须提供 thumb 或 fill 之一")
    w,h = s["box"][2:]
    require(w > h, "需要完整横向行程")
    if "thumb" in s:
        thumb = s["thumb"]
        props.update(shot(img,thumb,"滑块图"))
        inside(thumb,s["box"])
        require(w > thumb[2],"滑块手柄不能覆盖整个行程")
        props["识别方式"] = "滑块图形"
    else:
        require(isinstance(s["fill"],str) and re.fullmatch("#[0-9a-fA-F]{6}",s["fill"]),
                "填充色 fill 需要 #RRGGBB")
        props.update({"识别方式":"填充颜色","填充颜色":s["fill"]})
    scale_props(img, s, props, prefix)
    return props


def check_value(props, v):
    require(type(v) in (int,float,str) and str(v).strip(), "需要明确的输入值")
    if props["数据类型"] == "滑块":
        mode = props.get("数值模式") or "比例"
        n = number(v)
        if mode == "手动填写范围":
            lo,hi = sorted(number(props[k]) for k in ("左端值","右端值"))
            require(lo <= n <= hi, f"滑块目标 {v} 超出范围 {lo} 到 {hi}")
        elif mode == "比例":
            require(0 <= n <= 1, "比例模式滑块只接受 0 到 1")
        else:
            require(mode == "自动读取刻度", "未知滑块数值模式")
    if props["数据类型"] == "单选":
        # Older projects used one option per line.
        grid = option_matrix(props["选项"]) if re.search("[;；]",props["选项"]) else None
        names = [n for row in grid for n in row] if grid else [s.strip() for s in props["选项"].splitlines()]
        require(str(v).strip() in names, f"输入值 {v} 不在单选组选项中")
        return str(v).strip()
    if props["数据类型"] == "下拉":
        require(str(v) in props["选项"].splitlines(), "待写入值不在下拉选项中")
    if props["数据类型"] == "数字":
        n = number(v)
        require(float(props.get("最小值", "-inf")) <= n <= float(props.get("最大值", "inf")),
                f"值 {v} 超出标定范围")
        if "步进值" in props:
            delta = (n - float(props.get("最小值",0))) / float(props["步进值"])
            require(abs(delta-round(delta)) < 1e-7, f"值 {v} 不在标定步进上")
    return str(v)


def input_props(img, spec, folder):
    if spec.get("type") == "单选":
        return radio_props(img, spec)
    if spec.get("type") in ("下拉","滑块"):
        return advanced_input(img, spec, folder)
    fields(spec, "key name label box", "type confirm min max step values")
    kind = spec.get("type", "数字")
    require(kind in ("数字", "文本"), "输入支持数字或文本")
    props = field_props(img, spec, True)
    props.update({"数据类型": kind, "回读校验":"是","允许读取当前值":"是","读取方式":"单次读取"})
    for key, prop in (("min","最小值"), ("max","最大值"), ("step","步进值")):
        if key in spec:
            n = number(spec[key])
            require(kind == "数字" and (key != "step" or n > 0), f"无效的 {key}")
            props[prop] = str(spec[key])
    require(float(props.get("最小值", "-inf")) <= float(props.get("最大值", "inf")), "上下限颠倒")
    confirm = spec.get("confirm","不确认")
    if isinstance(confirm, list):
        props.update(shot(img, confirm, "确认按钮"))
        require(not overlap(confirm, spec["box"]), "确认按钮与输入区重叠")
        confirm = "按钮命令"
    require(confirm in ("回车","Tab","不确认","按钮命令") and
            (confirm != "按钮命令" or "确认按钮_label" in props), "确认方式错误，按钮命令须提供按钮矩形")
    props["确认方式"] = confirm
    return props


def output_props(img, spec):
    if spec.get("type")=="进度条":
        fields(spec,"key name type label box","thumb fill scale")
        props = field_props(img,spec,False)
        props.update({"形式":"进度条","采样方式":"流程","读取方式":"单次读取","稳定判据":"不判断"})
        return bar_props(img,spec,props,"框位置")
    if spec.get("type")=="谱图":
        return curve_output(img, spec)
    fields(spec, "key name", "label box type colors")
    kind = spec.get("type", "数字")
    require(kind in ("数字","文本","多行文本","最后一行","指示灯","页面状态"), "未知输出形式")
    props = {"形式":"输出框","数据类型":"数字","采样方式":"流程","读取方式":"单次读取","稳定判据":"不判断"}
    if kind == "页面状态":
        fields(spec, "key name type")
        props["形式"] = kind
        return props
    require("label" in spec and "box" in spec, "输出需要 label 与 box")
    props.update(field_props(img, spec, False))
    if kind == "指示灯":
        colors = spec.get("colors")
        require(isinstance(colors,dict) and colors and all(
            isinstance(c,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",c) for c in colors.values()),
            "指示灯需要实测颜色表，例如 {\"亮\":\"#2ECC40\"}")
        props["形式"] = kind
        props["颜色列表"] = [dict(label=nonempty(k),color=c) for k,c in colors.items()]
        props["颜色容差"] = "25"
    else:
        require("colors" not in spec, "只有指示灯能设颜色表")
        if kind != "数字":
            props.update({"数据类型":"文本","文本模式":"单行文本" if kind=="文本" else kind})
    return props



def inside(area, region):
    x,y,w,h = area
    a,b,u,v = region
    require(a <= x and b <= y and x+w <= a+u and y+h <= b+v,
            f"区域 {area} 不在 {region} 中")


def crop(img, coords):
    rect(img, coords)
    x,y,w,h = coords
    return img.crop((x,y,x+w,y+h))


def menu_steps(page, spec, folder):
    fields(spec, "key name rect steps", "action")
    actions = ("单击","悬停","右键","双击")
    require(spec.get("action","单击") in actions,"不支持的菜单入口操作")
    steps = []
    rows = items(spec,"steps",True)
    for i,s in enumerate(rows):
        fields(s,"image rect separate","panel class text method action")
        source = frame(folder/nonempty(s["image"]))
        standalone = s["separate"]
        require(type(standalone) is bool, "separate 应为布尔值")
        last = i==len(rows)-1
        action = s.get("action","单击" if last else "悬停")
        require(action in actions and not (last and action=="悬停"), "菜单末级必须是点击操作")
        method = s.get("method","图像匹配")
        require(method in ("图像匹配","区域 OCR"),"菜单识别方式无效")
        label = s.get("text","")
        require(isinstance(label,str) and (method!="区域 OCR" or label.strip()),"菜单 OCR 需要完整文字")
        props = shot(source,s["rect"],"菜单项")
        if standalone:
            require("panel" not in s,"独立菜单请提供完整菜单窗口截图，不指定 panel")
        else:
            require(source.size==page.size and "panel" in s and "class" not in s,
                    "页内菜单需要同尺寸展开图和 panel")
            props.update(shot(source,s["panel"],"菜单范围"))
            inside(s["rect"],s["panel"])
            require(crop(source,s["rect"]).tobytes()!=crop(page,s["rect"]).tobytes(),
                    "展开前已存在相同的菜单项，不能点击背景")
        steps.append(dict(name="菜单路径", props=props, frame=png(source), separate=standalone,
                          windowClass=nonempty(s["class"]) if "class" in s else "",
                          text=label.strip(), action=action, method=method))
    return steps


def advanced_input(img,s,folder):
    slider = s["type"]=="滑块"
    fields(s,"key name type label box "+("" if slider else "list"),
           "values "+("mode confirm thumb fill scale tolerance" if slider else "trigger"))
    props = field_props(img,s,True)
    props.update({"数据类型":s["type"],"回读校验":"是","允许读取当前值":"是",
                  "读取方式":"单次读取","确认方式":"不确认"})
    x,y,w,h = s["box"]
    if slider:
        mode = s.get("mode","拖动")
        require(mode in ("点击","拖动"),"滑块 mode 应为点击或拖动")
        require(mode != "拖动" or "thumb" in s, "拖动模式必须框选手柄 thumb")
        props["输入方式"] = mode
        bar_props(img,s,props,"输入框位置")
        if "tolerance" in s:
            require(number(s["tolerance"])>=0,"回读误差不能为负数")
            props["回读误差"] = str(s["tolerance"])
        if isinstance(s.get("confirm"),list):
            props.update(shot(img,s["confirm"],"确认按钮"))
            require(not overlap(s["confirm"],s["box"]),"确认按钮不能覆盖滑块")
            props["确认方式"]="按钮命令"
        else:
            require(s.get("confirm","不确认")=="不确认","滑块确认方式仅允许不确认或按钮矩形")
        return props
    props["输入框位置_rects"]["trigger"] = rect(img,s.get("trigger",s["box"]))
    data = s["list"]
    fields(data,"image rect separate options","origin variants widths")
    panel = frame(folder/nonempty(data["image"]))
    separate = data["separate"]
    require(type(separate) is bool,"列表 separate 应为布尔值")
    area_rect = data["rect"]
    if "variants" in data or "widths" in data:
        area_rect = fit_list(folder,panel,data)
    listing = crop(panel,area_rect)
    u,v,a,b = area_rect
    area = dict(w=a,h=b,refW=w,refH=h,separate=separate)
    if separate:
        org = data.get("origin")
        require(isinstance(org,list) and len(org)==2 and all(type(i) is int for i in org),
                "独立列表须提供左上角在所属页面的坐标 origin")
        area.update(menuX=u,menuY=v,menuW=panel.width,menuH=panel.height)
        u += org[0]
        v += org[1]
    else:
        require(img.size==panel.size and "origin" not in data,"页内列表应与所在页同尺寸且不指定 origin")
        require(crop(img,area_rect).tobytes()!=listing.tobytes(),"列表展开前后没有变化")
        props["输入框位置_rects"]["menu"] = rect(panel,area_rect)
    area.update(dx=u-x,dy=v-y)
    props.update({"展开列表范围":area,"列表预览图":png(listing)})
    labels = []
    regions = []
    for option in items(data,"options",True):
        if isinstance(option,dict):
            fields(option,"name rect")
            label = nonempty(option["name"])
            r = option["rect"]
            props.update(shot(listing,r,"选项图_"+label))
            require(not regions or regions[-1][1]+regions[-1][3]<=r[1], "选项矩形重叠或顺序错误")
            regions.append(r)
        else:
            label = nonempty(option)
        require(len(label.splitlines())==1 and label not in labels, f"重复或无效的下拉项 {label}")
        labels.append(label)
    props["选项"] = "\n".join(labels)
    return props


def curve_color(plot):
    # Find a coloured trace spanning most columns, not markers, labels, or grid lines.
    tracks = {}
    for x in range(plot.width):
        for y in range(plot.height):
            c = plot.getpixel((x,y))
            if max(c)-min(c) >= 48:
                tracks.setdefault(c,set()).add(x)
    ordered = sorted(tracks, key=lambda c:len(tracks[c]),reverse=True)
    require(ordered and len(tracks[ordered[0]])>=max(3,plot.width*.40),
            "缺少占主导的彩色曲线，请明确 color")
    first = ordered[0]
    require(not any(len(tracks[c])>len(tracks[first])*.40 and math.dist(c,first)>55 for c in ordered[1:]),
            "图上有多条曲线，请提供目标 color")
    return "#%02x%02x%02x"%first


def curve_output(img,s):
    fields(s,"key name type label box","ranges ticks color tolerance samples xscale yscale compare")
    props = field_props(img,s,False)
    points = s.get("samples",1024)
    require(type(points) is int and 1<=points<=100000,"采样点数应为 1 至 100000 的整数")
    color = s.get("color","auto")
    if color=="auto":
        color = curve_color(crop(img,s["box"]))
    require(isinstance(color,str) and re.fullmatch("#[0-9a-fA-F]{6}",color),"曲线颜色格式应为 #RRGGBB")
    tol = number(s.get("tolerance",10 if s.get("color","auto")=="auto" else 40))
    require(0 < tol <= 100,"颜色容差超出范围")
    props.update({"形式":"谱图","采样方式":"流程","数据类型":"数字","曲线颜色":color,
                  "曲线颜色容差":str(tol),"X采样点数":str(points)})
    for axis in "XY":
        scale = s.get(axis.lower()+"scale","线性")
        require(scale in ("线性","对数"), "坐标轴类型无效")
        props[axis+"轴类型"] = scale
    require(("ranges" in s)!=("ticks" in s),"谱图须在 ticks 和 ranges 之间选一项")
    if "ranges" in s:
        rng = items(s,"ranges",True)
        require(len(rng)==4, "ranges 需要 X左、X右、Y下、Y上")
        props["坐标轴"] = "手动填写范围"
        for i,axis in enumerate("XY"):
            lo,hi = map(number,rng[2*i:2*i+2])
            require(lo!=hi and (props[axis+"轴类型"]!="对数" or min(lo,hi)>0),"轴区间无效")
            props.update({axis+"最小":str(lo),axis+"最大":str(hi)})
    else:
        props.update({"坐标轴":"自动读取刻度","框位置_ticks":{}})
        ticks = s["ticks"]
        fields(ticks,"x y")
        x,y = s["label"][:2]
        for axis,r in ticks.items():
            meta = tag(img,r)
            props[axis.upper()+"刻度图"] = meta["image"]
            props["框位置_rects"][axis+"t"] = meta["rect"]
            props["框位置_ticks"][axis+"t"] = dict(dx=r[0]-x,dy=r[1]-y,w=r[2],h=r[3])
    return props

def fit_list(folder,panel,spec):
    """Pick a text crop that yields the complete ordered labels in *every* observed state."""
    try:
        from velo import vision
    except ImportError as exc:
        raise ValueError("多状态下拉列表需要 --backend 及项目依赖") from exc
    names = items(spec,"options",True)
    require(all(isinstance(n,str) and n==nonempty(n) for n in names), "多状态列表需要完整文字数组")
    frames = [panel]+[frame(folder/nonempty(f)) for f in items(spec,"variants")]
    require(all(f.size==panel.size for f in frames),"下拉状态截图尺寸不同")
    rect(panel,spec["rect"])
    x,y,width,height = spec["rect"]
    attempts = [width]+items(spec,"widths")
    require(len(attempts)<=10 and all(type(w) is int and 3<=w<=width for w in attempts),
            "候选宽度最多 9 个，不能超出原始列表")
    for w in dict.fromkeys(attempts):
        r = [x,y,w,height]
        for img in frames:
            rows = vision.ocr_boxes(vision.decode_image(png(crop(img,r))),2.0)
            if any(" " in option for option in names):
                rows = vision.option_rows(rows)
            confident = sorted(((b[1]+b[3]/2,t.strip()) for t,b,score in rows if score>=.6))
            if [t for _,t in confident]!=names:
                break
        else:
            return r
    raise ValueError("无法在所有选中状态唯一识别完整列表，请核对选项、行数和范围，或重新采集")
