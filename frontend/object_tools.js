/* SPDX-License-Identifier: GPL-3.0-only */
// 对象编辑器辅助功能。只访问有定义的引用字段，不搜索任意文本。
function objectRefs(o){
  return [...["父页面","所在页面","进入命令","退出命令","回读来源"].map(k=>o.props?.[k]),
          ...["shotList","outList","regList"].flatMap(k=>Array.isArray(o[k])?o[k]:[])].filter(Boolean);
}
function flowRefs(n){
  const d=n.data||{},refs=[];
  if(["command","set_input","notify","reg_set","reg_get","read_output","goto_page","error_ack"].includes(n.name))refs.push(d.ref);
  if(n.name==="go_home")refs.push(d.inst);
  if(n.name==="mail_recv")refs.push(d.recv);
  if(n.name==="loop"&&d.mode!=="固定次数")refs.push(...(d.refs||[d.ref]));
  const trig=n.name==="monitor"?d.trig||"页面出现":n.name==="wait"?d.mode:null;
  if(trig==="页面出现")refs.push(d.page);
  if(trig==="图形稳定")refs.push(d.ref);
  if(trig==="报错对象")refs.push(d.err);
  if((n.name==="branch"||n.name==="while"||trig==="满足条件"||trig==="输出满足条件")&&d.cond)
    for(const leaf of condLeaves(d.cond)){refs.push(leaf.ref);if(leaf.rhs==="输出参数")refs.push(leaf.ref2);}
  return refs.filter(id=>id&&!String(id).startsWith("@"));
}
function markReviewedPage(pg){
  const inst=state.instruments.find(i=>i.page.includes(pg));
  if(!inst)return;
  const affected=["command","menu","input","output"].flatMap(k=>inst[k]||[]).filter(o=>
    P(o,"所在页面")===pg.id&&!P(o,"回读来源")&&(P(o,"标签图")||P(o,"按钮标签图_label")||P(o,"确认按钮_label")||P(o,"框位置_offset")||P(o,"输入框位置_offset")));
  if(!affected.length)return;
  if(P(pg,"特征图"))pg.previousShot=P(pg,"特征图");
  for(const o of affected)o.reviewPage=pg.id;
  flash("页面截图已更新，请复核 "+affected.length+" 个对象的框选位置。");
}
function reviewSummary(pg,inst){
  const list=["command","menu","input","output"].flatMap(k=>inst[k]||[]).filter(o=>o.reviewPage===pg.id);
  if(!list.length)return null;
  return el("div",{class:"recheck"},"待复核 "+list.length+" 项 · "+list.map(x=>x.name).join("、"));
}
function reviewWarning(o,inst){
  const pg=inst.page.find(x=>x.id===o.reviewPage);
  const box=el("div",{class:"recheck"},"页面或截图已更换，请核对原有位置后重新框选或确认。");
  if(pg?.previousShot)box.append(el("details",{},el("summary",{},"查看上次截图"),el("img",{src:pg.previousShot,style:"max-width:100%"})));
  const done=el("button",{type:"button",onclick:()=>{
    delete o.reviewPage;
    if(pg&&!["input","output","command","menu"].some(k=>(inst[k]||[]).some(x=>x.reviewPage===pg.id)))delete pg.previousShot;
    render();
  }},"已复核位置");
  done.disabled=!pg?.props?.["特征图"];
  box.append(done);
  return box;
}
function hotkeyField(input,hint){
  const msg=el("div",{class:"hint"});
  let version=0;
  async function check(){
    const seq=++version,combo=input.value.trim();
    state.settings.hotkey=combo;
    msg.textContent="检查中…";
    try{
      if(!BACKEND.on)throw Error("未连接本机后台");
      await api("/api/hotkey/check",{combo});
      if(seq!==version)return;
      msg.textContent="当前可用，启动运行前会再次检查。";msg.style.color="#137654";
    }catch(e){if(seq===version){msg.textContent=e.message;msg.style.color="#b13b24";}}
  }
  input.onchange=check;
  input.oninput=()=>{version++;msg.textContent="编辑结束后自动检查";};
  if(BACKEND.on)check();
  return el("div",{},el("div",{class:"row"},input,el("button",{type:"button",onclick:check},"检查占用")),msg,el("div",{class:"hint"},hint));
}

