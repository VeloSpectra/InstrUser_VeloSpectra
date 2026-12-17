/* SPDX-License-Identifier: GPL-3.0-only */
// 端口类型根据当前对象推导，不把对象快照或类型缓存写进框图。
const FLOW_TYPES = {
  any:["通用","#69788b"], num:["数值","#1672ce"], text:["文本","#963da5"],
  bool:["布尔","#00875a"], table:["数值表格","#aa570e"], array:["数值数组","#965236"]
};
function flowObjectType(o,kind){
  if(!o)return "any";
  const p=o.props||{};
  if(kind==="output"&&p["回读来源"]){
    const src=findObj(p["回读来源"]);
    return src?.kind==="input"?flowObjectType(src.o,"input"):"any";
  }
  const form=kind==="output"?(p["形式"]||"输出框"):"输出框";
  const t=form==="输出框"?p["数据类型"]|| (kind==="register"?"":"数字"):form;
  if(["数字","数值","滑块","进度条","谱图","康托图"].includes(t))return "num";
  if(["开关","复选","布尔","图像特征","页面状态"].includes(t))return "bool";
  if(["文本","下拉","单选","下拉框当前值","指示灯"].includes(t))return "text";
  return ({"表格":"table","数值表格":"table","数值数组":"array"})[t]||"any";
}
function flowPortType(n,input,slot=0){
  const d=n.data||{},t=n.name;
  if(PROCESS_TYPES.includes(t)){
    const spec=processingSpec(t,d),kind=input?spec.args[slot]?.[1]:spec.out;
    return flowObjectType({props:{"数据类型":kind}},"register");
  }
  if(!input&&t==="read_output"&&isGraph(d.ref)){
    const q=qtysOf(d)[slot];
    return q?.endsWith("数组")?"array":q?.endsWith("表格")?"table":"num";
  }
  if(!input&&(t==="loop"||t==="while")){
    if(slot===0)return "num";
    return flowObjectType(findObj(d.refs?.[slot-1])?.o,"input");
  }
  if(t==="calc"||t==="mail_recv")return "num";
  if(t==="const"){
    if(d.valueType&&d.valueType!=="自动")return flowObjectType({props:{"数据类型":d.valueType}},"register");
    const raw=String(d.value??"").trim();
    return !raw?"any":/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(raw)?"num":"text";
  }
  if(!(input?["reg_set","reg_get","set_input"]:["read_output","reg_get"]).includes(t))return "any";
  if(t==="reg_get"||t==="reg_set"){
    if(input&&(t==="reg_get"||slot>0))return "num";
    if(d.access&&d.access!=="整体")return ["整行","整列","追加行"].includes(d.access)?"array":"num";
  }
  const f=d.ref&&findObj(d.ref);
  return f?flowObjectType(f.o,f.kind):"any";
}
function sourcePortType(n,output){
  const slot=output?Number(output.slice(7))-NODE_TYPES[n.name].outs.length-1:0;
  return flowPortType(n,false,slot);
}
function wireError(a,b,port,output){
  const slot=port?Number(port.slice(6))-NODE_TYPES[b.name].ins-1:0;
  const src=sourcePortType(a,output),dst=flowPortType(b,true,slot);
  // 标量仍可由目标控件按其规则转换。集合不隐式降维。
  const collection=t=>t==="array"||t==="table";
  if(b.name==="set_input"&&dst==="num"&&a.name==="const"&&src==="text"&&!validCell(a.data.value))
    return "文本不是有效数值，请检查常数或使用文本转数值";
  if(b.name==="reg_set"&&dst==="bool"&&["num","text"].includes(src)){
    if(a.name!=="const")return "布尔寄存器需要布尔数据，请先转换";
    const value=String(a.data.value??"").trim().toLowerCase();
    const ok=src==="num"?validCell(value)&&[0,1].includes(Number(value.replace(",","."))):
      ["1","0","1.0","0.0","true","false","开启","关闭","开","关","是","否"].includes(value);
    if(!ok)return "常数不能写入布尔寄存器，请使用布尔值或 0、1";
  }
  if(src==="any"||src===dst)return "";
  if(["reg_set","reg_get"].includes(b.name)&&b.data.access&&b.data.access!=="整体")
    return (dinOf(b)[slot]||"数据")+"入口需要"+FLOW_TYPES[dst][0];
  if(collection(src)&&["branch","wait","while"].includes(b.name))
    return "条件需要单个值，不能直接比较"+FLOW_TYPES[src][0];
  if(dst==="any")return "";
  if(PROCESS_TYPES.includes(b.name))return FLOW_TYPES[src][0]+"不能直接接入"+FLOW_TYPES[dst][0]+"入口";
  if(collection(src)||collection(dst))return FLOW_TYPES[src][0]+"无法直接接入"+FLOW_TYPES[dst][0]+"入口";
  if(b.name==="calc"&&src==="text")return "文本不能直接参与数值计算";
  return "";
}
function flowBinding(n){
  const d=n.data||{};
  const key=({go_home:"inst",mail_recv:"recv",monitor:({"报错对象":"err","页面出现":"page","图形稳定":"ref"})[d.trig||"页面出现"],
    wait:({"页面出现":"page","图形稳定":"ref"})[d.mode]})[n.name]||
    (["command","goto_page","error_ack","set_input","reg_get","reg_set","read_output","notify"].includes(n.name)?"ref":null);
  return key&&d[key]?objectEntries().find(e=>e.o.id===d[key]):null;
}
function appendBinding(body,n){
  const e=flowBinding(n);
  if(!e)return;
  const card=el("div",{class:"binding-card"});
  card.append(el("div",{},statusDot(e.type,e.o,e.inst),objectPath(e)));
  const p=e.o.props||{},meta=[];
  if(["input","output","register"].includes(e.type)){
    meta.push(FLOW_TYPES[flowObjectType(e.o,e.type)][0]);
    if(e.type==="input"){
      if(p["数据类型"]==="数字"||!p["数据类型"]){
        for(const key of ["最小值","最大值","步进值","默认值"])if(p[key]!=null&&p[key]!=="")meta.push(key+" "+p[key]);
      }
      if(buttonConfirm(e.o))meta.push("按钮确认");
      if(p["数据类型"]==="滑块")meta.push(p["输入方式"]||"点击",scaleCaption(e.o));
      if(p["数据类型"]==="单选")meta.push(radioShape(e.o).join(" × "));
      if(p["数据类型"]==="表格")meta.push(tableShape(e.o).join(" × "));
      meta.push("值列表 "+(e.o.values||[]).filter(x=>String(x).trim()).length+" 项");
      if(p["回读校验"]==="否")meta.push("对象已关闭回读");
    }
    if(e.type==="output"){
      meta.push((p["采样方式"]||"流程")+"采样",p["读取方式"]);
      if(p["形式"]==="进度条")meta.push(scaleCaption(e.o));
      if(textOutput(e.o))meta.push(p["文本模式"]==="最后 N 行"?"最后 "+(p["读取行数"]||5)+" 行":p["文本模式"]||"单行文本");
    }
    if(e.type==="register")meta.push(p["初始化方式"]);
  }
  card.append(el("small",{},meta.filter(Boolean).join(" · ")),
    el("button",{type:"button",onclick:()=>{
      showView(document.querySelector('[data-view="objView"]'));selectObject(e);
    }},"查看对象"));
  body.append(card);
}
function constantsLocked(){
  return !!(RUN.starting||RUN.busy||["running","paused","mail"].includes(RUN.status));
}
function syncConstantLock(){
  const panel=document.querySelector("#propBody.constant-properties");
  if(!panel)return;
  const locked=constantsLocked();
  panel.querySelector(".const-lock").hidden=!locked;
  for(const input of panel.querySelectorAll("input,select,textarea"))input.disabled=locked;
}
function constantControl(n,d,save){
  const apply=value=>{
    if(constantsLocked())return;
    d.value=value;clearFlowCheck();
    editor.updateNodeDataFromId(n.id,d);refreshNode(n.id);styleConns();
  };
  if(["数值数组","数值表格"].includes(d.valueType)){
    const p={"数据类型":d.valueType,"初始值":Array.isArray(d.value)?d.value:[],"列数":d.columns||1};
    if(d.valueType==="数值表格"&&p["初始值"].some(row=>!Array.isArray(row))){
      return el("button",{type:"button",onclick:()=>{if(!constantsLocked()){d.value=[["0"]];save();}}},"格式无效，重置表格");
    }
    return registerGrid({props:p},(props,resized)=>{
      if(constantsLocked())return;
      if(d.valueType==="数值表格")d.columns=props["列数"];
      if(resized){d.value=props["初始值"];save();}
      else apply(props["初始值"]);
    });
  }
  if(d.valueType==="布尔")return flowValueControl(n,d,save);
  const input=d.valueType==="文本"?el("textarea",{rows:3}):el("input",{type:"text"});
  input.setAttribute("aria-label","常数值");
  input.value=d.value??"";
  input.oninput=()=>{
    if(constantsLocked())return;
    input.setAttribute("aria-invalid",String(d.valueType==="数值"&&!validCell(input.value)));
    apply(input.value);
  };
  return input;
}
function flowValueControl(n,d,save){
  const f=d.ref&&findObj(d.ref),o=f?.o,p=o?.props||{};
  const type=n.name==="const"?flowPortType(n,false):flowPortType(n,true);
  const raw=String(d.value??"");
  const choices=n.name==="set_input"&&o&&inputIs("下拉","单选")(o);
  if(type==="bool"||choices){
    const items=choices?optionLines(o).map(x=>[x,x]):[["1","开启"],["0","关闭"]];
    const sel=el("select",{"aria-label":"固定值"},el("option",{value:""},items.length?"请选择":"请先在对象中设置选项"),
      items.map(([v,t])=>el("option",{value:v},t)));
    const value=choices?raw.trim():switchValue(raw);
    if(raw&&(!value||!items.some(([x])=>x===value))){
      sel.append(el("option",{value:"",disabled:"disabled"},"原值「"+raw+"」已失效"));
      sel.selectedIndex=sel.options.length-1;
    }else sel.value=value;
    sel.onchange=()=>{d.value=sel.value;save();};
    return sel;
  }
  if(type==="table"&&n.name==="set_input"){
    const [r,c]=tableShape(o);
    if(!r||!c||r*c>100000)return el("div",{class:"hint"},"请先修正输入表格尺寸。");
    const grid=decodeTable(raw)||(raw?raw.trim().split(/\r?\n/).map(row=>row.split("\t")):blankTable(r,c));
    if(grid.length!==r||grid.some(row=>row.length!==c)){
      return el("div",{class:"hint"},"旧值与 "+r+" × "+c+" 表格不符。",
        el("button",{type:"button",onclick:()=>{d.value="";save();}},"重新填写表格"));
    }
    return matrixList({props:p,values:[JSON.stringify(grid)]},value=>{
      clearFlowCheck();d.value=JSON.stringify(value);editor.updateNodeDataFromId(n.id,d);refreshNode(n.id);
    });
  }
  const input=type==="array"||type==="table"?el("textarea",{rows:4,placeholder:type==="array"?"数值之间用空格分隔":"列间用制表符，行间换行"}):
    el("input",{type:"text",placeholder:type==="num"?(p["数据类型"]==="滑块"?(["手动填写范围","自动读取刻度"].includes(p["数值模式"])?"请输入刻度值":"请输入 0 至 1 的比例"):"请输入数值"):"请输入值"});
  input.setAttribute("aria-label","固定值");
  input.value=raw;
  input.onchange=()=>{d.value=input.value;save();};
  if(n.name==="set_input"&&type==="num"&&p["默认值"]!=null&&p["默认值"]!==""&&p["数据类型"]!=="滑块"){
    return el("div",{class:"flow-ratio"},input,el("button",{type:"button",onclick:()=>{
      d.value=String(p["默认值"]);save();
    }},"使用默认值 "+p["默认值"]));
  }
  if(n.name==="set_input"&&p["数据类型"]==="滑块"){
    if(p["数值模式"]==="自动读取刻度")return input;
    const manual=p["数值模式"]==="手动填写范围";
    const [left,right]=manual?["左端值","右端值"].map(k=>validCell(p[k])?Number(String(p[k]).replace(",",".")):NaN):[0,1];
    if(!Number.isFinite(left)||!Number.isFinite(right)||left===right)return input;
    const slider=el("input",{type:"range",min:Math.min(left,right),max:Math.max(left,right),step:"any","aria-label":manual?"滑块刻度值":"滑块比例"});
    if(left>right)slider.dir="rtl";
    slider.value=raw.replace(",",".")||String(left);
    slider.oninput=()=>{input.value=slider.value;};
    slider.onchange=input.onchange;
    return el("div",{class:"flow-ratio"},input,slider);
  }
  return input;
}
function objectBlocks(){
  const items=[];
  for(const entry of objectEntries()){
    const {o,inst,type}=entry;
    const add=(node,data,label=NODE_TYPES[node].t)=>{
      if(canDrop(node,editor.module))items.push({node,data,label,entry,path:objectPath(entry)});
    };
    if(type==="input")add("set_input",{ref:o.id,src:"固定值"});
    if(type==="command"||type==="menu")add("command",{ref:o.id});
    if(type==="output"){
      if(isGF(o)&&isAutoS(o))add("wait",{mode:"图形稳定",ref:o.id,max:"60"},"等待图形稳定");
      else add("read_output",{ref:o.id},"读取");
    }
    if(type==="register"){add("reg_get",{ref:o.id},"读取");add("reg_set",{ref:o.id},"写入");}
    if(type==="page"){
      if(P(o,"类型")==="主页")add("go_home",{inst:inst.id});
      if(P(o,"类型")==="分页面")add("goto_page",{ref:o.id});
      add("wait",{mode:"页面出现",page:o.id,max:"30"},"等待出现");
    }
    if(type==="error"){
      add("monitor",{trig:"报错对象",mtype:"报错",err:o.id},"报错监控");
      if(canAckError(o))add("error_ack",{ref:o.id});
    }
    if(type==="notify"){
      if(isSend(o))add("notify",{ref:o.id});
      else add("mail_recv",{recv:o.id});
    }
  }
  return items;
}
let paletteMode="blocks",paletteQuery="";
function paletteHeader(pal){
  const modes=el("div",{class:"flow-modes"});
  for(const [id,text] of [["blocks","功能框"],["objects","对象"]]){
    modes.append(el("button",{type:"button","aria-pressed":String(paletteMode===id),
      onclick:()=>{paletteMode=id;renderPalette();}},text));
  }
  pal.append(modes);
  if(paletteMode!=="objects")return false;
  const search=el("input",{type:"search",placeholder:"查找对象或仪器","aria-label":"框图查找对象"});
  search.value=paletteQuery;
  const list=el("div",{class:"flow-objects"}),items=objectBlocks();
  function fill(){
    list.replaceChildren();
    let group="";
    for(const {entry,path,label,node} of items){
      if(!(path+" "+label).toLowerCase().includes(paletteQuery.trim().toLowerCase()))continue;
      const title=entry.inst?.name||({notify:"通知",register:"寄存器"})[entry.type];
      if(title!==group){group=title;list.append(el("div",{class:"ptitle sub"},group));}
      const it=el("div",{class:"pitem",title:path,draggable:"true",style:"border-left:4px solid "+NODE_TYPES[node].c},
        el("div",{},statusDot(entry.type,entry.o,entry.inst),entry.o.name),el("small",{},label));
      it.ondragstart=e=>{
        e.dataTransfer.setData("type",node);
        e.dataTransfer.setData("application/x-velo-object",entry.o.id);
      };
      list.append(it);
    }
    if(!list.childElementCount)list.append(el("div",{class:"empty"},"没有匹配的对象"));
  }
  search.oninput=()=>{paletteQuery=search.value;fill();};
  pal.append(search,el("div",{class:"hint"},"拖到画布即可绑定对象"),list);fill();
  return true;
}
function clearFlowCheck(){
  const out=document.getElementById("flowOut");
  if(!out.childElementCount)return;
  out.replaceChildren();
  document.querySelectorAll("#drawflow .flow-issue").forEach(e=>e.classList.remove("flow-issue"));
}
function flowCheckResults(messages){
  const out=document.getElementById("flowOut"),ns=curNodes();
  const lines=[...new Set(messages.flatMap(s=>String(s).split("\n")).filter(s=>s&&!/^流程检查未通过[：:]?$/.test(s)))];
  out.replaceChildren();
  document.querySelectorAll("#drawflow .flow-issue").forEach(e=>e.classList.remove("flow-issue"));
  out.append(el("strong",{},lines.length?"检查结果 · "+lines.length+" 项":"检查通过"));
  for(const text of lines){
    const id=text.match(/#(\d+)/)?.[1];
    if(!id||!ns[id]){out.append(el("div",{},text));continue;}
    const warning=text.startsWith("警告：");
    if(!warning)document.getElementById("node-"+id)?.classList.add("flow-issue");
    out.append(el("button",{type:"button",class:warning?"flow-warning":"",title:"定位到框 #"+id,onclick:()=>{
      focusFlowNode(id,true);
    }},text));
  }
}

function focusFlowNode(id,center){
  const item=document.getElementById("node-"+id);
  if(!item||!curNodes()[id])return;
  if(center){
    const pane=editor.container.getBoundingClientRect(),r=item.getBoundingClientRect();
    setFlowViewport(editor.canvas_x+pane.left+pane.width/2-r.left-r.width/2,
                    editor.canvas_y+pane.top+pane.height/2-r.top-r.height/2);
  }
  editor.node_selected?.classList.remove("selected");
  editor.node_selected=item;item.classList.add("selected");RUN.sel=String(id);
  showNodeProps(id);
  document.getElementById("nodeProps").scrollTop=0;
}
function conditionType(n,graph,id){
  if(!String(id).startsWith("@"))return outputKind(id);
  const port=NODE_TYPES[n.name].ins+Number(id.slice(1));
  const sources=n.inputs?.["input_"+port]?.connections||[];
  const kinds=new Set(sources.filter(c=>graph[c.node]).map(c=>sourcePortType(graph[c.node],c.input)));
  return kinds.size===1?[...kinds][0]:"any";
}
function conditionIssue(n,graph,l){
  const left=conditionType(n,graph,l.ref);
  if(!cmpOptions(l.ref,left).includes(l.cmp))return "比较方式与条件类型不符，请重新选择";
  if(left==="num"&&l.cmp!=="在范围内"&&l.tolerance!=null&&l.tolerance!==""){
    const raw=String(l.tolerance).trim();
    if(!validCell(raw)||Number(raw.replace(",","."))<0)return "比较容差必须是非负有限数值";
  }
  if(l.rhs==="输出参数"){
    if(l.cmp==="在范围内")return "范围比较需要预设的最小值和最大值";
    const right=conditionType(n,graph,l.ref2);
    if(left!=="any"&&right!=="any"&&left!==right)return "条件两侧类型不一致";
  }else{
    const raw=String(l.value??"").trim();
    if(!raw)return "缺少比较值";
    if(l.cmp==="在范围内"){
      let parts=raw.split(/[~～，]|\s+-\s+/);
      if(parts.length===1)parts=raw.split(",");
      if(parts.length!==2||!parts.every(validCell)||Number(parts[0].replace(",","."))>Number(parts[1].replace(",",".")))return "范围应为有效的最小值~最大值";
    }else if(left==="bool"&&!switchValue(raw))return "布尔条件请选择开启或关闭";
    else if(left==="num"&&!validCell(raw))return "比较值必须是完整的有限数值";
  }
}
function checkRegisterAccess(n,warn){
  const d=n.data,access=d.access||"整体",write=n.name==="reg_set";
  if(access==="整体")return;
  if(!registerOptions(n.name,d).includes(access))return warn("当前寄存器不支持"+access+"，请重新选择");
  const p=findObj(d.ref).o.props,initial=p["初始值"]||[],fixed=p["尺寸模式"]==="固定尺寸";
  const cols=fixed||!initial.length?Number(initial[0]?.length||p["列数"]||0):0;
  for(const [i,key] of (REG_AXES[access]||[]).entries()){
    if(d[key+"Src"]==="数据输入"){
      if(!dinConnected(n,i+Number(write)))warn("缺少"+REG_LABEL[key]+"输入连线");
      continue;
    }
    const val=Number(String(d[key]??"").replace(",","."));
    const limit=key==="column"?cols:fixed?initial.length:0;
    if(!validCell(d[key])||!Number.isInteger(val)||val<1||val>100000)warn(REG_LABEL[key]+"须为 1 至 100000 的整数");
    else if(limit&&val>limit)warn(REG_LABEL[key]+"越界，最大为 "+limit);
  }
  if(!write||d.src!=="固定值")return;
  if(access==="整行"||access==="追加行"){
    const raw=String(d.value??"").trim();
    try{
      const row=Array.isArray(d.value)?d.value:raw.startsWith("[")?JSON.parse(raw,checkJsonNumber):raw.split(/\s+/);
      if(!Array.isArray(row)||!row.length||row.length>100000||row.some(x=>Array.isArray(x)||!validCell(x)))throw Error();
      if(cols&&row.length!==cols)warn("写入行需要 "+cols+" 列");
    }catch{warn("请输入一行有效数值");}
  }else if(!validCell(d.value))warn("请填写有效数值");
}
function checkInputList(o,paired,warn){
  const numeric=["数字","滑块"].includes(P(o,"数据类型")||"数字");
  let found=false;
  for(const [i,value] of (o.values||[]).entries()){
    const text=String(value??"").trim();
    if(!text){
      if(paired)return warn("「"+o.name+"」配对列表第 "+(i+1)+" 行为空，请补齐或同步删除各列对应行");
      continue;
    }
    found=true;
    if(numeric&&!validCell(text))return warn("「"+o.name+"」值列表第 "+(i+1)+" 行需要有效数值");
  }
  if(!found)warn("「"+o.name+"」值列表为空");
}
// 主流程的每个状态由框号和循环栈共同确定。只走流程出口，不把监控处理分支或数据线当作主流程。
function flowPaths(graph,roots=null,manual=false){
  const states=new Map(), byNode=new Map(), exits=new Set(), todo=[];
  function state(id,stack){
    const key=JSON.stringify([id,stack]);
    if(!states.has(key)){
      const s={id,stack,prev:new Set()};
      states.set(key,s);
      if(!byNode.has(id))byNode.set(id,[]);
      byNode.get(id).push(s);
      todo.push(s);
    }
    return states.get(key);
  }
  if(roots){for(const id of roots)if(graph[id])state(String(id),[]);}
  else for(const [id,n] of Object.entries(graph))if(n.name==="start")state(id,[]);
  while(todo.length){
    const s=todo.pop(),{id,stack}=s,n=graph[id],t=n.name;
    let linked=false;
    const link=(source,port,next,optional=false)=>{
      const edges=graph[source]?.outputs?.["output_"+port]?.connections||[];
      if(!edges.length&&!optional&&!manual)exits.add(s);
      if(edges.length&&!optional)linked=true;
      for(const c of edges){
        const target=String(c.node);
        if(graph[target]&&c.output==="input_1")state(target,next).prev.add(s);
        else exits.add(s);
      }
    };
    const back=stack.at(-1)===id;
    if(t==="break"){
      if(stack.length)link(stack.at(-1),2,stack.slice(0,-1));
      else exits.add(s);
    }else if(t==="loop"||t==="while"){
      if(!back&&stack.includes(id)){exits.add(s);continue;}
      link(id,1,back?stack:[...stack,id]);
      if(back||t==="while"||(manual&&!linked))link(id,2,back?stack.slice(0,-1):stack);
    }else{
      const count=NODE_TYPES[t]?.outs.length||0;
      if(!count)exits.add(s);
      for(let port=1;port<=count;port++)link(id,port,stack);
    }
    if(manual&&!linked)exits.add(s);
    if(hasErrorFlow(n))link(id,outputCount(n),back&&t==="while"?stack.slice(0,-1):stack,true);
  }
  const candidates=Object.values(graph).filter(n=>byNode.has(String(n.id))&&
    !["monitor","monitor_end","stop"].includes(n.name)&&!lazyData(n));
  const ids=new Set(candidates.map(n=>String(n.id)));
  // 去掉候选结束框后若仍可到达出口，它就不是所有路径的必经点。
  function valid(first,last){
    first=String(first);last=String(last);
    if(!ids.has(first)||!ids.has(last))return false;
    const seen=new Set(),pending=[...exits];
    while(pending.length){
      const s=pending.pop();
      if(s.id===last||seen.has(s))continue;
      if(s.id===first)return false;
      seen.add(s);
      for(const prev of s.prev)pending.push(prev);
    }
    return true;
  }
  return {candidates,valid,has:id=>ids.has(String(id)),members:[...byNode.keys()]};
}

// Physical wires define ownership in either direction. References such as
// register IDs, error triggers and the two observation boundaries are not wires.
function isolationIssues(graph){
  const links=new Map(),owners=new Map(),todo=[],issues=new Set();
  for(const [id,n] of Object.entries(graph)){
    links.set(id,new Set());
    if(["start","mail_recv","monitor"].includes(n.name)){
      owners.set(id,n.name==="monitor"?"监控器 #"+id:"主流程");
      todo.push(id);
    }
  }
  if(new Set(owners.values()).size<2)return [];
  for(const [id,n] of Object.entries(graph)){
    for(const port of [...Object.values(n.inputs),...Object.values(n.outputs)]){
      for(const c of port.connections){
        const other=String(c.node);
        if(!links.has(other))continue;
        links.get(id).add(other);links.get(other).add(id);
      }
    }
  }
  for(let i=0;i<todo.length;i++){
    const id=todo[i],owner=owners.get(id);
    for(const other of links.get(id)){
      if(!owners.has(other)){owners.set(other,owner);todo.push(other);}
      else if(owners.get(other)!==owner){
        const pair=[owner,owners.get(other)].sort();
        issues.add(pair.join("和")+"不能共用流程线或数据线，请分别放置读写寄存器框。");
      }
    }
  }
  return [...issues];
}
function monitorPairs(graph,manual=false){
  const ends=new Map(),members=new Map(),issues=[];
  for(const [id,n] of Object.entries(graph)){
    if(n.name!=="monitor")continue;
    const roots=Object.values(n.outputs).flatMap(p=>p.connections.map(c=>String(c.node)));
    const path=flowPaths(graph,roots,manual);
    for(const k of path.members)members.set(k,id);
    const hits=path.members.filter(k=>graph[k].name==="monitor_end");
    if(manual&&!hits.length)continue;
    if(hits.length!==1){
      issues.push("监控器 #"+id+" 必须沿流程线配对一个监控结束框，当前可达 "+hits.length+" 个");
      continue;
    }
    const end=hits[0];
    if(ends.has(end))issues.push("监控结束框 #"+end+" 不能由监控器 #"+ends.get(end)+" 和 #"+id+" 共用");
    else ends.set(end,id);
  }
  return {ends,members,issues};
}

// 同一判断可能同时使用现场读数和数据线上的另一次采样。沿有效数据入口追溯，包含 OR 候选。
function samplingWarnings(n,graph){
  if(!COND_DIN.includes(n.name)||!dinOf(n).length)return [];
  const direct=new Set(flowRefs(n)),seen=new Set(),todo=[n],warnings=[];
  while(direct.size&&todo.length){
    const step=todo.pop();
    if(!step||seen.has(step))continue;
    seen.add(step);
    if(step.name==="read_output"&&direct.delete(step.data.ref)){
      const item=findObj(step.data.ref);
      if(item?.kind==="output")warnings.push("警告：框 #"+n.id+" 的条件同时直接读取和通过数据线使用「"+item.o.name+"」，两次采样的时刻可能不同。");
    }
    dinOf(step).forEach((name,i)=>{
      if(!name)return;
      const port="input_"+(NODE_TYPES[step.name].ins+i+1);
      for(const c of step.inputs[port]?.connections||[])todo.push(graph[c.node]);
    });
  }
  return warnings;
}
function validMonitorLimit(value){
  const raw=String(value??"").trim();
  return !raw||(/^[0-9]+$/.test(raw)&&/[1-9]/.test(raw));
}

function nodeIssues(n,graph){
  const issues=[],d=n.data||{};
  const warn=msg=>issues.push("框 #"+n.id+"「"+NODE_TYPES[n.name].t+"」"+msg);
  for(const [key,p] of Object.entries(n.inputs)){
    if(portInfo(n,key).exec)continue;
    if(["while","branch","wait"].includes(n.name)){
      const kinds=new Set(p.connections.filter(c=>graph[c.node]).map(c=>sourcePortType(graph[c.node],c.input)));
      if(kinds.size>1)warn("条件入口 "+portInfo(n,key).name+" 的多个来源类型不一致");
    }
    for(const c of p.connections){
      const src=graph[c.node];
      if(!src)continue;
      const error=wireError(src,n,key,c.input);
      if(error)warn(error+"，来源框 #"+c.node);
    }
  }
  if(PROCESS_TYPES.includes(n.name)){
    processingSpec(n.name,d).args.forEach(([name,kind],i)=>{
      if(!d["fixed"+i]&&!dinConnected(n,i))warn(name+"需要连线或固定值");
      if(d["fixed"+i]&&kind==="数值"){
        const raw=String(d["arg"+i]??"");
        if(!validCell(raw))warn(name+"需要有效数值");
        else if(["索引","行号","列号","起始","长度","行数","列数"].includes(name)){
          const v=Number(raw.replace(",","."));
          if(!Number.isInteger(v)||v<1||v>100000)warn(name+"需要 1 至 100000 的整数");
        }
      }
    });
  }
  if(n.name==="reg_get"||n.name==="reg_set")checkRegisterAccess(n,warn);
  const entry=flowBinding(n);
  if(n.name==="error_ack"&&d.ref&&(!entry||entry.type!=="error"||!canAckError(entry.o)))
    warn("请选择已开启自动点击的弹窗报错对象");
  if(entry){
    if(n.name==="goto_page"&&P(entry.o,"类型")==="弹窗"&&!P(entry.o,"进入命令"))
      warn("仅识别的弹窗没有进入命令，请重新选择要跳转的分页面");
    const status=objectStatus(entry.type,entry.o,entry.inst);
    if(status.code!=="ready"&&!(entry.type==="input"&&status.title==="配置错误 · 值列表有失效选项"&&!["列表下一个值","当前循环的列表值"].includes(d.src)))
      warn(entry.o.name+" · "+status.title);
  }
  if(n.name==="flow_ctl"&&d.missingFlow)warn("目标流程「"+d.missingFlow+"」已失效，请重新选择");
  if(n.name==="loop"&&d.mode!=="固定次数"){
    const refs=d.refs||[],paired=refs.length>1&&(d.combo||"配对")==="配对";
    for(const id of refs){
      const o=findObj(id)?.o;
      if(o)checkInputList(o,paired,warn);
    }
  }
  if(n.name==="monitor"&&!validMonitorLimit(d.max))warn("最大触发次数必须是正整数");
  if(n.name==="while"){
    if(!Number.isFinite(+(d.max||0))||+d.max<0)warn("最长时间应为非负数");
  }
  if(["while","branch"].includes(n.name) || n.name==="wait" && d.mode==="满足条件" || n.name==="monitor" && d.trig==="满足条件"){
    for(const leaf of condLeaves(d.cond)){
      const issue=conditionIssue(n,graph,leaf);
      if(issue)warn(issue);
    }
    for(const ref of new Set(flowRefs(n))){
      const item=findObj(ref);
      if(!item)continue;
      if(item.kind==="register"){
        if(["table","array"].includes(outputKind(ref)))warn("寄存器「"+item.o.name+"」为数组或表格，条件需要单个值");
      }else if(n.name!=="branch" && (!isAutoS(item.o)||isGF(item.o)||outputKind(ref)==="table"))
        warn("「"+item.o.name+"」不能直接用作条件，请选择标量寄存器或自动采样的非图形、非表格输出");
    }
  }
  if(n.name==="calc"){
    for(const [i,key] of ["a","b"].slice(0,calcOf(d)[0]).entries())
      if(!dinConnected(n,i)&&d[key]!=null&&d[key]!==""&&!validCell(d[key]))warn(key.toUpperCase()+" 超出浮点数范围或格式无效");
  }
  if(n.name==="const"){
    if(flowPortType(n,false)==="num"&&!validCell(d.value))warn("常数需要有效数值，请检查格式及浮点数范围");
    if(["数值数组","数值表格"].includes(d.valueType)){
      const v=d.value,table=d.valueType==="数值表格";
      const finite=x=>!Array.isArray(x)&&validCell(x);
      if(!Array.isArray(v)||v.length*(table?v[0]?.length||1:1)>100000||
         v.some(x=>table?(!Array.isArray(x)||!x.length||x.length!==v[0]?.length||!x.every(finite)):!finite(x)))
        warn("请检查常数尺寸及每格数值，最多 100000 个元素");
    }
    if(d.valueType==="布尔"&&!switchValue(d.value))warn("请选择开启或关闭");
  }
  if(["set_input","reg_set"].includes(n.name)){
    const fixed=d.src==="固定值"||(!d.src&&n.name==="set_input");
    if(dinConnected(n,0)&&!(n.name==="set_input"?d.src==="数据输入":(d.src||"连入的值")==="连入的值"))
      warn("连入的值未使用，请核对值来源或移除数据线");
    if(n.name==="set_input"&&entry?.type==="input"){
      const o=entry.o,kind=P(o,"数据类型")||"数字";
      if(fixed){
        const raw=String(d.value??"").trim();
        if(!raw)warn("请填写固定值");
        else if(["下拉","单选"].includes(kind)&&!optionLines(o).includes(raw))warn("固定值「"+raw+"」不在选项中");
        else if(kind==="开关"&&!switchValue(raw))warn("开关值无效");
        else if(["数字","滑块"].includes(kind)&&!validCell(raw))warn("请输入有效数值");
      }else if(d.src==="列表下一个值")checkInputList(o,false,warn);
      else if(d.src==="当前循环的列表值"&&!(o.values||[]).some(v=>String(v??"").trim()))warn("值列表为空");
    }
  }
  return issues;
}
function valueLabel(type,d){
  if(type==="const"&&Array.isArray(d.value)){
    const v=d.value;
    if(d.valueType==="数值表格")return v.length+" × "+(v[0]?.length||d.columns||1)+" 表格";
    return "数组 ["+v.slice(0,4).join(", ")+(v.length>4?"…":"")+"]";
  }
  if(type==="const"&&d.valueType==="文本"&&d.value==="")return "（空文本）";
  const raw=String(d.value??"");
  if(!raw)return "待填写";
  const t=flowPortType({name:type,data:d},true);
  if(t==="bool")return ({"1":"开启","0":"关闭"})[switchValue(raw)]||"待选择";
  if(t==="table"){
    const grid=decodeTable(raw);
    if(grid)return grid.length+" × "+grid[0].length+" 表格";
  }
  return raw.length>36?raw.slice(0,36)+"…":raw;
}
function outputKind(ref){
  const f=ref&&findObj(ref);
  return ["output","register"].includes(f?.kind)?flowObjectType(f.o,f.kind):"any";
}

// 只平移缩放视口，不改节点和拐点，保留寄存器的流程指纹。
function setFlowViewport(x,y,z=editor.zoom){
  const changed=z!==editor.zoom;
  editor.canvas_x=x;editor.canvas_y=y;
  editor.zoom=editor.zoom_last_value=z;
  editor.precanvas.style.transform="translate("+x+"px,"+y+"px) scale("+z+")";
  editor.container.style.backgroundPosition=x+"px "+y+"px";
  editor.container.style.backgroundSize=(20*z)+"px "+(20*z)+"px";
  editor.dispatch("translate",{x,y});
  if(changed)editor.dispatch("zoom",z);
}
function zoomFlow(value,anchor){
  const z=Math.min(editor.zoom_max,Math.max(editor.zoom_min,Math.round(value*10000)/10000));
  if(!Number.isFinite(z)||z===editor.zoom)return;
  const pane=editor.container.getBoundingClientRect();
  const x=anchor?anchor.clientX-pane.left:pane.width/2;
  const y=anchor?anchor.clientY-pane.top:pane.height/2;
  // 缩放前后保持指针下的画布坐标不变。工具栏按钮以视口中心为锚点。
  const k=z/editor.zoom;
  setFlowViewport(x-(x-editor.canvas_x)*k,y-(y-editor.canvas_y)*k,z);
}
function fitFlow(){
  const nodes=[...editor.precanvas.querySelectorAll(".drawflow-node")];
  if(!nodes.length)return;
  const view=editor.container.getBoundingClientRect();
  const x=Math.min(...nodes.map(n=>n.offsetLeft)),y=Math.min(...nodes.map(n=>n.offsetTop));
  const w=Math.max(...nodes.map(n=>n.offsetLeft+n.offsetWidth))-x;
  const h=Math.max(...nodes.map(n=>n.offsetTop+n.offsetHeight))-y;
  const z=Math.min(1,Math.max(editor.zoom_min,Math.min((view.width-80)/w,(view.height-64)/h)));
  if(!Number.isFinite(z))return;
  setFlowViewport(Math.round((view.width-w*z)/2-x*z),Math.round((view.height-h*z)/2-y*z),z);
}

// 端点探针只保存当前编辑会话里的观察位置，不写入框图，不触发额外采样。
const endpointProbes=(()=>{
  const pins=new Map(), sessions=new Map();
  let sequence=0, active=false, hovered=null, queued=false, offline=false;
  const $=id=>document.getElementById(id);
  const key=(node,port)=>node+"/"+port;
  const graph=()=>editor.drawflow.drawflow[editor.module]?.data||{};
  const slot=p=>[...p.classList].find(c=>/^(input|output)_\d+$/.test(c));
  const probeKey=p=>key(p.closest(".drawflow-node").id.slice(5),slot(p));
  const signature=nodes=>JSON.stringify(Object.entries(nodes).map(([id,n])=>[
    id,n.name,{...n.data,note:undefined},Object.entries(n.inputs||{}).filter(([,i])=>i.connections.length)
      .map(([name,i])=>[name,i.connections.map(c=>[String(c.node),c.input])])
  ]));
  const setMode=on=>{
    active=on;
    $("probeTool").setAttribute("aria-pressed",String(on));
    $("drawflow").classList.toggle("probing",on);
  };
  function reset(){
    pins.clear();sessions.clear();sequence=0;offline=false;
    selected=opened="";view="auto";$("onlyPinned").checked=false;
    leave();setMode(false);render();
  }
  function leave(){
    hovered=null;
    $("probeDetail").hidden=true;
  }
  function begin(config,flow){
    const token=projectKey();
    config._probe_session=token;
    const targets=flow===MAIL_FLOW?Object.keys(config.flow.drawflow):[flow];
    const records=targets.map(name=>[name,{token,project:config.project_id,
      signature:signature(config.flow.drawflow[name].data),values:new Map()}]);
    // 只有后台接受启动请求后才切换本次观察的运行记录。
    return ()=>{
      for(const [name,record] of records){
        if(flow===MAIL_FLOW&&name!==MAIL_FLOW)continue;
        sessions.set(name,record);
      }
      if(flow===MAIL_FLOW)sessions.get(flow).targets=new Map(records);
      offline=false;render();
    };
  }
  function update(stateSnapshot){
    offline=false;
    for(const trace of stateSnapshot.probes||[]){
      if(!trace.flow||trace.project!==state.project_id)continue;
      let session=sessions.get(trace.flow);
      if(session?.token!==trace.session){
        // 邮件命令可启动另一条主流程，使用打开远程控制时的工程快照。
        const target=sessions.get(MAIL_FLOW)?.targets?.get(trace.flow);
        if(!target||trace.session!==target.token)continue;
        session=target;sessions.set(trace.flow,target);
      }
      if(!session)continue;
      session.values=new Map(trace.points.map(s=>[key(s.node,s.port),s]));
      for(const s of trace.wires||[])session.values.set(wireId(s.source,s.output,s.node,s.port),s);
    }
    render();
  }
  function describe(sample,type,full){
    if(!sample)return "尚无数据";
    if(sample.error)return full?sample.error:"读取失败";
    const v=sample.value;
    if(typeof v==="boolean"||type==="bool"&&(v===1||v===0))return v?"开启":"关闭";
    if(Array.isArray(v)){
      const dims=sample.shape||[v.length];
      const size=dims.length===2?dims.join(" × "):dims[0]+" 项";
      if(!v.length)return size+"  []";
      if(!full)return size+"  ["+v.flat().slice(0,3).join(", ")+(v.flat().length>3||sample.truncated?"…":"")+"]";
      const lines=dims.length===2?v.map(row=>row.join("\t")).join("\n"):v.join(", ");
      return size+"\n"+lines+(sample.truncated?"\n…（部分预览）":"");
    }
    if(typeof v==="string")return (v===""?"（空文本）":v)+(sample.truncated?"…":"");
    return String(v);
  }
  function detail(p,data,number,status){
    const tip=$("probeDetail"),node=p.closest(".drawflow-node").id.slice(5);
    const n=graph()[node],pi=portInfo(n,slot(p)),[type,color]=FLOW_TYPES[pi.type];
    const title=(number?"探针 "+number:"端点预览")+"　#"+node+" "+NODE_TYPES[n.name].t+" · "+pi.name;
    const stamp=timeLabel(data);
    tip.style.setProperty("--probe-color",data?.error?"#b42318":color);
    tip.replaceChildren(el("strong",{},title),
      el("span",{class:"probe-meta"},type+" · "+(p.classList.contains("input")?"入口":"出口")+
        (data?"　"+stamp+"　更新 "+data.count+" 次":"")),
      el("pre",{},status||describe(data,pi.type,true)),
      el("small",{},number?"右键移除探针":"右键固定探针"));
    tip.hidden=false;
    const r=p.getBoundingClientRect(),w=tip.offsetWidth,h=tip.offsetHeight;
    tip.style.left=Math.max(6,Math.min(innerWidth-w-6,r.left+r.width/2-w/2))+"px";
    tip.style.top=Math.max(6,r.top>h+10?r.top-h-8:Math.min(innerHeight-h-6,r.bottom+8))+"px";
  }
  // 每个接收端单独记录，分支未执行时不能用源框的值冒充接收结果。
  let view="auto", selected="", rows=new Map(), opened="";
  const wireId=(a,op,b,ip)=>key(a,op)+">"+key(b,ip);
  function wireFrom(e){
    const line=e.target.closest?.(".connection.dconn");
    if(!line)return;
    const parts=[...line.classList];
    const part=prefix=>parts.find(s=>s.startsWith(prefix))?.slice(prefix.length);
    return wireId(part("node_out_node-"),"output_"+part("output_"),part("node_in_node-"),"input_"+part("input_"));
  }
  function paintSelection(id){
    for(const [wire,r] of rows){
      r.tr.classList.toggle("chosen",wire===id);
      r.line?.classList.toggle("probe-wire",wire===id);
    }
  }
  function selectWire(id){
    view="wires";selected=id;
    $("onlyPinned").checked=false;
    render();
    rows.get(id)?.tr.scrollIntoView?.({block:"nearest"});
  }
  function timeLabel(data){
    return data?new Date(data.time).toTimeString().slice(0,8)+"."+String(data.time%1000).padStart(3,"0"):"—";
  }
  function drawWires(map,values,status){
    const nodes=graph(),links=[];
    for(const [a,n] of Object.entries(nodes)){
      for(const [op,out] of Object.entries(n.outputs||{})){
        if(!out.connections.length)continue;
        const from=portInfo(n,op);
        if(from.exec||!from.name)continue;
        for(const {node:b,output:ip} of out.connections){
          if(!nodes[b]||!/^input_\d+$/.test(ip))continue;
          const to=portInfo(nodes[b],ip);
          if(to.exec||!to.name)continue;
          const src=key(a,op),dst=key(b,ip);
          links.push({a,op,b,ip,src,dst,id:wireId(a,op,b,ip),from,to,
            pin:map?.get(dst)||map?.get(src)});
        }
      }
    }
    const current=view==="auto"?(links.length?"wires":RUN.status!=="idle"?"log":"closed"):view;
    $("probeTable").hidden=current!=="wires";
    $("runPanel").style.display=current==="log"?"":"none";
    $("probeFilter").hidden=current!=="wires";
    $("probeWires").textContent="数据线 · "+links.length;
    $("probeWires").setAttribute("aria-pressed",String(current==="wires"));
    $("probeLogs").setAttribute("aria-pressed",String(current==="log"));
    $("probeFold").textContent=current==="closed"?"展开 ▴":"收起 ▾";
    $("probeFold").setAttribute("aria-expanded",String(current!=="closed"));
    const visible=links.filter(x=>!$("onlyPinned").checked||x.pin);
    const tbody=$("wireBody");
    const ids=new Set(visible.map(x=>x.id));
    for(const [id,row] of rows)if(!ids.has(id)){
      row.line?.classList.remove("probe-wire");
      row.tr.remove();rows.delete(id);
    }
    if(!ids.has(selected))selected="";
    if(!ids.has(opened))opened="";
    $("probeEmpty").hidden=!!visible.length;
    $("probeEmpty").textContent=links.length?"右键单击数据线或方形端点添加探针":"连接方形数据端口后，在这里查看每条线的实时值";
    for(const w of visible){
      const {a,op,b,ip,id,from,to,pin}=w;
      let item=rows.get(id);
      if(!item){
        const pinBtn=el("button",{type:"button",class:"probe-pin"});
        const start=el("button",{type:"button",class:"probe-node",onclick:()=>focusFlowNode(a,true)});
        const end=el("button",{type:"button",class:"probe-node",onclick:()=>focusFlowNode(b,true)});
        const val=el("button",{type:"button",class:"probe-value",onclick:()=>{opened=opened===id?"":id;render();}});
        const meta=el("td",{class:"probe-stamp"});
        const tr=el("tr",{},...[pinBtn,start,end,val].map(c=>el("td",{},c)),meta);
        tr.onmouseenter=()=>paintSelection(id);
        tr.onmouseleave=()=>paintSelection(selected);
        tr.onclick=()=>{selected=id;paintSelection(id);};
        item={tr,pinBtn,start,end,val,meta};
        rows.set(id,item);tbody.append(tr);
      }
      const {tr,pinBtn,start,end,val,meta}=item;
      if(!item.line?.isConnected)item.line=editor.precanvas.querySelector(".connection.node_out_node-"+a+".node_in_node-"+b+"."+op+"."+ip);
      tr.style.setProperty("--probe-color",FLOW_TYPES[from.type][1]);
      pinBtn.textContent=pin||"+";
      pinBtn.classList.toggle("is-pinned",!!pin);
      pinBtn.title=pin?"移除探针 "+pin:"固定接收端探针";
      pinBtn.onclick=e=>{
        e.stopPropagation();
        const onSource=!map?.get(w.dst)&&map?.get(w.src);
        const p=$("node-"+(onSource?a:b))?.querySelector("."+(onSource?op:ip)+".dport");
        if(p)toggle(p);
      };
      const label=(id,pi)=>"#"+id+" "+NODE_TYPES[nodes[id].name].t+" · "+pi.name;
      start.textContent=label(a,from);end.textContent=label(b,to);
      start.title=start.textContent+" · "+FLOW_TYPES[from.type][0]+"（定位）";
      end.title=end.textContent+"（定位）";
      const sample=values?.get(id)??(nodes[b].inputs[ip]?.connections?.length===1?values?.get(w.dst):undefined);
      const full=status||describe(sample,from.type,true);
      const compact=status||describe(sample,from.type,false);
      tr.classList.toggle("expanded",id===opened);
      tr.classList.toggle("pending",!sample);
      tr.classList.toggle("failed",!!sample?.error);
      val.textContent=opened===id?full:compact;
      val.title=full+"（点击展开或收起）";
      meta.textContent=timeLabel(sample);
      meta.title=sample?"接收 "+sample.count+" 次":"该入口尚未接收数据";
    }
    paintSelection(selected);
  }
  function setupWires(df){
    $("probeWires").onclick=()=>{view="wires";render();};
    $("probeLogs").onclick=()=>{view="log";render();for(const id of ["runLog","paramHistory"])$(id).scrollTop=$(id).scrollHeight;};
    $("probeFold").onclick=()=>{view=$("probeFold").getAttribute("aria-expanded")==="true"?"closed":"wires";render();};
    $("onlyPinned").onchange=render;
    df.addEventListener("click",e=>{const id=wireFrom(e);if(id)selectWire(id);},true);
    df.addEventListener("contextmenu",e=>{
      if(df.style.cursor==="crosshair")return;
      const id=wireFrom(e);
      if(!id)return;
      e.preventDefault();e.stopImmediatePropagation();
      selectWire(id);rows.get(id)?.pinBtn.click();
    },true);
  }
  function render(){
    if(!editor||!editor.precanvas||!$("probeTable"))return;
    const map=pins.get(editor.module),session=sessions.get(editor.module);
    if(hovered&&!hovered.isConnected)leave();
    const matching=session&&session.project===state.project_id;
    const edited=matching&&session.signature!==signature(graph());
    const status=offline?"连接中断":edited?"流程已修改":"";
    drawWires(map,matching&&!status?session.values:null,status);
    for(const p of editor.precanvas.querySelectorAll(".dport")){
      const id=probeKey(p),number=map?.get(id);
      let chip=p.querySelector(".probe-chip");
      if(!number)chip?.remove();
      p.classList.toggle("pinned",!!number);
      p.setAttribute("aria-pressed",String(!!number));
      if(!number&&p!==hovered)continue;
      const data=matching&&!status?session.values.get(id):null;
      if(number){
        const n=graph()[p.closest(".drawflow-node").id.slice(5)],pi=portInfo(n,slot(p));
        if(!chip){
          chip=el("span",{class:"probe-chip"},el("b"),el("span"));
          p.append(chip);
        }
        chip.style.setProperty("--probe-color",data?.error?"#b42318":FLOW_TYPES[pi.type][1]);
        chip.classList.toggle("no-sample",!data);
        chip.firstChild.textContent=number;
        chip.lastChild.textContent=pi.name+"  "+(status||describe(data,pi.type,false));
      }
      if(p===hovered)detail(p,data,number,status);
    }
    $("probeClear").hidden=!map?.size;
    $("probeClear").textContent="清除探针"+(map?.size?" ("+map.size+")":"");
  }
  function schedule(){
    if(!queued){
      queued=true;
      queueMicrotask(()=>{
        queued=false;
        if(typeof document==="undefined"||!editor?.container?.isConnected)return;
        const map=pins.get(editor.module);
        for(const id of map?.keys()||[]){
          const [node,port]=id.split("/");
          if(!$("node-"+node)?.querySelector("."+port+".dport"))map.delete(id);
        }
        render();
      });
    }
  }
  function toggle(p){
    const name=editor.module,id=probeKey(p);
    if(!pins.has(name))pins.set(name,new Map());
    const map=pins.get(name);
    if(!map.delete(id))map.set(id,++sequence);
    if(view==="log"||view==="closed")view="wires";
    render();
  }
  function setup(df){
    setupWires(df);
    $("probeTool").onclick=()=>setMode(!active);
    $("probeClear").onclick=()=>{pins.delete(editor.module);render();};
    const endpoint=e=>e.target.closest?.(".dport");
    df.addEventListener("mousedown",e=>{
      const p=endpoint(e);
      if(!p||df.style.cursor==="crosshair")return;
      if(e.button===2||e.button===0&&(active||e.ctrlKey)){
        e.preventDefault();e.stopImmediatePropagation();
        if(e.button===0)toggle(p);
      }
    },true);
    df.addEventListener("contextmenu",e=>{
      if(df.style.cursor==="crosshair")return;
      const p=endpoint(e);
      if(!p)return;
      e.preventDefault();e.stopImmediatePropagation();toggle(p);
    },true);
    df.addEventListener("mouseover",e=>{
      const p=endpoint(e);
      if(p&&p!==hovered&&df.style.cursor!=="crosshair"){hovered=p;render();}
    });
    df.addEventListener("mouseout",e=>{
      if(hovered&&!hovered.contains(e.relatedTarget))leave();
    });
    df.addEventListener("focusin",e=>{if(endpoint(e)){hovered=endpoint(e);render();}});
    df.addEventListener("focusout",leave);
    df.addEventListener("keydown",e=>{
      const p=endpoint(e);
      if(p&&(e.key==="Enter"||e.key===" ")){e.preventDefault();e.stopImmediatePropagation();toggle(p);}
    },true);
    document.addEventListener("keydown",e=>{if(e.key==="Escape"){setMode(false);leave();}});
    window.addEventListener("resize",leave);
  }
  function forget(name){pins.delete(name);sessions.delete(name);leave();schedule();}
  return {begin,update,reset,setup,schedule,render,forget,leave,
    disconnected(){offline=true;render();}};
})();
