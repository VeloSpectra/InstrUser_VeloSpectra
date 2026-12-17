/* SPDX-License-Identifier: GPL-3.0-only */
// 对象编辑器管理功能。标识符沿用旧工程的 o + 数字格式，始终按字符串处理。
function newObjectId(){
  return "o"+BigInt("0x"+crypto.randomUUID().replaceAll("-","")).toString();
}
function objectEntries(){
  const entries=[];
  for(const inst of state.instruments){
    entries.push({type:"instrument",o:inst,inst,list:state.instruments});
    for(const [type] of CATS){
      const list=inst[type]||[];
      for(const o of list)entries.push({type,o,inst,list});
    }
  }
  for(const [type,list] of [["register",state.registers],["notify",state.notifies]])
    for(const o of list)entries.push({type,o,list});
  return entries;
}
function ensureObjectIds(){
  const ids=new Set();
  for(const {o} of objectEntries()){
    if(!o.id)o.id=newObjectId();
    if(ids.has(o.id))throw Error("「"+o.name+"」与其他对象的内部标识重复，无法安全恢复引用。");
    ids.add(o.id);
  }
}
function objectPath({type,o,inst}){
  const names={instrument:"仪器",register:"寄存器",notify:"通知"};
  const path=[];
  if(inst&&inst!==o){
    path.push(inst.name);
    const seen=new Set([o.id]);
    let key=type==="page"?P(o,"父页面"):P(o,"所在页面");
    while(key&&!seen.has(key)){
      const pg=inst.page.find(v=>v.id===key);
      if(!pg)break;
      path.splice(1,0,pg.name);seen.add(key);key=P(pg,"父页面");
    }
  }
  return [...path,names[type]||CAT_NAME[type],o.name].join(" / ");
}
function selectObject({o,type,inst}){
  const sel=state.sel;
  if(type==="register"){
    sel.inst="__reg";sel.reg=o.id;sel.regSearch="";
  }else if(type==="notify"){
    sel.inst="__ntf";sel.ntf=o.id;
  }else{
    sel.inst=inst.id;
    sel["lv2:"+inst.id]=type==="instrument"?"info":type;
    if(type!=="instrument")sel[type+":"+inst.id]=o.id;
  }
  render();
  const root=document.getElementById("root");
  (root.querySelector(".page-current")||root.querySelector(".lv3 .active")||
    root.querySelector(".lv2 .active")||root.querySelector(".lv1 .active"))?.scrollIntoView?.({block:"nearest"});
}
function nameSearch(){
  const field=el("input",{type:"search",placeholder:"精确搜索对象名称","aria-label":"全局精确搜索对象名称",autocomplete:"off",value:state.sel.exactName||""});
  const menu=el("div",{class:"name-matches",role:"region","aria-live":"polite"});
  const form=el("form",{class:"name-search"},field,el("button",{type:"submit"},"搜索"),menu);
  const close=()=>menu.replaceChildren();
  field.oninput=()=>{state.sel.exactName=field.value;close();};
  form.onkeydown=e=>{if(e.key==="Escape"){e.preventDefault();close();field.focus();}};
  form.onfocusout=e=>{if(!form.contains(e.relatedTarget))close();};
  form.onsubmit=e=>{
    e.preventDefault();close();
    const name=state.sel.exactName=field.value;
    if(!name){field.focus();return;}
    const hits=objectEntries().filter(({o})=>o.name===name);
    if(hits.length===1)return selectObject(hits[0]);
    menu.append(el("div",{class:"hint"},hits.length?"找到 "+hits.length+" 个同名对象":"未找到名称完全一致的对象"));
    hits.forEach((entry,j)=>menu.append(el("button",{type:"button",onclick:()=>selectObject(entry)},(j+1)+". "+objectPath(entry))));
  };
  return form;
}
function copyObject(src){
  const entry=objectEntries().find(x=>x.o===src);
  if(!entry)return;
  const {type,list}=entry;
  let name=src.name+" 副本",seq=2;
  const used=new Set(list.map(x=>x.name));
  while(used.has(name))name=src.name+" 副本 "+seq++;
  const copy=JSON.parse(JSON.stringify(type==="instrument"?{props:src.props}:src));
  copy.id=newObjectId();copy.name=copy.props["名称"]=name;
  let note="";
  if(type==="register")copy.revision=projectKey();
  if(type==="instrument"){
    for(const [k] of CATS)copy[k]=[];
    normalizeHome(copy);
    note="已建立独立仪器和空白主页，请选择配置进程。";
  }
  if(type==="page"){
    delete copy.previousShot;
    if(!childPage(src)){copy.props["类型"]="分页面";copy.props["父页面"]=src.id;}
    delete copy.props["进入命令"];delete copy.props["退出命令"];
    note="已复制单个页面，请设置副本的导航命令。";
  }
  list.splice(list.indexOf(src)+1,0,copy);
  selectObject({...entry,o:copy,inst:type==="instrument"?copy:entry.inst});
  if(note)flash(note);
}
function noticesUsing(ids){
  return state.notifies.filter(n=>objectRefs(n).some(id=>ids.has(id)));
}
function usagePanel(o){
  const flows=flowsUsing([o.id]),notes=noticesUsing(new Set([o.id])).map(n=>n.name);
  return el("div",{class:"object-usage hint"},
    el("div",{},"被流程引用　"+(flows.join("、")||"无")),
    el("div",{},"被通知引用　"+(notes.join("、")||"无")));
}