function testPicture(src, title, marks=[], size){
  const pic=el("div",{class:"diag-picture"},el("img",{src,alt:title}));
  for(const m of marks){
    if(!size||!m.rect)continue;
    const [x,y,w,h]=m.rect;
    const r=el("div",{class:"diag-mark "+m.kind,title:m.name},el("span",{},m.name));
    Object.assign(r.style,{left:x/size[0]*100+"%",top:y/size[1]*100+"%",width:w/size[0]*100+"%",height:h/size[1]*100+"%"});
    pic.append(r);
  }
  pic.onclick=()=>pic.classList.toggle("zoom");
  return el("section",{class:"diag-image"},el("h4",{},title),el("div",{class:"diag-scroll"},pic));
}
function diagResults(r,type,o,inst,gallery,panel){
  const print=(key,text,ok)=>panel.append(el("div",{class:"diag-pair "+(ok===false?"bad":ok===true?"good":"")},
    el("span",{},key),el("strong",{},String(text??"—"))));
  const pct=n=>(n*100).toFixed(1)+"%";
  const obj=P(o,"回读来源")?inst.input.find(x=>x.id===P(o,"回读来源"))||o:o;
  const pg=type==="page"?o:(inst.page||[]).find(p=>p.id===P(obj,"所在页面"));
  const ref=pg&&P(pg,"特征图");
  if(ref){
    const rs=P(obj,"输入框位置_rects")||P(obj,"框位置_rects")||P(obj,"按钮标签图_rects")||{};
    const marks=[];
    for(const [k,b] of Object.entries(rs))if(RECT_MODES[k])marks.push({rect:[b.x,b.y,b.w,b.h],kind:k==="box"?"box":"label",name:RECT_MODES[k][0]});
    const card=testPicture(ref,"标定截图");
    const img=card.querySelector("img");
    img.onload=()=>{
      img.onload=null;
      if(marks.length)card.replaceWith(testPicture(ref,"标定截图",marks,[img.naturalWidth,img.naturalHeight]));
    };
    gallery.append(card);
  }
  if(r.image)gallery.append(testPicture(r.image,"当前截图 · 点击放大",r.marks,r.size));
  for(const m of r.menus||[])gallery.append(testPicture(m.image,m.title));
  if(r.crop)gallery.append(testPicture(r.crop,"实际截取区域"));
  if(r.graph){
    gallery.append(isMap(o)?contourResult(r.graph):curveResult(r.graph));
    if(r.graph.sampled)gallery.append(sampledGraphView(r.graph.sampled));
  }
  if(r.error)panel.append(el("div",{class:"diag-error"},r.error));
  for(const row of r.rows||[])print(row.key,row.value,row.ok);
  if(r.page){
    const matched=r.whole||!!r.labels?.length&&r.labels.every(tag=>tag.ok);
    print("页面",r.page+" · "+(r.whole?"整页匹配":matched?"全部标签匹配":"未匹配"),matched);
  }
  for(const [key,tags] of [["页面标签",r.labels]]){
    if(!tags?.length)continue;
    print(key,tags.filter(x=>x.ok).length+" / "+tags.length,tags.every(x=>x.ok));
    tags.forEach((tag,i)=>print(key+" "+(i+1),(tag.ok?"命中":"未命中")+
       (tag.score!=null?" · "+pct(tag.score):tag.rms!=null?" · 色差 "+tag.rms:""),tag.ok));
  }
  if(r.match){
    const m=r.match;
    print("定位方式",m.method,m.found);
    if(r.text)print("目标文字",r.text);
    if(m.actual)print("识别文字",m.actual);
    if(m.score!=null&&!m.method?.startsWith("文字"))print(r.text?"OCR 置信度":"图形相似度",pct(m.score));
    if(m.label_rect)print("标签位置",m.label_rect.join(", "));
    if(m.box_rect)print("值框位置",m.box_rect.join(", "));
    if(m.warning)print("定位提示",m.warning,false);
  }
  if(r.raw?.ocr_score!=null)print("读数置信度",pct(r.raw.ocr_score));
  if(r.raw?.text!=null)print("原始文字",r.raw.text);
  if(r.raw?.color)print("实测颜色",r.raw.color);
  for(const d of r.raw?.dists||[])print(d.label+" 色差",d.de);
  if(r.graph){print("坐标标定",r.graph.how);if(r.graph.valid!=null)print("有效像素",pct(r.graph.valid));}
  if(r.stability){
    const g=r.stability;
    print("参与比较",g.valid+" 像素");print("变化比例上限",pct(g.tolerance));
    print("首次变化",g.changed?"已发生":g.must?"尚未发生":"未发生，非必需");
    print("稳定时间",g.duration+" / "+g.goal+" 秒");
  }
  if(r.samples?.length){
    const tr=(cells,k="td")=>el("tr",{},cells.map(v=>el(k,{},String(v??""))));
    panel.append(el("div",{class:"sample-list"},el("table",{},
      el("thead",{},tr(r.stability?["帧","经过","变化比例","稳定时间"]:["次","原文","读数","本组结果"],"th")),
      el("tbody",{},r.samples.map((v,i)=>tr([i+1,v.text,v.value,v.result]))))));
  }
  if(r.mail){
    print("收件人",r.mail.to.join("；")||"未设置");
    print("附件",r.mail.files.length+" 张");
    gallery.append(el("section",{class:"mail-preview"},el("h4",{},r.mail.subject),el("pre",{},r.mail.body)));
    for(const f of r.mail.files)gallery.append(testPicture(f.image,f.name));
  }
  if(!gallery.childElementCount)gallery.append(el("div",{class:"empty"},"本次没有可显示的截图"));
}
function testValue(o){
  const kind=P(o,"数据类型")||"数字",vals=o.values||[];
  if(kind==="表格"){
    const value=el("textarea",{rows:4,placeholder:"从 Excel 粘贴整张数值表"});
    const apply=i=>{value.value=decodeTable(vals[i])?.map(row=>row.join("\t")).join("\n")||"";};
    const choices=el("select",{},vals.map((_,i)=>el("option",{value:i},"第 "+(i+1)+" 张表")));
    choices.onchange=()=>apply(choices.value);apply(0);
    return {value,control:el("div",{},vals.length?choices:[],value)};
  }
  const opts=kind==="开关"?["开启","关闭"]:["下拉","单选"].includes(kind)?optionLines(o):null;
  const value=opts?el("select",{},opts.map(v=>el("option",{},v))):el("input",{placeholder:kind==="滑块"?scaleCaption(o):"输入测试值",value:(kind==="滑块"?null:P(o,"默认值"))??vals[0]??""});
  return {value,control:value};
}
function testObj(type,o,inst){
  if(!BACKEND.on)return alert("请连接本机后台后再测试。");
  const isMail=type==="notify";
  const m=!isMail&&windowTarget(inst);
  if(!isMail&&!m)return alert("请先在仪器信息中选择配置进程。");
  const config={settings:state.settings,instruments:(isMail?state.instruments:[inst]).map(editInstrument),
                notifies:isMail?[o]:[],registers:state.registers};
  const who=isMail?o.name:inst.name+(type==="instrument"?"":" / "+o.name);
  const dlg=el("dialog",{class:"obj-test"}), gallery=el("div",{class:"diag-gallery"}),panel=el("div",{class:"diag-report"});
  const status=el("strong",{class:"diag-state"}),actions=el("div",{class:"diag-actions"});
  const button=(label,fn)=>el("button",{type:"button",onclick:fn},label);
  const duration=el("input",{type:"number",value:Math.max(15,Number(P(o,"稳定时间(秒)")||5)+5),min:1,max:600,style:"width:65px"});
  const testBtn=button("重新测试",()=>run(false)), close=button("关闭",()=>dlg.close());
  const stop=button("取消测试",()=>{stop.disabled=true;api("/api/test/cancel",{}).catch(e=>status.textContent=e.message);});
  const input=type==="input"?testValue(o):null;
  const label=isMail?"发送本次预览邮件":input?"写入一次":"执行一次";
  let active=false,doing=false,ticket=null;
  const execute=button(label,()=>{
    if(!ticket||doing||active)return;
    const v=input?.value.value;
    if(input&&!v&&P(o,"数据类型")!=="文本")return alert("请选择或填写测试值。");
    const detail=isMail?"收件人："+recipients:input?"指定值："+v+(buttonConfirm(o)?"\n写入后将单击确认按钮一次。":"")+"\n回读校验："+(P(o,"回读校验")||"是"):
      "操作："+P(o,"点击方式","单击")+" "+(P(o,"点击方式")==="快捷键"?P(o,"快捷键"):"");
    if(confirm(who+"\n"+detail+"\n\n确定"+label+"？此操作会实际"+(isMail?"发送邮件。":"控制仪器，失败后不会自动重试。")))run(true);
  });
  execute.className="execute";
  let recipients="";
  dlg.append(el("div",{class:"diag-top"},el("div",{},el("small",{},"对象测试"),el("h3",{},who)),status,close),
    el("div",{class:"diag-body"},gallery,panel),
    el("div",{class:"diag-bottom"},el("div",{class:"diag-controls"},autoGraph(o)?el("label",{},"观察上限 ",duration," 秒"):[],testBtn,stop),actions));
  document.body.append(dlg);dlg.showModal();
  dlg.oncancel=e=>{if(doing)e.preventDefault();};
  dlg.onclose=()=>{if(active||ticket)api("/api/test/cancel",{}).catch(()=>{});dlg.remove();};
  async function run(once){
    if(active||doing)return;
    const payload=once?{ticket,value:input?.value.value}:{type,id:o.id,config,timeout:Number(duration.value)||15};
    ticket=null;active=!once;doing=once;
    status.textContent=once?"正在执行一次…":isMail?"正在生成预览…":"只读测试中…";
    status.className="diag-state";testBtn.disabled=true;close.disabled=once;
    stop.hidden=once;stop.disabled=false;
    actions.replaceChildren(el("span",{},once?"正在执行，请勿切换窗口。":"只读取和定位，不执行命令、不写入、不发邮件。"));
    if(!once){gallery.replaceChildren();panel.replaceChildren();}
    try{
      const r=await api(once?"/api/test/once":"/api/test/diagnose",payload);
      if(!dlg.open)return;
      gallery.replaceChildren();panel.replaceChildren();
      if(once)panel.prepend(el("h4",{},"单次操作结果"));
      diagResults(r,type,o,inst,gallery,panel);
      status.className="diag-state "+(r.ok&&!r.detected&&!r.partial?"good":"bad");
      status.textContent=(r.ok?(once?"执行完成":r.detected?"命中报错":r.partial?"已定位，当前值未读出":"测试完成"):"未通过")+" · "+r.ms+" ms";
      ticket=r.ticket;
      recipients=r.mail?.to?.join("；")||"";
      actions.replaceChildren();
      if(ticket){
        if(input)actions.append(el("span",{},"测试值"),input.control);
        actions.append(execute);
      }else if(once)actions.append("如需再次操作，请先重新测试。");
      else actions.append("本次为只读测试。");
    }catch(e){
      status.className="diag-state bad";status.textContent="测试失败";
      panel.prepend(el("div",{class:"diag-error"},e.message));
      actions.replaceChildren();
    }finally{
      active=doing=false;testBtn.disabled=close.disabled=false;stop.hidden=true;
    }
  }
  run(false);
}

