"""Compile structured experiment steps into InstrUser_VeloSpectra Drawflow. No device I/O."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import re
from uuid import uuid4

from calibration import fields, items, nonempty, number, require
from velo import engine as eng, data_ops, registers


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,55}",value),
            f"无效标识 {value!r}")
    return value


def positive(n, label):
    require(type(n) is int and 0 < n <= 2**53-1, label+"必须是正整数")
    return n


def literal(value):
    if type(value) is bool:
        return "开启" if value else "关闭"
    if type(value) in (float,int):
        number(value)
        return str(value)
    require(isinstance(value,(str,list)), "值必须是数值、文本、布尔、数组或表格")
    return value


def is_wire(value):
    return isinstance(value,str) and value.startswith("$")


def make_register(builder,r):
    fields(r,"key name type initial","init note columns fixed")
    kind = r["type"]
    require(kind in ("数值","文本","布尔","数值数组","数值表格"),"未知寄存器类型")
    init = r.get("init",registers.MODES[0])
    require(init in registers.MODES,"未知寄存器初始化方式")
    value = r["initial"]
    props = {"数据类型":kind,"初始化方式":init,"备注":r.get("note","")}
    require(isinstance(props["备注"],str),"寄存器备注应为文本")
    if kind in ("数值数组","数值表格"):
        require(isinstance(value,list) and type(r.get("fixed",False)) is bool,"数组或表格初值及尺寸模式有误")
        require(not r.get("fixed") or value,"固定尺寸需要非空初值")
        props["尺寸模式"]="固定尺寸" if r.get("fixed") else "动态尺寸"
        if kind=="数值表格":
            require(not value or isinstance(value[0],list),"表格需要二维数组")
            width=positive(r.get("columns",len(value[0]) if value else 1),"列数")
            require(width<=registers.LIMIT and (not value or width==len(value[0])),"表格列数不符")
            props["列数"]=str(width)
    else:
        require("fixed" not in r and not isinstance(value,list),"标量不能指定尺寸或数组")
    require(kind=="数值表格" or "columns" not in r,"列数仅用于表格")
    return builder.add("register",r,初始值=literal(value),**props)


def register_op(b,op,arg):
    write = op!="get"
    if isinstance(arg,str) and not write:
        arg={"ref":arg}
    if isinstance(arg,list) and write:
        require(len(arg)==2,"写寄存器需要 [key,值]")
        arg={"ref":arg[0],"value":arg[1]}
    fields(arg,"ref value" if write else "ref","access index row column")
    obj=b.get(arg["ref"],"register")
    access=arg.get("access","整体")
    if op=="append":
        require("access" not in arg,"append 自动选择追加方式")
        access="追加行" if obj["props"]["数据类型"]=="数值表格" else "追加元素"
    data=dict(ref=obj["id"],access=access)
    bindings={}
    if write:
        value=arg["value"]
        if is_wire(value):
            data["src"]="连入的值"
            bindings[0]=value
        else:
            data.update(src="固定值",value=literal(value))
    axes=registers.AXES.get(access,())
    require(set(axes)==(arg.keys() & {"index","row","column"}),f"{access} 下标应为 {axes}")
    for i,k in enumerate(axes,int(write)):
        if is_wire(arg[k]):
            data[k+"Src"]="数据输入"
            bindings[i]=arg[k]
        else:
            data[k+"Src"]="固定值"
            data[k]=str(positive(arg[k],"索引"))
    return ("reg_set" if write else "reg_get"),data,bindings


def operation(arg):
    fields(arg,"op args","kind resultType timer")
    op=nonempty(arg["op"])
    matches=[kind for kind,ops in data_ops.OPS.items() if op in ops and ("kind" not in arg or arg["kind"]==kind)]
    require(len(matches)==1, f"数据处理 {op} 不存在或不唯一，同名操作请指定 kind")
    kind=matches[0]
    d={"op":op}
    if "resultType" in arg:
        require(kind=="select_value","仅选择器接受 resultType")
        d["resultType"]=arg["resultType"]
    if "timer" in arg:
        require(op in ("启动计时器","读取计时器"),"timer 只用于计时器")
        d["timer"]=nonempty(arg["timer"])
    types=data_ops.spec(kind,d)[2]
    args=items(arg,"args")
    require(len(args)==len(types),f"{op} 需要 {len(types)} 个参数")
    bindings={}
    for i,v in enumerate(args):
        if is_wire(v):
            bindings[i]=v
        else:
            require(types[i][1] not in ("数值数组","数值表格"),"整组数据请使用 const 或 get 节点")
            d["fixed"+str(i)]=True
            d["arg"+str(i)]=literal(v)
    data_ops.validate(kind,d,bindings)
    return kind,d,bindings


class Diagram:
    def __init__(self,builder):
        self.b=builder
        self.nodes={}
        self.named={}
        self.flow_errors={}
        self.handlers=set()
        self.used=set()
        self.monitor=False
        self.layout={}
        self.constants=set()
        self.back_edges=[]

    def add(self,kind,d,x,y):
        if kind in eng.FAILABLE:
            d.setdefault("errmon","errorFlow")
        n=len(self.nodes)+1
        node={"id":n,"name":kind,"data":d,"class":kind,"html":"","typenode":False}
        ni=eng.EXEC_IN[kind]+len(eng.din_names(node))
        no=len(eng.OUTS[kind])+len(eng.dout_names(node))+int(bool(eng.error_port(node)))
        for side,size in (("input",ni),("output",no)):
            node[side+"s"]={f"{side}_{i+1}":{"connections":[]} for i in range(size)}
        key=str(n)
        self.nodes[key]=node
        self.layout[key]=(x,y)
        return key

    def connect(self,a,out,b,inp=1):
        op,ip=f"output_{out}",f"input_{inp}"
        src=self.nodes[a]["outputs"]
        dst=self.nodes[b]["inputs"]
        require(op in src and ip in dst,f"连线端口越界 #{a}.{out} → #{b}.{inp}")
        if inp==1 and eng.EXEC_IN[self.nodes[b]["name"]]:
            require(not src[op]["connections"],"流程出口重复连接")
        src[op]["connections"].append(dict(node=b,output=ip))
        dst[ip]["connections"].append(dict(node=a,input=op))

    def join(self,ends,target):
        for src,port in ends:
            self.connect(src,port,target)

    def wire(self,value,env,target,index):
        match=re.fullmatch(r"\$([a-zA-Z][A-Za-z0-9_-]*)(?:\.([1-9][0-9]*))?",value)
        require(match and match[1] in env,f"数据来源 {value} 不可用，检查执行次序和分支作用域")
        src=env[match[1]]
        position=int(match[2] or 1)
        n=self.nodes[src]
        require(position<=len(eng.dout_names(n)),f"{value} 数据端口不存在")
        self.connect(src,len(eng.OUTS[n["name"]])+position,target,index+eng.EXEC_IN[self.nodes[target]["name"]]+1)
        self.used.add(src)

    def condition(self,rule,bindings,allow_wire=True):
        def ref(key):
            if is_wire(key):
                require(allow_wire,"监控条件不允许引用流程数据线，请使用寄存器")
                require(len(bindings)<8,"条件数据入口最多 8 个")
                bindings[len(bindings)]=key
                return "@"+str(len(bindings))
            kind=self.b.refs.get(nonempty(key),(None,))[0]
            require(kind in ("register","output"),f"条件 {key} 需要寄存器或输出参数")
            return self.b.get(key,kind)["id"]
        if isinstance(rule,dict):
            require(len(rule)==1 and next(iter(rule)) in ("all","any"),"条件组使用 all 或 any")
            k=next(iter(rule))
            return dict(logic="且" if k=="all" else "或",
                        items=[self.condition(s,bindings,allow_wire) for s in items(rule,k,True)])
        require(isinstance(rule,list) and len(rule) in (3,4),"条件需要 [来源,比较符,值,可选容差]")
        left,cmp,right=rule[:3]
        leaf=dict(ref=ref(left),cmp={">=":"≥","<=":"≤","!=":"≠","==":"="}.get(cmp,cmp))
        if isinstance(right,dict):
            fields(right,"ref")
            leaf.update(rhs="输出参数",ref2=ref(right["ref"]))
        elif is_wire(right):
            leaf.update(rhs="输出参数",ref2=ref(right))
        else:
            leaf.update(rhs="预设值",value=literal(right))
        if len(rule)==4:
            require(number(rule[3])>=0 and leaf["cmp"] in ("≥","≤",">","<","=","≠"),"容差必须是非负数，且只用于数值比较")
            leaf["tolerance"]=str(rule[3])
        return leaf

    def group(self,rule,bindings,allow_wire=True):
        test=self.condition(rule,bindings,allow_wire)
        return test if "items" in test else dict(logic="且",items=[test])

    def action(self,op,arg,depth):
        d,ports={},{}
        if op in ("write","append","get"):
            return register_op(self.b,op,arg)
        if op=="process":
            return operation(arg)
        if op=="calc":
            require(isinstance(arg,list) and len(arg)>=2,"calc 需要运算名和参数")
            func={"+":"加 A+B","-":"减 A−B","*":"乘 A×B","/":"除 A÷B","%":"取余数 A÷B","^":"乘方 A^B"}.get(arg[0],arg[0])
            require(func in eng.CALC and len(arg)==1+eng.CALC[func][0],f"计算 {func} 或其参数数目有误")
            d["op"]=func
            for j,v in enumerate(arg[1:]):
                if is_wire(v):
                    ports[j]=v
                else:
                    number(v)
                    d["ab"[j]]=str(v)
            kind="calc"
        elif op=="loop":
            fields(arg,"body","count lists combo")
            if "count" in arg:
                require(not ({"lists","combo"} & arg.keys()),"固定循环不能同时指定参数列表")
                d.update(mode="固定次数",n=str(positive(arg["count"],"循环次数")))
            else:
                refs=[self.b.get(k,"input") for k in items(arg,"lists",True)]
                combo=arg.get("combo","配对")
                require(combo in ("配对","组合"),"列表循环模式无效")
                if combo=="配对":
                    require(len({len(r.get("values",[])) for r in refs})==1,"配对列表长度必须相同，避免漏点")
                d.update(mode="列表模式",combo=combo,refs=[r["id"] for r in refs])
            kind="loop"
        elif op in ("while","if","until"):
            if op=="if":
                fields(arg,"cond then","else")
                kind="branch"
            else:
                fields(arg,"cond body timeout" if op=="while" else "cond timeout",
                       "sense" if op=="while" else "")
                limit=number(arg["timeout"])
                require(limit>=0 if op=="while" else limit>0,"无效超时秒数")
                d["max"]=str(limit)
                if op=="while":
                    kind="while"
                    d["sense"]=arg.get("sense","成立时继续")
                else:
                    kind="wait"
                    d["mode"]="满足条件"
            d["cond"]=self.group(arg["cond"],ports)
            d["nin"]=len(ports)
        elif op in ("stop","break"):
            require(arg is True and (op=="stop" or depth>0),"stop 或 break 需要 true，break 仅用于循环体")
            kind=op
        elif op=="const":
            fields(arg,"type value")
            d.update(valueType=arg["type"],value=literal(arg["value"]))
            eng.constant_value(d)
            kind="const"
        elif op=="set" and isinstance(arg,list) and len(arg)==2 and (is_wire(arg[1]) or isinstance(arg[1],dict)):
            o=self.b.get(arg[0],"input")
            require("reviewPage" not in o,"输入确认方式待核实")
            if is_wire(arg[1]):
                d.update(src="数据输入")
                ports[0]=arg[1]
            else:
                fields(arg[1],"list")
                require(arg[1]["list"] in ("当前循环的列表值","列表下一个值"),"无效的列表取值方式")
                d["src"]=arg[1]["list"]
            d.update(ref=o["id"],verify=True)
            kind="set_input"
        else:
            kind,d=self.b.action({op:arg})
        return kind,d,ports

    def row(self,arg,ends,env,x,y):
        """Expand an inline table row without leaking synthetic names to the plan."""
        if isinstance(arg,dict):
            fields(arg,"ref value")
            arg=[arg["ref"],arg["value"]]
        if not (isinstance(arg,list) and len(arg)==2 and isinstance(arg[1],list) and any(map(is_wire,arg[1]))):
            return arg,ends,env,x
        ref,entries=arg
        obj=self.b.get(ref,"register")
        require(obj["props"].get("数据类型")=="数值表格","内联数据行只能追加到数值表格")
        width=registers.width(obj,[])
        require(not width or width==len(entries),f"内联数据行必须有 {width} 列")
        prior={}
        for i,v in enumerate(entries,1):
            spec={"op":"创建数组","args":[1,v]} if i==1 else {"op":"插入元素","args":["$prior",i,v]}
            kind,data,bindings=operation(spec)
            node=self.add(kind,data,x,y)
            for slot,source in bindings.items():
                self.wire(source,prior if i>1 and slot==0 else env,node,slot)
            self.join(ends,node)
            ends=[(node,1)]
            prior={"prior":node}
            x+=1
        return [ref,"$prior"],ends,prior,x

    def sequence(self,steps,ends,env,x,y,depth=0):
        """Keep a branch-local environment. Only guaranteed results can leave a branch."""
        env=dict(env)
        bottom=y+int(bool(steps))
        for step in steps:
            require(ends,"停止或跳出之后仍有不可达的步骤")
            require(isinstance(step,dict),"步骤应为对象")
            keys=set(step)-{"as","onError"}
            require(len(keys)==1,"每步只能有一个操作，另可指定 as 和 onError")
            op=keys.pop()
            arg=step[op]
            inputs=env
            if op=="append":
                arg,ends,inputs,x=self.row(arg,ends,env,x,y)
            kind,d,ports=self.action(op,arg,depth)
            recovery=step.get("onError")
            if "onError" in step:
                require(kind in eng.FAILABLE,f"{op} 不支持错误处理")
                if isinstance(recovery,str):
                    require(not self.monitor and recovery in self.flow_errors,"缺少流程触发监控器或从监控中调用了监控器")
                    d["errmon"]=self.flow_errors[recovery]
                    self.handlers.add(recovery)
                else:
                    items(step,"onError",True)
            key=self.add(kind,d,x,y)
            for slot,source in ports.items():
                self.wire(source,inputs,key,slot)
            label=identifier(step["as"]) if "as" in step else None
            if label and not self.monitor:
                names=self.named
                require(label not in names,"重复的步骤别名 "+label)
                names[label]=key
            if label and self.monitor:
                require(label not in env,"监控分支内步骤重名 "+label)
            if kind=="const":
                require(label,"常数需要 as 别名")
                self.constants.add(key)
                env[label]=key
                self.layout[key]=(x,bottom)
                bottom+=1
                x+=1
                continue
            self.join(ends,key)
            ends=[(key,1)]
            x+=1
            if kind in ("stop","break"):
                ends=[]
            elif kind=="branch":
                yes,r1,b1=self.sequence(items(arg,"then",True),ends,env,x,y,depth)
                no,r2,b2=self.sequence(items(arg,"else"),[(key,2)],env,x,max(b1,bottom),depth)
                ends=yes+no
                x,bottom=max(r1,r2),max(b1,b2)
            elif kind in ("loop","while"):
                body_env=dict(env)
                if label:
                    body_env[label]=key
                back,x,bottom=self.sequence(items(arg,"body",True),ends,body_env,x,bottom,depth+1)
                self.join(back,key)
                self.back_edges.extend((source,port,key,bottom) for source,port in back)
                ends=[(key,2)]
            if isinstance(recovery,list):
                alt,right,bottom=self.sequence(recovery,[(key,eng.error_port(self.nodes[key]))],
                                               env,self.layout[key][0]+1,bottom,depth)
                x=max(x,right)
                ends.extend(alt)
            else:
                alt=[]
            if label and kind not in ("loop","while") and not alt:
                env[label]=key
        return ends,x,bottom

    def monitor_node(self,m):
        fields(m,"handle limit","when page from to flowError error over")
        require(len(m.keys() & {"when","page","flowError","error"})==1,"监控器必须指定一个触发来源")
        d={"max":str(positive(m["limit"],"最大触发次数"))}
        if "when" in m or "page" in m:
            require("from" in m and "to" in m,"普通监控必须指定 from 和 to")
            d.update(mtype="普通监控")
            if "when" in m:
                d.update(trig="满足条件",cond=self.group(m["when"],{},False))
            else:
                d.update(trig="页面出现",page=self.b.get(m["page"],"page")["id"])
        else:
            require(not m.keys() & {"from","to"},"报错监控不指定区间")
            d.update(mtype="报错")
            if "error" in m:
                d.update(trig="报错对象",err=self.b.get(m["error"],"error")["id"])
            else:
                d.update(trig="流程触发")
        key=self.add("monitor",d,0,0)
        if "flowError" in m:
            alias=identifier(m["flowError"])
            require(alias not in self.flow_errors,"流程触发监控器别名重复")
            self.flow_errors[alias]=key
        return key,m

    def compile(self,flow):
        if isinstance(flow,list):
            flow={"steps":flow}
        fields(flow,"steps","monitors interval")
        interval=number(flow.get("interval",1))
        require(.5<=interval<=60,"步骤间隔应在 0.5 到 60 秒之间")
        start=self.add("start",{},0,0)
        monitors=[self.monitor_node(m) for m in items(flow,"monitors")]
        ends,right,bottom=self.sequence(items(flow,"steps"),[(start,1)],{},1,0)
        if ends:
            self.join(ends,self.add("end",{},right,0))
        self.monitor=True
        for key,m in monitors:
            d=self.nodes[key]["data"]
            if "from" in m:
                for k in ("from","to"):
                    name=identifier(m[k])
                    require(name in self.named,"无效的监控边界 "+name)
                    d[k]=self.named[name]
            self.layout[key]=(0,bottom)
            ok,r1,b1=self.sequence(items(m,"handle",True),[(key,1)],{},1,bottom)
            over=items(m,"over",True) if "over" in m else ([{"stop":True}] if ok else [])
            limit,r2,b2=self.sequence(over,[(key,2)],{},1,b1)
            require(ok or limit,"监控两路均停止，至少保留一条到监控结束的路径")
            self.join(ok+limit,self.add("monitor_end",{},max(r1,r2),bottom))
            bottom=b2
        require(not self.constants-self.used,"存在未接入数据线的常数")
        require(self.handlers==self.flow_errors.keys(),"存在未使用的流程触发监控器")
        self.arrange()
        return dict(data=self.nodes,step_interval_s=interval)

    def arrange(self):
        heights={}
        for key,(_,row) in self.layout.items():
            n=self.nodes[key]
            height=max(len(n["outputs"]),len(n["inputs"]))
            heights[row]=max(heights.get(row,0),170+height*30)
        # Reserve independent horizontal tracks outside node rectangles for long
        # data wires, returning loops and branches that cross other steps.
        tracks={}
        routed=[]
        backs={(a,p,b):r-1 for a,p,b,r in self.back_edges}
        for src,(x,row) in self.layout.items():
            for port,out in self.nodes[src]["outputs"].items():
                p=int(port.split("_")[1])
                for c in out["connections"]:
                    dst=c["node"]
                    dx,dr=self.layout[dst]
                    if dx==x+1 and abs(row-dr)<=1:
                        continue
                    line=backs.get((src,p,dst),max(row,dr))
                    spans=tracks.setdefault(line,[])
                    lo,hi=sorted((x,dx))
                    lane=next((i for i,span in enumerate(spans)
                               if all(hi<a or lo>b for a,b in span)),len(spans))
                    if lane==len(spans):
                        spans.append([])
                    spans[lane].append((lo,hi))
                    routed.append((src,dst,c,line,lane))
        y={0:80}
        for row in range(max(heights)+1):
            y[row+1]=y[row]+heights.get(row,240)+18*len(tracks.get(row,[]))
        for key,(col,row) in self.layout.items():
            self.nodes[key].update(pos_x=80+col*270,pos_y=y[row])
        for src,dst,c,line,lane in routed:
            node=self.nodes[src]
            target=self.nodes[dst]
            sy=y[line]+heights.get(line,240)-40+18*lane
            sx=node["pos_x"]+202+(lane%3)*9
            tx=target["pos_x"]-30-(lane%3)*9
            points=[(sx,node["pos_y"]+72),(sx,sy),(tx,sy),(tx,target["pos_y"]+72)]
            c["points"]=[dict(pos_x=px,pos_y=py) for px,py in points]


def apply_plan(builder,cfg,spec):
    modules=cfg["flow"]["drawflow"]
    for reg in items(spec,"registers"):
        cfg.setdefault("registers",[]).append(make_register(builder,reg))
    registers.definitions(cfg)
    flows=spec.get("flows",{"Main flow":[]})
    require(isinstance(flows,dict) and flows,"flows 必须为非空映射")
    schema=2
    for name,flow in flows.items():
        require(nonempty(name)==name and name not in ("__proto__","constructor","prototype",eng.MAIL_FLOW)
                and not re.search("[<>]",name) and name not in modules,"流程名重复或不支持 "+name)
        module=Diagram(builder).compile(flow)
        modules[name]=module
        for n in module["data"].values():
            if n["name"] in ("reg_get","reg_set") and (n["data"]["access"]!="整体" or
                    n["data"]["errmon"]!="errorFlow" or n["outputs"][f"output_{eng.error_port(n)}"]["connections"]):
                schema=max(schema,3)
            if n["name"] in data_ops.OPS:
                schema=5
            if n["name"]=="const" and n["data"].get("valueType") in ("数值数组","数值表格"):
                schema=max(schema,4)
    cfg["schema_version"]=max(schema,cfg.get("schema_version",2))
    return cfg


def compose(builder,base,plan):
    """Create a project copy. Resolve IDs only, never guess a binding by display text."""
    fields(plan,"flows","registers aliases")
    require(isinstance(base,dict) and isinstance(base.get("flow",{}).get("drawflow"),dict),"基础工程缺少流程")
    cfg=deepcopy(base)
    cfg.update(project_id=str(uuid4()),saved_at=datetime.now(timezone.utc).isoformat().replace("+00:00","Z"))
    objects={}
    def bind(kind,obj,owner=None):
        oid=nonempty(obj["id"])
        require(oid not in objects,"基础工程对象 ID 重复 "+oid)
        objects[oid]=(kind,obj,owner)
        builder.names.add(((owner or {}).get("id"),kind,obj["name"]))
        default=oid.removeprefix("vs_")
        if default in builder.refs:
            builder.refs[default]=("ambiguous",None,None)
        else:
            builder.refs[default]=objects[oid]
    for inst in cfg["instruments"]:
        bind("instrument",inst)
        for kind in ("page","input","command","menu","output","error"):
            for obj in inst.get(kind,[]):
                bind(kind,obj,inst)
    for obj in cfg.get("registers",[]):
        bind("register",obj)
    aliases=plan.get("aliases",{})
    require(isinstance(aliases,dict),"aliases 需要名称与 ID 的映射")
    for short,oid in aliases.items():
        require(identifier(short) not in builder.refs and oid in objects,"别名重复或找不到对象 "+short)
        builder.refs[short]=objects[oid]
    return apply_plan(builder,cfg,plan)


def default_mail(module):
    """The editor seeds an inert error handler with different node IDs on each import."""
    nodes=module.get("data",{})
    if not nodes:
        return True
    if len(nodes)!=4:
        return False
    expected={"monitor":{"mtype":"报错","trig":"流程触发","max":"1000"},
              "mail_reply":{"text":"命令「{命令}」执行失败：{原因}","nin":"0"},"end":{},"monitor_end":{}}
    if {n["name"] for n in nodes.values()}!=set(expected):
        return False
    links=[]
    for n in nodes.values():
        if n.get("data")!=expected[n["name"]]:
            return False
        for port,o in n["outputs"].items():
            for c in o["connections"]:
                links.append((n["name"],port,nodes[c["node"]]["name"],c["output"]))
    return sorted(links)==[("mail_reply","output_1","end","input_1"),
                           ("monitor","output_1","mail_reply","input_1"),
                           ("monitor","output_2","monitor_end","input_1")]


def combine(base,extras):
    """Combine disjoint projects without rewriting IDs that may be referenced elsewhere."""
    merged=deepcopy(base)
    modules=merged["flow"]["drawflow"]
    reserved=set()
    names=set()
    def claim(item):
        key=nonempty(item["id"])
        require(key not in reserved and key==item["id"],"工程间对象编号冲突或含空白 "+key)
        reserved.add(key)
    for index,src in enumerate([merged,*extras]):
        require(src.get("settings")==base.get("settings") and
                src.get("step_interval_s")==base.get("step_interval_s"),
                "工程全局设置不同，请先核对阈值、重试和间隔")
        for inst in items(src,"instruments",True):
            claim(inst)
            name=nonempty(inst["name"])
            require(name not in names,"仪器重名 "+name)
            names.add(name)
            for kind in ("page","input","command","menu","output","error"):
                for o in items(inst,kind):
                    claim(o)
        for kind in ("registers","notifies"):
            for o in items(src,kind):
                claim(o)
        if not index:
            continue
        require(not (src.keys()-{"instruments","registers","notifies","flow","settings","schema_version",
                                "project_id","saved_at","step_interval_s"}),"附加工程有无法自动合并的扩展设置")
        require(set(src["flow"])=={"drawflow"},"附加工程有无法自动合并的流程设置")
        for name,mod in src["flow"]["drawflow"].items():
            if name==eng.MAIL_FLOW and default_mail(mod):
                continue
            require(name not in modules,"工程间流程重名 "+name+"，请明确区分后合并")
            require(name!=eng.MAIL_FLOW,"附加工程含邮件命令，请单独核对远程操作")
            modules[name]=deepcopy(mod)
        for kind in ("instruments","registers","notifies"):
            merged.setdefault(kind,[]).extend(deepcopy(src.get(kind,[])))
        merged["schema_version"]=max(merged.get("schema_version",2),src.get("schema_version",2))
    return merged