// 仅显示本次删除的影响。保留下级页面保护，不级联删除，也不改写流程。
function deletionImpact(target){
  const entries=objectEntries(),entry=entries.find(x=>x.o===target);
  if(!entry)return null;
  const lines=["删除「"+objectPath(entry)+"」？"];
  const removed=new Set([target.id]);
  function group(label,items){
    if(items.length)lines.push(label+"（"+items.length+"）\n"+items.join("\n"));
  }
  if(entry.type==="instrument"){
    const children=entries.filter(x=>x.inst===target&&x.o!==target);
    for(const {o} of children)removed.add(o.id);
    group("将一并删除",children.map(objectPath));
  }
  const impacted=new Set(removed),dependents=[];
  // 顺着反向引用查找，包含子页面、导航命令、关联回读和间接使用者。
  const uses=new Map();
  for(const item of entries){
    if(item.type==="notify")continue;
    for(const ref of objectRefs(item.o)){
      if(!uses.has(ref))uses.set(ref,[]);
      uses.get(ref).push(item);
    }
  }
  for(const key of impacted)for(const item of uses.get(key)||[]){
    if(!impacted.has(item.o.id)){impacted.add(item.o.id);dependents.push(item);}
  }
  const blocked=entry.type==="page"&&entry.inst.page.some(p=>P(p,"父页面")===target.id);
  if(entry.type==="page"){
    const cmds=["进入命令","退出命令"].map(k=>instrumentCommands(entry.inst).find(c=>c.id===P(target,k))).filter(Boolean);
    group("该页的导航命令（保留）",cmds.map(c=>c.name));
  }
  group("受影响的对象（保留）",dependents.map(objectPath));
  const notices=noticesUsing(impacted);
  group(entry.type==="register"?"将取消勾选该寄存器的通知":"受影响的通知",notices.map(n=>n.name));
  notices.forEach(n=>impacted.add(n.id));
  const flows=flowsUsing([...impacted]);
  group("受影响的流程",flows);
  if(blocked)lines.push("请先删除下级页面。当前未作任何更改。");
  else if(dependents.length||flows.length||notices.length)
    lines.push("流程不会自动修改。删除后请核对以上引用。");
  return {blocked,message:lines.join("\n\n")};
}