// 精确的框选示意。只生成 SVG，不读取或修改用户的截图。
// 每张截图只有一份选区定义，供工具栏、提示、示例和预览共用。
const activeShot=new WeakMap();
function cropSteps(o,key){
  const type=({"特征图":"page","按钮标签图":"command","确认按钮":"command","输入框位置":"input","框位置":"output","报错图形":"error","自定义图标":"error"})[key]||"template";
  const form=type==="input"?P(o,"数据类型")||"数字":P(o,"形式")||"输出框";
  const steps=[];
  const add=(id,title,tip,kind=form)=>steps.push({id,title,tip,kind,color:RECT_MODES[id][1],number:"①②③④⑤⑥"[steps.length]});
  if(type==="page"){
    add("crop","页面标签","整图不匹配时，每个固定标签都必须命中。主页宜框选能区分仪器的内容，避开动态读数。","窗口");
  }else if(key==="确认按钮"){
    add("crop","确认按钮","在所属页面截图中框选确认或应用按钮，中心必须可点击，避开相邻控件和变化的数字。","按钮");
  }else if(type==="command"&&Array.isArray(o.steps)){
    add("crop","菜单入口","在所属页面框选打开菜单的文字或图标，中心应落在可点击区内。","菜单入口");
  }else if(type==="command"){
    add("crop","命令按钮","从所属页面截图中框住按钮，中心要落在可点击区内。避开相邻控件。","按钮");
  }else if(type==="error"){
    const icon=key==="自定义图标";
    add("crop",icon?"自定义图标":"报错图形",icon?"只截取不会改变的错误图标，避开提示文字。":"选择报错时才出现的固定区域，不包含时间和变化的编号。",icon?"错误图标":"错误");
  }else if(type==="template"){
    const id=key.startsWith("选项图_")?"选项截图":key;
    add("crop",id,({"菜单范围":"只框住本级刚刚展开的菜单，包含多行文字，排除上级菜单和动态读数。","菜单项":"只框选一个可用菜单项的文字或图标，中心必须落在可点击区域。OCR 模式也需框选。","开启图":"框住开启状态，范围与值框及关闭图完全一致。","关闭图":"框住关闭状态，大小、背景与开启图一致。","滑块图":"只框活动滑块，不含轨道。","选中标记图":"只框选中状态的标记，排除旁边的文字。","目标图":"裁出需要查找的独特图案。","展开列表":"只框展开后的候选项，去掉滚动条和相邻文字。","选项截图":"只框一个选项的固定图案或文字。"})[id]||"只框选需要匹配的固定图形。",id);
  }else{
    add("label",regionOCR(o)?"标签搜索范围":"标签",regionOCR(o)?"搜索范围留出文字移动空间，避开同名标签。虚线内的实字位置是值框偏移的起点。":"框住固定文字或图标，避开会改变的读数。");
    const names={"指示灯":"灯芯","单选":"整组选项","滑块":"完整行程","进度条":"完整行程","表格":"数据区","谱图":"绘图区","康托图":"绘图区","图像特征":"搜索区域","开关":"开关区域"};
    const hints={"下拉":"在收起状态框住当前值。若展开位置与值框分离，另框展开按钮。","下拉框当前值":"只框当前可见文字，排除箭头。","指示灯":"只框灯芯内颜色均匀的部分，避开边缘和反光。","单选":"框住整组等距选项，按行列等分。先从左到右，再从上到下，每格中心都应可点击。","滑块":"框住完整水平行程，排除刻度数字。拖动时包含手柄在两端的完整宽度。","进度条":"框住从起点到终点的有效行程，排除边框和百分比。","表格":"框住所有可见数据格，不含行列标题与滚动条。行列数与实际一致。","谱图":"沿坐标轴内沿框选绘图区，去掉标题、刻度和图例。","康托图":"仅框颜色数据区，排除色条、刻度和边框。","图像特征":"框出图案可能出现的区域，随后单独提供目标图。","开关":"框住状态会变化的部分，框选范围与两张状态图一致。"};
    add("box",names[form]||"值框",hints[form]||"框住完整数值或文本，预留正负号、小数和字符增长空间。排除单位、边框及调节箭头。");
    if(form==="下拉"){
      add("trigger","展开位置","框选能打开列表的按钮，避开数值增减键。若点击值框即可展开，请按「点击值框展开」复用第②步选区。");
      add("menu","展开列表","请用「延时截取列表」框住本次展开的候选项，尽量保留多行不同文字，避开边框和滚动条。只需框一次，无需覆盖所有可能位置。","展开列表");
    }
    if((form==="滑块"||form==="进度条")&&P(o,"数值模式")==="自动读取刻度"){
      add("scale","刻度数字","在轨道上方或下方框住完整一行刻度数字，保留两端、负号和小数点。不要框入轨道、刻度线或单位。");
    }
    if(isGF(o)){
      for(const m of posModes(o).slice(2))add(m,RECT_MODES[m][0],{xt:"框住整行 X 刻度数字，排除轴标题。",yt:"框住整列 Y 刻度数字，排除单位。",cb:"只框颜色条，不含边框和数字。",zt:"只框色条旁的整列刻度数字。"}[m]);
      if(autoGraph(o))add("exclude","排除区","在绘图区内框选光标或动态时间戳。可添加多个排除区，避免遮盖有效曲线。");
    }
  }
  return steps;
}
function activeStep(o,key,steps){
  return steps.find(s=>s.id===P(o,key+"_mode"))||steps[0];
}
// 示例只改变本地视图。即使正在放大框选，也不切换真实选区或写入工程。
const menuGuideSelection=new WeakMap(), foldedMenuGuides=new WeakSet();
function menuExample(owner,opened){
  const steps=[
    ["入口","菜单入口","在所属页面截图中框住“设置”，点击方式选“单击”。点击第 1 级的“展开并截取”打开菜单。"],
    ["菜单范围","菜单范围","窗口内菜单先框住本级展开的多行选项，避开上级菜单和背景。独立菜单窗口可以直接框选菜单项。"],
    ["第 1 级","展开项","框住“采集模式”，操作选“悬停”。添加下一级后，本级自动作为展开项。请确保重复展开不会改变仪器设置。"],
    ["第 2 级","最终项","在第 2 级点击“展开并截取”，框住“连续采集”。选“单击”，末级自动作为最终项。可用“测试展开”核对位置，末级不会被点击。"]
  ];
  const nested=opened&&state.instruments.some(i=>i.menu?.some(cmd=>cmd.steps?.indexOf(owner)>0));
  if(nested)steps[1]=["菜单范围","子菜单范围","只框右侧新展开的子菜单，排除左侧父菜单。独立菜单窗口可以直接框选菜单项。"];
  const panel=el("aside",{class:"guide menu-example"});
  const tabs=el("div",{class:"guide-tabs","aria-label":"菜单示例步骤"});
  const body=el("div",{class:"guide-body","aria-live":"polite"});
  function show(index){
    const [,kind,tip]=steps[index];
    Array.from(tabs.children).forEach((button,i)=>{
      button.classList.toggle("picked",i===index);
      button.setAttribute("aria-pressed",String(i===index));
    });
    body.replaceChildren(guideSVG(owner,{id:"crop",kind,title:kind,number:"①②③④"[index],color:RECT_MODES.crop[1]}),el("p",{},tip));
  }
  steps.forEach(([label],i)=>{
    const b=menuButton(label,()=>{if(!opened)menuGuideSelection.set(owner,i);show(i);});
    b.style.setProperty("--mark",RECT_MODES.crop[1]);tabs.append(b);
  });
  const title=el("div",{class:"guide-heading"},"多级菜单示例",el("span",{},"仅示意"));
  panel.append(title,el("div",{class:"menu-example-path"},"设置 → 采集模式 → 连续采集"),tabs,body);
  if(!opened){
    const toggle=menuButton("",()=>{
      if(foldedMenuGuides.has(owner))foldedMenuGuides.delete(owner);
      else foldedMenuGuides.add(owner);
      fold();
    });
    function fold(){
      const folded=foldedMenuGuides.has(owner);
      tabs.hidden=body.hidden=folded;
      toggle.textContent=folded?"查看示例":"收起";
      toggle.setAttribute("aria-expanded",String(!folded));
    }
    title.append(toggle);fold();
  }
  show(opened==="菜单范围"?1:opened==="菜单项"?(nested?3:2):opened?0:menuGuideSelection.get(owner)??0);
  return panel;
}