// 只判断当前标签对应的静态配置，不访问仪器，不发起流程检查。
function objectStatus(type,o,inst){
  const p=o.props,missing=[],errors=[];
  const blank=v=>v==null||String(v).trim()==="";
  const requireField=(...keys)=>{for(const k of keys)if(blank(p[k]))missing.push(k);};
  const invalid=(cond,why)=>{if(cond)errors.push(why);};
  const range=(low,high)=>{
    if(!blank(p[low])&&!blank(p[high]))invalid(+p[low]>+p[high],low+"大于"+high);
  };
  let review=o.reviewPage;
  if(blank(o.name))missing.push("名称");
  if(type==="instrument"){
    if(!inst.page?.some(pg=>!childPage(pg)&&P(pg,"特征图")))missing.push("主页截图");
  }else if(type==="register"){
    const v=p["初始值"];
    if(p["数据类型"]==="数值")invalid(!validCell(v),"初始值不是有效数值");
    if(["数值数组","数值表格"].includes(p["数据类型"])){
      const matrix=p["数据类型"]==="数值表格";
      invalid(!Array.isArray(v)||v.some(r=>matrix?(!Array.isArray(r)||r.length!==v[0]?.length||!r.every(validCell)):!validCell(r)),"初始值含无效数据");
    }
  }else if(type==="notify"){
    if(!isSend(o))requireField("命令");
    else if(p["界面弹出提醒"]==="否")requireField("收件人");
    const valid=(items,choices)=>{
      const available=new Set(choices.map(([id])=>id));
      return (items||[]).every(k=>available.has(k));
    };
    if(o.regList?.length)invalid(!valid(o.regList,state.registers.map(r=>[r.id])),"寄存器引用失效");
    if(isSend(o))for(const [k,t] of [["shotList","shot"],["outList","out"]])
      if(o[k]?.length)invalid(!valid(o[k],notifyCandidates(t)),"截图或输出引用失效");
  }else if(type==="error"){
    if((p["触发类型"]||"弹窗关键字")==="弹窗关键字")requireField("关键字");
    if(p["触发类型"]==="报错图形")requireField("报错图形");
    if(canAckError(o)&&!ackLabels(o).length)missing.push("错误确认关键字");
  }else if(type==="page"){
    requireField("特征图");
    const timeout=blank(p["加载超时(秒)"])?10:+p["加载超时(秒)"];
    const stable=blank(p["稳定时间(ms)"])?300:+p["稳定时间(ms)"];
    invalid(!(stable>=0&&stable<timeout*1000),"稳定时间应非负且小于加载超时");
    if(childPage(o)){
      requireField("父页面");
      const seen=new Set([o.id]);
      let parent=p["父页面"];
      while(parent){
        if(seen.has(parent)){errors.push("父页面循环引用");break;}
        seen.add(parent);
        const pg=inst.page.find(x=>x.id===parent);
        if(!pg){errors.push("父页面已失效");break;}
        parent=P(pg,"父页面");
      }
      for(const [key,page] of [["进入命令",p["父页面"]],["退出命令",o.id]]){
        if(!p[key]){
          if(P(o,"类型")!=="弹窗")missing.push(key);
          continue;
        }
        const c=instrumentCommands(inst).find(v=>v.id===p[key]);
        invalid(!c||P(c,"所在页面")!==page,key+"失效或所属页面错误");
      }
    }
    review||=["command","menu","input","output"].some(k=>inst[k]?.some(v=>v.reviewPage===o.id));
  }else{
    const input=type==="input",form=input?p["数据类型"]||"数字":p["形式"]||"输出框";
    const linked=type==="output"&&p["回读来源"];
    const src=linked&&inst.input.find(x=>x.id===linked);
    if(linked){
      if(!src||P(src,"允许读取当前值")!=="是")errors.push("回读来源已失效或未允许读取");
      else{
        const result=objectStatus("input",src,inst);
        if(result.code==="error")errors.push("回读来源配置错误");
        if(result.code==="missing")missing.push("回读来源配置");
        review||=src.reviewPage;
      }
    }else{
      const pg=inst.page.find(v=>v.id===p["所在页面"]);
      if(!p["所在页面"])missing.push("所在页面");
      else if(!pg)errors.push("所在页面已失效");
      else if(!P(pg,"特征图"))missing.push("页面截图");
      if(type==="menu"){
        requireField("按钮标签图_label");
        const timeout=Number(blank(p["单级展开超时(秒)"])?3:p["单级展开超时(秒)"]);
        const stable=Number(blank(p["展开稳定时间(ms)"])?150:p["展开稳定时间(ms)"]);
        invalid(!(Number.isFinite(timeout)&&Number.isFinite(stable)&&stable>=0&&timeout>=Math.max(.2,(stable+100)/1000)),
          "展开超时至少 0.2 秒且比非负稳定时间多 100 ms");
        if(!o.steps?.length)missing.push("菜单路径");
        (o.steps||[]).forEach((step,j)=>{
          const name="第 "+(j+1)+" 级", last=j===o.steps.length-1;
          if(!step.props?.["菜单项_label"]||typeof step.separate!=="boolean"||(!step.separate&&!step.props?.["菜单范围_label"]))missing.push(name+"截图");
          if(step.method==="区域 OCR"&&!step.text?.trim())missing.push(name+"文字");
          invalid(last&&step.action==="悬停","末级必须执行点击");
        });
      }else if(type==="command"){
        requireField(p["点击方式"]==="快捷键"?"快捷键":"按钮标签图_label");
        if(p["点击方式"]==="快捷键"&&!blank(p["快捷键"])){
          const parts=p["快捷键"].toLowerCase().split("+").map(k=>k.trim());
          const key=parts.pop();
          invalid(parts.some(k=>!["ctrl","alt","shift","win"].includes(k))||new Set(parts).size!==parts.length||
            !/^(?:[a-z0-9]|f(?:[1-9]|1\d|2[0-4])|enter|tab|esc|home|end|delete|backspace|space|left|right|up|down|pageup|pagedown|insert)$/.test(key),"快捷键无效");
        }
        if(p["点击方式"]==="长按"&&!blank(p["长按时长(ms)"]))invalid(+p["长按时长(ms)"]<=0,"长按时长无效");
      }else if(form!=="页面状态"){
        const offset=p[input?"输入框位置_offset":"框位置_offset"];
        if(!p["标签图"]||!offset)missing.push("标签和值框");
        if(regionOCR(o)){
          requireField("标签文本");
          if(!offset?.ocr?.anchor)missing.push("OCR 定位");
          else invalid(offset.ocr.text!==p["标签文本"]?.trim(),"标签文本已更改");
        }
      }
      if(form==="开关")requireField("开启图","关闭图");
      if(form==="图像特征")requireField("目标图");
      if(form==="指示灯"&&!p["颜色列表"]?.some(r=>r.color&&r.label?.trim()))missing.push("灯芯颜色和标签");
      if(input&&buttonConfirm(o))requireField("确认按钮_label");
      if(input&&form==="滑块")invalid(!["点击","拖动"].includes(p["输入方式"]||"点击"),"滑块输入方式无效");
      if(["进度条","滑块"].includes(form)){
        const mode=p["数值模式"]||"比例";
        invalid(!["比例","手动填写范围","自动读取刻度"].includes(mode),"数值模式无效");
        if(mode==="手动填写范围"){
          requireField("左端值","右端值");
          if(!blank(p["左端值"])&&!blank(p["右端值"])){
            invalid(!validCell(p["左端值"])||!validCell(p["右端值"]),"请填写有效的左右端值");
            invalid(Number(String(p["左端值"]).replace(",","."))===Number(String(p["右端值"]).replace(",",".")),"左端值与右端值不能相同");
          }
        }
        if(mode==="自动读取刻度"){
          const key=input?"输入框位置":"框位置",s=p[key+"_ticks"]?.scale,b=p[key+"_offset"];
          if(!s)missing.push("刻度数字");
          else if(b){
            invalid(![s.dx,s.dy,s.w,s.h].every(Number.isFinite)||s.w<=0||s.h<=0,"刻度选区无效");
            invalid(s.dy<b.dy+b.h&&b.dy<s.dy+s.h,"请在行程上方或下方框选刻度数字");
          }
        }
      }
      const thumbRead=(form==="进度条"||form==="滑块"&&(p["回读校验"]!=="否"||p["允许读取当前值"]==="是"))&&p["识别方式"]==="滑块图形";
      if((thumbRead||input&&dragSlider(o))&&blank(p["滑块图_label"]))requireField("滑块图");
      if(input){
        if(p["回读校验"]!=="否"&&["数字","滑块","表格"].includes(form))invalid(+p["回读误差"]<0,"回读误差不能为负");
        if(form==="开关")invalid(o.values?.some(v=>!blank(v)&&switchValue(v)===""),"值列表有无效开关状态");
        if(form==="数字"){
          range("最小值","最大值");
          if(!blank(p["步进值"]))invalid(+p["步进值"]<=0,"步进值应大于零");
          if(!blank(p["默认值"])){range("最小值","默认值");range("默认值","最大值");}
        }
        if(["下拉","单选"].includes(form)){
          const names=optionLines(o);
          if(!names.length)missing.push("选项");
          invalid(names.length!==new Set(names).size,"选项重名");
          if(form==="单选"){
            const [r,c]=radioShape(o),area=p["输入框位置_offset"];
            invalid(!r||!c||r*c>100000,"单选组行数或列数无效");
            const gridError=radioGridError(o);
            if(gridError)errors.push(gridError);
            else invalid(r*c>0&&names.length!==r*c,"单选组需要 "+(r*c)+" 个选项，已填写 "+names.length+" 个");
            invalid(area&&(area.h<r||area.w<c),"单选组范围小于行列数");
          }
          invalid(o.values?.some(v=>!blank(v)&&!names.includes(String(v).trim())),"值列表有失效选项");
          requireField(form==="下拉"?"展开列表范围":"选中标记图");
        }
        if(form==="表格"){
          const [r,c]=tableShape(o);
          invalid(!r||!c||r*c>100000,"表格尺寸无效");
        }
      }
      if(isCurve(o))requireField("曲线颜色");
      if(type==="output"&&textOutput(o)){
        const mode=p["文本模式"]??"单行文本";
        invalid(mode!==""&&!textModes.includes(mode),"不支持的文本模式");
        if(mode==="最后 N 行"){
          const value=String(p["读取行数"]??"");
          const n=value===""?"5":value.trim();
          invalid(!/^[0-9]{1,12}$/.test(n)||+n<1||+n>100000,"读取行数须为 1 至 100000 的整数");
        }
      }
      if(isG(o)){
        const points=(key,def)=>{
          if(blank(p[key]))return def;
          const text=String(p[key]).trim(),v=Number(text);
          invalid(!/^[0-9]{1,12}$/.test(text)||v<1||v>100000,key+"须为 1 至 100000 的整数");
          return v;
        };
        const nx=points("X采样点数",isMap(o)?256:1024);
        if(isMap(o)){
          invalid(nx*points("Y采样点数",256)>100000,"X、Y 采样点数的乘积不能超过 100000");
          if(p["无效像素处理"]==="填指定值")invalid(!validCell(p["无效填充值"]??""),"请指定有效的无效像素填充值");
        }
        for(const k of posModes(o).slice(2))if(!p["框位置_ticks"]?.[k])missing.push(RECT_MODES[k][0]);
        for(const axis of [...(isManual(o)?["X","Y"]:[]),...(needZ(o)?["Z"]:[])]){
          const lo=axis+"最小",hi=axis+"最大";
          requireField(lo,hi);
          if(!blank(p[lo])&&!blank(p[hi]))invalid(+p[lo]===+p[hi],axis+" 轴范围无效");
        }
      }
    }
    if(type==="output"&&isAutoS(o)){
      if(isGF(o))invalid(+p["变化像素比例"]<0||+p["变化像素比例"]>1,"变化像素比例应在 0 到 1 之间");
      else if(p["稳定判据"]==="范围校验"){requireField("下限","上限");range("下限","上限");}
      else if(p["稳定判据"]==="容差内一致")invalid(+p["允许误差"]<0,"允许误差不能为负");
    }
  }
  if(errors.length)return {code:"error",title:"配置错误 · "+errors.join("、")};
  if(review)return {code:"review",title:"待复核 · 页面截图或位置有变化"};
  if(missing.length)return {code:"missing",title:"未完成 · 缺少"+missing.join("、").replace("按钮标签图_label","按钮框选").replace("确认按钮_label","确认按钮框选")};
  return {code:"ready",title:"配置完整"};
}
function statusDot(type,o,inst){
  const dot=el("span",{role:"img"});
  dot.updateStatus=()=>{
    const s=objectStatus(type,o,inst);
    dot.className="config-dot "+s.code;dot.title=s.title;dot.setAttribute("aria-label",s.title);
  };
  dot.updateStatus();
  return dot;
}