function guidePanel(type,o,opened){
  if(type==="menu"||opened==="菜单范围"||opened==="菜单项"||
      (opened==="按钮标签图"&&Array.isArray(o.steps)))return menuExample(o,opened);
  if(type==="instrument"||type==="command"&&P(o,"点击方式")==="快捷键"||
     type==="output"&&P(o,"形式")==="页面状态")return null;
  const key=opened||({input:"输入框位置",output:"框位置",command:"按钮标签图",page:"特征图",error:({"报错图形":"报错图形","❌图标":"自定义图标"})[P(o,"触发类型")]})[type];
  if(!key)return null;
  const steps=cropSteps(o,key);
  const panel=el("aside",{class:"guide"}),tabs=el("div",{class:"guide-tabs"}),body=el("div",{class:"guide-body"});
  const show=s=>{
    for(const b of tabs.children){
      const on=b.dataset.step===s.id;
      b.classList.toggle("picked",on);b.setAttribute("aria-pressed",String(on));
    }
    body.replaceChildren(guideSVG(o,s),el("p",{},s.tip));
  };
  const select=s=>{
    const scope=panel.closest("#bigEdit,.with-guide");
    const head=scope&&[...scope.querySelectorAll(".selection-head")].find(h=>h.field===key);
    if(head)head.choose(s.id);
    else show(s);
  };
  for(const s of steps)tabs.append(el("button",{type:"button","data-step":s.id,style:"--mark:"+s.color,onclick:()=>select(s)},s.number+" "+s.title));
  panel.append(el("div",{class:"guide-heading"},"截图与框选示例",el("span",{},"仅示意")));
  if(key==="特征图"&&!P(o,key)&&!opened){
    const whole={kind:"窗口",id:"whole",title:"整页截图"};
    panel.append(el("div",{class:"whole-example"},el("b",{},"整页截图"),guideSVG(o,whole),
      el("p",{},"直接截取完整窗口即可，无需框选整页。截图后可继续框选固定标签。")));
  }
  show(activeStep(o,key,steps));
  panel.append(tabs,body);
  // 独立模板与取色示例不占用这张图的框选步骤。
  if(!opened&&(type==="input"||type==="output")){
    const form=type==="input"?P(o,"数据类型"):P(o,"形式");
    const extra=(step,title=step.title)=>panel.append(el("details",{class:"other-example"},
      el("summary",{},title+"示例"),guideSVG(o,step),el("p",{},step.tip)));
    const template=k=>extra(cropSteps(o,k)[0]);
    if(form==="下拉")template("选项图_");
    if(type==="input"&&buttonConfirm(o))template("确认按钮");
    if(form==="单选")template("选中标记图");
    if(form==="开关"){template("开启图");template("关闭图");}
    if(form==="图像特征")template("目标图");
    if(form==="进度条"||form==="滑块"&&(dragSlider(o)||P(o,"回读校验")!=="否"||P(o,"允许读取当前值")==="是")){
      if(dragSlider(o)||P(o,"识别方式")==="滑块图形")template("滑块图");
      else extra({id:"fill",kind:"填充颜色",title:"填充颜色",tip:"从已填充部分选择纯色，避开边缘和文字。"});
    }
    if(form==="指示灯")extra({id:"lampColor",kind:form,title:"灯芯取色",tip:"切换到目标状态后截图，从灯芯纯色处取色。每种状态分别保存颜色和标签。"});
    if(isCurve(o))extra({id:"curveColor",kind:form,title:"曲线取色",tip:"多条曲线时，用吸管点目标曲线中心，避开网格和交点。"});
  }
  return panel;
}

function guideSVG(o,s){
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg");
  svg.setAttribute("viewBox","0 0 340 164");svg.setAttribute("role","img");svg.setAttribute("aria-label",(s.number?s.number+" ":"")+s.title+"示例");
  function shape(name,attrs,text){
    const n=document.createElementNS(ns,name);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
    if(text!=null)n.textContent=text;svg.append(n);
  }
  const box=(x,y,width,height,fill="#fff",stroke="#bcc9d9",rx=3)=>shape("rect",{x,y,width,height,rx,fill,stroke});
  const text=(x,y,v,c="#2a425f",sz=12)=>shape("text",{x,y,fill:c,"font-size":sz},v);
  const dot=(cx,cy,r,fill,stroke="#9aaabe")=>shape("circle",{cx,cy,r,fill,stroke});
  const line=(x1,y1,x2,y2,c="#9baec3")=>shape("line",{x1,y1,x2,y2,stroke:c});
  const focus=(x,y,width,height,id=s.id,dash=false)=>{
    const color=s.color||RECT_MODES[id]?.[1]||"#e57816";
    shape("rect",{x,y,width,height,fill:color,"fill-opacity":.07,stroke:color,"stroke-width":2,"stroke-dasharray":dash?"4 3":"none"});
    for(const dx of [x,x+width])for(const dy of [y,y+height])box(dx-2,dy-2,4,4,color,color,0);
  };
  const {kind:k,id}=s,graph=["谱图","康托图"].includes(k),ocr=regionOCR(o);
  box(1,1,338,162,"#f4f7fb","#c5d1de",6);box(2,2,336,23,"#dfe7f1","none",5);
  text(12,18,"仪器控制     /     "+(graph?"光谱分析":"通道 A"),"#475c72",11);
  if(!s.color)for(let j=0;j<3;j++)dot(296+j*14,13,3,"#95a7bc","none");
  if(["菜单入口","菜单范围","子菜单范围","展开项","最终项"].includes(k)){
    const sub=k==="子菜单范围"||k==="最终项";
    box(3,26,334,24,"white","#dae2eb",0);
    text(16,42,"文件");text(66,42,"编辑");text(165,42,"视图");text(215,42,"帮助");
    box(107,27,43,21,"#d7e9fa","none");text(116,42,"设置","#124e83");
    box(14,65,312,84,"#fff","#d1dce7");
    text(25,86,"通道 A","#627e98",11);text(25,112,"光谱强度","#627e98",11);
    shape("polyline",{points:"22,138 52,135 72,127 88,131 115,125 155,83 177,114 206,123 243,99 278,133 317,135",fill:"none",stroke:"#71a9c0","stroke-width":1.8});
    if(k!=="菜单入口"){
      box(107,50,111,83,"#fff","#9eafc1");
      text(118,69,"设备参数");text(118,122,"显示选项");
      box(110,80,105,24,sub?"#d7e9fa":"#f0f6fa","none",1);
      text(118,96,"采集模式","#124e83");text(200,96,"▶","#124e83",10);
    }
    if(sub){
      box(218,80,109,76,"#fff","#9eafc1");
      text(231,99,"单次采集");text(231,123,"连续采集");text(231,147,"外部触发");
    }
    const highlight={"菜单入口":[111,29,34,18],"菜单范围":[108,51,109,81],
      "子菜单范围":[219,81,107,74],"展开项":[114,83,56,18],"最终项":[227,110,56,18]};
    focus(...highlight[k]);
  }else if(k==="窗口"){
    box(12,36,316,112);text(25,57,"光谱仪  A-1024");text(215,57,"采集设置");
    line(24,68,315,68);text(25,93,"积分时间");box(122,76,93,24);text(135,93,"120.00");text(225,93,"ms");
    text(25,123,"采集进度");box(122,111,176,14);box(122,111,80,14,"#4897c8","none");
    if(id!=="whole"){focus(20,41,108,22,"crop");if(P(o,"特征图_extras")?.length)focus(209,41,61,22,"crop");}
  }else if(k==="按钮"){
    for(let j=0;j<3;j++){box(18+104*j,69,93,35,j===1?"#3068a4":"#fff");text(40+j*104,91,["初始化","开始采集","停止"][j],j===1?"white":"#304560");}
    focus(121,68,95,37);
  }else if(k.startsWith("错误")){
    box(32,45,276,95);dot(65,84,15,"#c53d45","none");text(57,91,"×","white",24);text(93,80,"设备连接失败");text(93,102,"通道 02  ·  10:38:22","#778599",11);
    if(k==="错误图标")focus(47,66,36,36);else focus(45,62,144,29);
  }else if(["下拉","展开列表","选项截图"].includes(k)){
    text(30,54,"增益");box(104,32,158,30);text(116,52,"低增益");box(235,34,25,26,"#e6edf5");text(242,52,"▾");
    if(k!=="下拉"){
      box(104,63,158,88);box(253,65,7,82,"#d1dce8","none");
      ["低增益","中增益","高增益"].forEach((t,i)=>text(116,83+i*29,t));text(278,104,"高增益","#9babbc",11);
      if(k==="展开列表")focus(106,65,143,83);else focus(112,97,52,21);
    }else if(id==="label"){
      if(ocr){focus(15,30,74,35,"label",true);box(27,39,32,20,"none","#008774",0);}
      else focus(27,39,32,20);
    }else if(id==="trigger")focus(235,34,25,26);
    else focus(108,35,124,24);
  }else{
    const baseKind=({"选中标记图":"单选","开启图":"开关","关闭图":"开关","目标图":"图像特征","滑块图":"滑块","填充颜色":"进度条"})[k]||k;
    const title=graph?"信号强度":({"指示灯":"运行状态","开关":"输出使能","单选":"采集模式","下拉框当前值":"测量通道","表格":"采样参数","进度条":"采集进度","滑块":"放大倍数","图像特征":"设备状态"})[baseKind]||((k==="文本"||P(o,"数据类型")==="文本")?"样品名称":"积分时间");
    const labelY=graph?41:87;
    text(23,labelY,title);
    if(graph){
      box(55,52,193,78,"#fff","#a9b6c8",0);
      for(let j=0;j<4;j++){text(29,57+j*24,String(90-j*30),"#526379",10);text(51+j*58,145,String(400+j*100),"#526379",10);}
      if(k==="谱图"){
        for(let j=1;j<4;j++)line(56,52+19*j,248,52+19*j,"#e7eef5");
        shape("path",{d:"M56 123 Q87 118 109 114 C136 114 129 56 147 56 S157 112 183 112 Q215 116 247 122",fill:"none",stroke:"#2468ca","stroke-width":2});
      }else{
        const palette=["#343887","#166cc1","#3dc3c9","#89dd9f","#f4dc62","#f89b3a","#c13035"];
        for(let a=0;a<18;a++)for(let b=0;b<7;b++)box(56+a*10.6,53+b*10.8,11,11,palette[Math.max(0,6-Math.round(Math.hypot((a-8)*.65,b-3)))],"none",0);
        palette.forEach((c,i)=>box(265,118-i*10.8,12,11,c,"none",0));
        for(let i=0;i<4;i++)text(284,58+i*23,String(60-20*i),"#526379",10);
      }
      if(autoGraph(o)){box(181,56,61,19,"#eef1f8","none");text(187,70,"12:04:09","#57718b",10);}
      const areas={box:[55,52,193,78],xt:[48,133,198,17],yt:[25,45,25,90],cb:[264,52,14,78],zt:[281,46,29,89],exclude:[180,55,63,21]};
      if(areas[id])focus(...areas[id]);
      if(id==="curveColor"){dot(147,56,7,"none","#e57816");line(152,61,168,77,"#e57816");text(170,82,"取色");}
    }else{
      let region=[119,68,157,30];
      if(k==="表格"){
        text(139,50,"A");text(201,50,"B");text(261,50,"C");
        for(let r=0;r<3;r++){text(96,75+26*r,r+1);for(let c=0;c<3;c++){
          box(114+61*c,57+r*26,61,26,"white","#c0cddd",0);text(131+61*c,75+26*r,(r+1)*(c+3)+".0");
        }}region=[114,57,183,78];
      }else if(["单选","选中标记图"].includes(k)){
        const [nr,nc]=radioShape(o),rows=Math.min(nr||2,4),cols=Math.min(nc||2,5);
        const w=210/cols,h=98/rows;
        for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
          const x=100+c*w+w/2-10,y=34+r*h+h/2;
          dot(x,y,7,"white");if(!r&&!c)dot(x,y,4,"#1c62bf","none");text(x+12,y+4,String(r*cols+c+1));
        }
        region=k==="选中标记图"?[81+w/2,25+h/2,18,18]:[100,34,210,98];
        if(id==="box"){
          for(let j=1;j<cols;j++)line(100+j*w,34,100+j*w,132);
          for(let j=1;j<rows;j++)line(100,34+j*h,310,34+j*h);
        }
      }else if(["开关","开启图","关闭图"].includes(k)){
        const on=k!=="关闭图";box(146,67,68,32,on?"#27986c":"#9ba8b4","none",16);dot(on?198:162,83,12,"#fff","none");region=[143,64,74,38];
      }else if(["滑块","进度条","滑块图","填充颜色"].includes(k)){
        const thumb=k==="滑块图"||k!=="填充颜色"&&(dragSlider(o)||P(o,"识别方式")==="滑块图形");
        box(117,76,178,15,"#cfdae6","none");box(117,76,108,15,"#0080ff","none");
        if(thumb)box(215,67,17,33,"#f7fafc","#6f8199");
        const scaled=["自动读取刻度","手动填写范围"].includes(P(o,"数值模式"));
        text(108,121,scaled?"−50":"0");text(202,121,scaled?"0":"0.5");text(286,121,scaled?"50":"1");
        region=id==="scale"?[100,106,212,21]:k==="滑块图"?[214,66,19,35]:k==="填充颜色"?[150,78,37,11]:thumb?[117,65,178,37]:[117,76,178,15];
      }else if(k==="指示灯"){
        dot(173,83,21,"#a3b2c1");dot(173,83,17,"#39bf71","#46845a");dot(165,73,3,"#c1f1de","none");region=id==="lampColor"?[171,81,6,6]:[165,77,17,15];
      }else if(["图像特征","目标图"].includes(k)){
        box(116,55,178,55);dot(215,82,13,"#12816b","none");text(207,89,"✓","white",20);region=k==="目标图"?[199,66,32,32]:[117,56,176,53];
      }else{
        const menu=k==="下拉框当前值";
        box(112,64,190,38);text(125,88,menu?"通道  1":title==="样品名称"?"Sample-001":"125.00","#254467",15);
        if(menu){box(273,67,26,32,"#e6edf5");text(281,88,"▾");}else if(title==="积分时间")text(310,87,"ms");
        region=[116,68,153,30];
      }
      if(id!=="label")focus(...region);
    }
    if(id==="label"){
      const b=[19,labelY-15,57,20];
      if(ocr){focus(8,labelY-(graph?16:22),90,graph?25:31,"label",true);box(...b,"none","#008774",0);}
      else focus(...b,"label");
    }
  }
  if(s.color){
    const label=s.number+" "+s.title;
    const w=label.length*12+12;
    box(338-w,2,w,22,s.color,"none",4);
    text(345-w,17,label,"#fff",11);
  }
  return svg;
}


// 菜单命令与按钮共用流程框和页面导航。每一级只保留自己确认过的展开方式。
function instrumentCommands(inst){return [...(inst.command||[]),...(inst.menu||[])];}
function newMenuStep(){
  return {name:"菜单路径",props:{},action:"单击",method:"图像匹配",text:""};
}
function menuButton(title,fn){
  return el("button",{type:"button",onclick:fn},title);
}
function menuTestButtons(o,inst){
  return [menuButton("测试入口",()=>testObj("menu",o,inst)),
    menuButton("测试展开",()=>menuOperation(o,inst,"preview")),
    menuButton("完整执行",()=>menuOperation(o,inst,"run"))];
}
function menuPathEditor(o,inst){
  const steps=o.steps??=[];
  const wrap=el("section",{class:"menu-path"});
  function insert(i){
    steps.splice(i,0,newMenuStep());
    render();
  }
  function move(i,j){
    if(j<0||j>=steps.length)return;
    [steps[i],steps[j]]=[steps[j],steps[i]];
    render();
  }
  wrap.append(menuExample(o),el("div",{class:"row"},el("b",{},"菜单路径 · "+steps.length+" 级"),
    menuButton("＋ 添加下一级",()=>insert(steps.length))),
    el("p",{class:"hint"},"非末级自动作为展开项，可以重复操作，请勿配置会改变仪器设置的动作。自动截取失败时，可用延时手动标定。"));
  steps.forEach((s,i)=>{
    const card=el("div",{class:"menu-step"});
    const delay=el("select",{"aria-label":"第 "+(i+1)+" 级手动标定延时"},[3,5,8,12,20,30,60].map(n=>el("option",{value:n},n+" 秒")));
    delay.value="5";
    const head=el("div",{class:"row"},el("strong",{},"第 "+(i+1)+" 级"),
      menuButton(s.frame?"重新展开并截取":"展开并截取",()=>menuOperation(o,inst,"capture",i,Number(delay.value))),
      delay,menuButton("延时手动标定",()=>menuOperation(o,inst,"manual",i,Number(delay.value))),
      menuButton("插入",()=>insert(i)),
      i?menuButton("上移",()=>move(i,i-1)):[],
      i+1<steps.length?menuButton("下移",()=>move(i,i+1)):[],
      menuButton("删除",()=>{if(confirm("删除第 "+(i+1)+" 级及其标定截图？")){steps.splice(i,1);render();}}));
    const select=(key,values)=>{
      const input=el("select",{onchange:()=>{s[key]=input.value;render();}},
        values.map(v=>el("option",{value:v},v)));
      input.value=s[key];return input;
    };
    const text=el("input",{value:s.text||"",placeholder:s.method==="区域 OCR"?"目标文字（区分大小写）":"菜单项名称（可选）",
      oninput:()=>{s.text=text.value;}});
    card.append(head,el("div",{class:"row"},select("action",["单击","悬停","右键","双击"]),
      select("method",["图像匹配","区域 OCR"]),text),
      el("div",{class:"hint"},i+1<steps.length?"只展开子菜单 · 中断恢复时可能重复操作":"最终命令 · 不自动重发"));
    if(i===steps.length-1&&s.action==="悬停")
      card.append(el("div",{class:"hint"},"请继续添加下一级。最后一项应为执行命令的点击操作。"));
    if(s.frame){
      const pick=(key)=>openBig(s,key,false,s.frame);
      const tools=el("div",{class:"row"},el("span",{class:"hint"},s.separate?"独立窗口":"窗口内菜单"));
      if(!s.separate)tools.append(menuButton(s.props["菜单范围_label"]?"重选菜单范围":"框选菜单范围",()=>pick("菜单范围")));
      tools.append(menuButton(s.props["菜单项_label"]?"重选菜单项":"框选菜单项",()=>pick("菜单项")));
      const pic=el("img",{class:"menu-frame",src:s.frame,alt:"本级标定截图",onclick:()=>pick("菜单项")});
      card.append(tools,el("div",{class:"row"},pic,
        s.props["菜单项_label"]?el("img",{class:"menu-crop",src:s.props["菜单项_label"],alt:"已选菜单项"}):[]));
    }
    wrap.append(card);
  });
  if(steps.length>1)wrap.append(menuButton("＋ 添加下一级",()=>insert(steps.length)));
  return wrap;
}

async function menuOperation(o,inst,mode,index,delay=5){
  const binding=windowTarget(inst);
  if(!BACKEND.on||!binding)return alert("请连接本机后台并选择仪器的配置进程。");
  const manual=mode==="manual",capture=manual||mode==="capture",target=o.steps[index],page=pageOfObj(o,inst);
  const path=o.steps.slice(0,capture?index:o.steps.length);
  const title=manual?"延时手动标定第 "+(index+1)+" 级":capture?"展开并截取第 "+(index+1)+" 级":mode==="run"?"完整执行":"测试展开";
  const detail=path.map((s,i)=>(i+1)+". "+(s.text||"图像目标")+" · "+
    (mode==="preview"&&i===path.length-1?"仅定位":s.action)).join("\n");
  const warning=mode==="run"?"将实际点击最终命令。":"只操作入口和展开项，不点击最终命令。";
  const help="请先收起已有菜单。确认后自行展开至第 "+(index+1)+" 级，鼠标停在本级菜单内，不要点击最终项。"+delay+" 秒后截图，软件不会操作菜单。";
  if(!confirm(manual?title+" · "+o.name+"\n"+help:title+" · "+o.name+"\n入口 · "+o.props["点击方式"]+"\n"+detail+"\n"+warning+
    "\n请确认入口和展开项不会改变仪器设置。"))return;
  const config={settings:state.settings,instruments:[editInstrument(inst)]};
  const snapshot=JSON.stringify(o);
  const dlg=el("dialog",{class:"obj-test"});
  const status=el("strong",{},title+" · 正在定位入口…");
  let cancelled=false,done=false;
  const close=menuButton("取消",()=>{
    if(done){dlg.close();return;}
    cancelled=true;close.disabled=true;
    api("/api/test/cancel",{}).catch(()=>{});
  });
  const gallery=el("div",{class:"diag-gallery"}),panel=el("div",{class:"diag-report"});
  dlg.append(el("div",{class:"diag-top"},status,close),el("div",{class:"diag-body"},gallery,panel));
  document.body.append(dlg);
  dlg.oncancel=e=>{if(!done){e.preventDefault();close.click();}};
  dlg.onclose=()=>dlg.remove();
  dlg.showModal();
  const stale=()=>cancelled||binding!==windowTarget(inst)||!state.instruments.includes(inst)||
    !inst.menu.includes(o)||pageOfObj(o,inst)!==page||snapshot!==JSON.stringify(o);
  try{
    let r=await api("/api/test/diagnose",{type:"menu",id:o.id,menuMode:mode,index,delay,config});
    if(r.ok&&r.ticket&&!stale()){
      status.textContent=manual?title+" · 请手动展开菜单并停在本级，"+delay+" 秒后截取":title+" · 正在操作仪器，请勿移动鼠标";
      r=await api("/api/test/once",{ticket:r.ticket});
    }
    if(stale())throw Error("操作已取消或配置发生变化，未写入标定。");
    if(capture&&r.ok&&r.capture){
      const shot=r.capture;
      target.props={};target.frame=shot.image;target.separate=shot.separate;target.windowClass=shot.windowClass;
      target.name=o.name+" · 第 "+(index+1)+" 级";
      dlg.close();render();
      if(shot.warning)flash(shot.warning);
      openBig(target,shot.separate?"菜单项":"菜单范围",false,target.frame);
      return;
    }
    diagResults(r,"menu",o,inst,gallery,panel);
    status.textContent=title+(r.ok?" · 完成":" · 未通过")+" · "+r.ms+" ms";
  }catch(e){status.textContent=e.message;}
  finally{
    done=true;close.disabled=false;close.textContent="关闭";
    if(mode==="capture"&&dlg.open&&!stale()){
      panel.append(menuButton("改用延时手动标定（"+delay+" 秒）",()=>{
        dlg.close();
        if(!stale())menuOperation(o,inst,"manual",index,delay);
      }));
    }
  }
}
