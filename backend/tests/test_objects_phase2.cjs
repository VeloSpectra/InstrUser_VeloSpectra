// 仅开发测试需要 jsdom 26，直接加载随软件分发的 Drawflow 和前端代码。
const { JSDOM } = require("jsdom");
const fs = require("node:fs"), path = require("node:path");
const web = path.resolve(process.argv[2]||path.join(__dirname, "../../frontend"));
const dom = new JSDOM(fs.readFileSync(path.join(web, "index.html"), "utf8"),
  {url:"file:///index.html", runScripts:"outside-only", pretendToBeVisual:true});
const w = dom.window;
w.samples = fs.readdirSync(__dirname).filter(s=>s.endsWith("_config.json"))
  .map(s=>JSON.parse(fs.readFileSync(path.join(__dirname,s),"utf8")));
w.alert = msg => {throw Error(msg)};
w.eval(fs.readFileSync(path.join(web, "lib/drawflow.min.js"), "utf8"));
const script = fs.readFileSync(path.join(web,"workbench.js"),"utf8")+"\n"+fs.readFileSync(path.join(web,"flow_editor.js"),"utf8")+"\n"+fs.readFileSync(path.join(web,"object_manager.js"),"utf8")+"\n"+fs.readFileSync(path.join(web,"object_tools.js"),"utf8")+"\n"+w.document.querySelector("script:not([src])").textContent;
const test = String.raw`(async()=>{
const i=state.instruments[0];
const assert=(ok,msg)=>{if(!ok)throw Error(msg)};
for(const [type,k,opts] of [["input","数据类型","数字 文本 下拉 复选 开关 单选 滑块 表格"],
                            ["output","形式","输出框 指示灯 开关 下拉框当前值 进度条 图像特征 页面状态 谱图 康托图"],
                            ["command","点击方式","单击 双击 右键 快捷键 长按"]]){
  for(const v of opts.split(" ")){
    const o=obj("test",{[k]:v,"所在页面":i.page[0].id,"允许读取当前值":"是","选项":"a\\nb"});
    for(const mode of ["流程","自动"]){
      o.props["采样方式"]=mode;
      const f=propsForm(type,o,i);
      const fields=Array.from(f.querySelectorAll("label")).map(x=>x.textContent);
      if(v==="快捷键")assert(!fields.includes("按钮标签图")&&fields.includes("快捷键"),v);
      if(v==="数字")assert(fields.includes("步进值")&&fields.includes("默认值"),v);
      if(v==="页面状态")assert(!fields.includes("框位置"),v);
      if(isGF(o))assert(fields.includes("变化像素比例")===(mode==="自动"),v);
      if(type==="output"){
        assert(fields.includes("稳定判据")===(mode==="自动"),v);
        assert(fields.includes("读取方式")&&!fields.includes("允许误差"),v);
        if(!isGF(o)){
          const read=f.querySelectorAll("label")[fields.indexOf("读取方式")].nextElementSibling;
          assert(!/连续一致|容差内一致|范围校验/.test(read.textContent),v);
          assert(read.textContent.includes("多次平均")===numericOutput(o),v);
          if(mode==="自动"){
            const check=f.querySelectorAll("label")[fields.indexOf("稳定判据")].nextElementSibling;
            assert(check.textContent.includes("范围校验")===numericOutput(o),v);
          }
        }
      }
      if(["滑块","进度条"].includes(v))
        assert([...f.querySelectorAll("option:checked")].some(op=>op.textContent==="滑块与进度条"&&op.value===v),v);
    }
  }
}
{
  const out=obj("旧数字",{"读取方式":"容差内一致","读取容差":"0.125","读取次数":3,"读取间隔(ms)":100});
  const labels=()=>Array.from(propsForm("output",out,i).querySelectorAll("label"),el=>el.textContent);
  assert(labels().includes("允许误差")&&P(out,"稳定判据")==="容差内一致"&&P(out,"读取方式")==="单次读取"&&P(out,"稳定次数")===3&&P(out,"允许误差")==="0.125"&&P(out,"采样间隔(ms)")===100,"迁移容差");
  Object.assign(out.props,{"读取方式":"多次平均","稳定判据":"范围校验"});
  let names=labels();
  assert(names.includes("读取次数")&&names.includes("下限")&&names.includes("上限")&&!names.includes("稳定次数"),"平均后范围校验");
  out.props["采样方式"]="流程";
  assert(!labels().some(n=>["稳定判据","稳定次数","允许误差","下限","上限","采样间隔(ms)"].includes(n))&&labels().includes("读取次数"),"流程采样");
  const txt=obj("文本",{"数据类型":"文本","采样方式":"自动"});
  assert(!propsForm("output",txt,i).textContent.match(/范围校验|容差内一致|多次平均/),"文本判据");
  const src=obj("来源",{"数据类型":"滑块","读取方式":"范围校验","下限":0,"上限":1});
  const link=obj("来源当前值",{"回读来源":src.id,"采样方式":"自动"});
  const form=propsForm("output",link,{...i,input:[src]});
  assert(P(link,"读取方式")==="单次读取"&&P(link,"稳定判据")==="范围校验"&&form.textContent.includes("上限"),"回读来源迁移");
}
const choice=obj("选择测试",{"数据类型":"复选","所在页面":i.page[0].id});
choice.values=["开","关","true","false","1","0","选中","未选中","开启","关闭"];
i.input.push(choice);
state.sel["lv2:"+i.id]="input";
state.sel["input:"+i.id]=choice.id;
render();
const readSelects=()=>[...document.querySelectorAll("#root .vtable .choice-value")];
const optionsOf=s=>[...s.options].map(opt=>opt.textContent).join(",");
const listButton=()=>document.querySelector("#root .vtable .row button");
const typeSelect=()=>[...document.querySelectorAll("#root form.props select")].find(s=>optionsOf(s).includes("滑块"));
const optionsBox=()=>document.querySelector("#root form.props textarea");
assert(choice.props["数据类型"]==="开关"&&typeSelect().value==="开关","legacy checkbox");
assert(optionsOf(typeSelect())==="数值,文本,下拉,开关,单选,滑块与进度条,表格","seven kinds");
assert(readSelects().length===10 && readSelects().every((s,n)=>optionsOf(s)==="开启,关闭"&&s.value===String(1-n%2)),"on/off list");
assert(!document.querySelector("#root .vtable input"),"no generator");
readSelects()[0].value="0";readSelects()[0].onchange();
assert(choice.values[0]==="0","change switch");
listButton().click();
assert(choice.values.at(-1)==="0"&&readSelects().length===11,"add switch");
for(const k of ["下拉","单选"]){
  choice.props["选项"]="";choice.values=[];
  const type=typeSelect();type.value=k;type.onchange();
  assert(listButton().disabled,"no options");
  const box=optionsBox();
  box.value=" 低 \n\n中\n高 ";box.dispatchEvent(new Event("input"));
  assert(!listButton().disabled,"can add");
  listButton().click();listButton().click();
  assert(readSelects().length===2&&readSelects().every(s=>optionsOf(s)==="低,中,高"),"choice list");
  readSelects()[1].value="高";readSelects()[1].onchange();
  const fresh=optionsBox();
  fresh.value="高\n中\n低";fresh.dispatchEvent(new Event("input"));
  assert(readSelects()[1].value==="高"&&readSelects()[0].value==="低","preserve order");
  fresh.value="低\n中";fresh.dispatchEvent(new Event("input"));
  assert(readSelects()[1].selectedIndex===-1&&choice.values[1]==="高","no silent replacement");
  assert(document.querySelector("#root .choice-value[aria-invalid=true]"),"row warning");
  readSelects()[1].value="中";readSelects()[1].onchange();
  assert(choice.values.join(",")==="低,中","edit row");
  fresh.value="低\n低";fresh.dispatchEvent(new Event("input"));
  assert(listButton().disabled&&readSelects().every(s=>s.disabled),"duplicate blocked");
  fresh.value="低\n中";fresh.dispatchEvent(new Event("input"));
  document.querySelector("#root .vtable tbody button").click();
  assert(choice.values.join(",")==="中","remove row");
  assert(!document.querySelector("#root .radio-guide img"),"no diagram in the application");
}
assert(JSON.parse(JSON.stringify(configData())).instruments[0].input.at(-1).values[0]==="中","save row");
typeSelect().value="数字";typeSelect().onchange();
assert(!choice.values.length&&!document.querySelector("#root .vtable td input")&&document.querySelector("#root .vtable .gen"),"empty numeric list after type change");
choice.values=[];
typeSelect().value="表格";typeSelect().onchange();
const gridRoot=()=>document.querySelector("#root .matrix-list");
const gridItems=()=>[...gridRoot().querySelectorAll(".matrix-item")];
const cells=k=>[...gridItems()[k].querySelectorAll("td input")];
const gridButton=t=>[...gridRoot().querySelectorAll("button")].find(b=>b.textContent===t);
const sizeInput=label=>[...document.querySelectorAll("#root form.props label")].find(l=>l.textContent===label)?.nextElementSibling;
const dim=(label,n)=>{const el=sizeInput(label);el.value=String(n);el.onchange();};
assert(!sizeInput("目标行")&&!sizeInput("目标列"),"no target cell");
assert(gridItems().length===1&&cells(0).length===4,"initial editable table");
gridButton("＋ 添加一张表").click();
assert(gridItems().length===2&&cells(1).length===4,"add new table");
gridButton("删除").click();
dim("行数",2);dim("列数",3);
assert(cells(0).length===6,"2x3");
function pasteGrid(input,text){input.onpaste({preventDefault(){},clipboardData:{getData(){return text;}}});}
pasteGrid(cells(0)[0],"1\t2\t3\r\n4\t5\t6\r\n");
assert(cells(0).map(x=>x.value).join(",")==="1,2,3,4,5,6","paste Excel range");
gridButton("复制一张").click();
assert(gridItems().length===2&&cells(1).length===6,"independent tables");
cells(1)[0].value="12";cells(1)[0].oninput();
assert(decodeTable(choice.values[1])[0][0]==="12"&&decodeTable(choice.values[0])[0][0]==="1","independent edits");
dim("行数",3);
assert(cells(0).length===9&&cells(1).length===9&&cells(1)[0].value==="12"&&cells(0)[6].value==="","resize keeps values");
window.confirm=()=>false;dim("列数",1);
assert(cells(0).length===9&&sizeInput("列数").value==="3","cancel shrink");
window.confirm=()=>true;dim("列数",2);
assert(cells(0).length===6&&cells(0)[2].value==="4"&&cells(1)[0].value==="12","shrink all");
const snapshot=JSON.parse(JSON.stringify(configData())).instruments[0].input.at(-1);
assert(snapshot.values.length===2&&decodeTable(snapshot.values[1])[0][0]==="12","save two records");
gridButton("删除").click();assert(gridItems().length===1&&cells(0)[0].value==="12","delete whole record");
const legacy=obj("old",{"数据类型":"表格","行数":2,"列数":3,"目标行":2,"目标列":2});
legacy.values=["-7.4","8"];migrateInputType(legacy);
assert(decodeTable(legacy.values[0])[1][1]==="-7.4"&&decodeTable(legacy.values[1])[0][0]===""&&!P(legacy,"目标行"),"safe migration");
i.input.pop();
const key="page:"+i.id;
state.sel[key]=i.page[1].id;
const tree=pageTabs(key,i);
Array.from(tree.querySelectorAll("button")).find(x=>x.textContent.includes("新建子页面")).click();
assert(i.page[2].props["父页面"]===i.page[1].id,"parent");
function draw(o,name,pos,l,t,r,b){
  const panel=rectEditor(o,name,"data:image/png;base64,",pos);
  const image=panel.querySelector(".imgwrap > img");
  Object.defineProperty(image,"naturalWidth",{value:160});
  Object.defineProperty(image,"naturalHeight",{value:120});
  image.getBoundingClientRect=()=>({left:0,top:0,width:160,height:120});
  const drag=(target,type,x,y)=>target.dispatchEvent(new MouseEvent(type,{bubbles:true,clientX:x,clientY:y}));
  drag(image.parentElement,"mousedown",l,t);drag(window,"mousemove",r,b);drag(window,"mouseup",r,b);
}
HTMLCanvasElement.prototype.getContext=()=>({drawImage(){}});
HTMLCanvasElement.prototype.toDataURL=()=>"data:image/png;base64,AA";
for(const name of ["特征图"]){
  const item=obj("page");
  draw(item,name,false,2,3,32,23);draw(item,name,false,14,26,88,44);
  assert(item.props[name+"_label"]&&item.props[name+"_extras"].length===1,"multiple labels");
}
const changed=obj("切换",{"数据类型":"数字","选项":"123\n234"});
changed.values=["20","25","30","35"];
setProp(i,"input",changed,"数据类型","下拉");
assert(!changed.values.length,"type change clears old values");
changed.values=["123","234"];
setProp(i,"input",changed,"数据类型","下拉");
assert(changed.values.join()==="123,234","same type preserves values");
changed.props["选项"]="123";
assert(choiceTable(changed).querySelectorAll("[aria-invalid]").length===1&&changed.values[0]==="123","retain valid rows and flag removed options");
const drop=obj("Enum",{"数据类型":"下拉","所在页面":i.page[0].id,"选项":"1\n2",
  "输入框位置_rects":{label:{x:4,y:10,w:25,h:12},box:{x:36,y:10,w:80,h:16}}});
const editorDrop=propsForm("input",drop,i);
assert(editorDrop.querySelectorAll(".guide-tabs button").length===4,"menu UI");
const dropSteps=rectEditor(drop,"输入框位置","src",true,i);
assert([...dropSteps.querySelectorAll(".pick-tool")].map(btn=>btn.textContent).join()==="① 框选标签,② 框选值框,③ 框选展开位置,④ 框选展开列表","four controls");
const useBoxButton=panel=>[...panel.querySelectorAll("button")].find(b=>b.textContent==="点击值框展开");
const noBox=obj("empty",{"数据类型":"下拉"});
assert(useBoxButton(rectEditor(noBox,"输入框位置","src",true,i)).disabled,"require value selection first");
drop.props["值框图"]="data:image/png;base64,AA";
useBoxButton(dropSteps).click();
const marked=drop.props["输入框位置_rects"];
assert(marked.trigger!==marked.box&&JSON.stringify(marked.trigger)===JSON.stringify(marked.box),"copy value box");
assert(drop.props["输入框位置_mode"]==="menu","advance to menu");
const restored=JSON.parse(JSON.stringify(drop));
const copied=rectEditor(restored,"输入框位置","src",true,i);
assert(copied.querySelector('.pick-preview[data-step="trigger"] img').getAttribute("src")===P(drop,"值框图"),"restored trigger preview");
const copiedImage=copied.querySelector(".imgwrap img");
copiedImage.onload();
assert([...copied.querySelectorAll(".rect")].some(d=>d.textContent.includes("② 值框")&&d.textContent.includes("③ 展开位置")),"shared outline");
drop.props["输入框位置_mode"]="trigger";
draw(drop,"输入框位置",true,105,11,114,23);
assert(drop.props["输入框位置_rects"].trigger.x===105,"trigger selection");
menuFrames.set(drop,{anchor:[36,10,80,16],rects:{},image:"TEMP_ONLY",separate:false});
draw(drop,"输入框位置",true,36,28,116,90);
const area=drop.props["展开列表范围"];
assert(area.dx===0&&area.dy===18&&area.refW===80&&area.refH===16&&area.w===80&&area.h===62,"menu offset");
assert(!JSON.stringify(drop).includes("TEMP_ONLY")&&P(drop,"列表预览图"),"no full screen persistence");
assert(optionShots(drop,i).textContent.includes("从列表图框选「2」"),"shared menu image");
const oldPreview=P(drop,"列表预览图");
useBoxButton(rectEditor(drop,"输入框位置","src",true,i)).click();
assert(triggerUsesBox(marked)&&marked.box.x===36&&marked.box.w===80,"replace manual trigger");
assert(P(drop,"展开列表范围")===area&&P(drop,"列表预览图")===oldPreview&&menuFrames.has(drop),"retain calibrated menu");
drop.props["输入框位置_mode"]="box";
draw(drop,"输入框位置",true,40,10,120,26);
assert(!P(drop,"展开列表范围")&&!menuFrames.has(drop)&&!P(drop,"输入框位置_rects").trigger,"clear stale area");
const graph=obj("G",{"形式":"谱图","框位置_rects":{box:{x:2,y:3,w:20,h:10}},"框位置_mode":"exclude"});
assert(rectEditor(graph,"框位置","src",true).textContent.includes("排除区"),"exclude");
draw(graph,"框位置",true,2,3,12,8);
assert(graph.props["排除区域"][0].w===.5,"relative mask");
const o=i.input[0];o.props["允许读取当前值"]="是";
linkedOutput(o,i).click();
assert(i.output.at(-1).props["回读来源"]===o.id,"link");
{
  state.sel.inst="__reg";state.registers=[];render();
  const clickReg=t=>[...document.querySelectorAll(".reg-tools button")].find(b=>b.textContent===t).click();
  const change=(name,v)=>{const input=document.getElementById("reg-"+name);input.value=v;input.onchange();};
  window.confirm=()=>true;
  clickReg("＋ 新建");
  assert([...document.querySelectorAll(".reg-fields form>label")].map(x=>x.textContent).join()==="名称,数据类型,初始值,当前值,初始化方式,备注","register fields");
  {
    const prior=api,connected=BACKEND.on,origTimer=window.setTimeout;
    const out=document.getElementById("reg-当前值"),initial=document.getElementById("reg-初始值");
    const reg=state.registers[0],before=JSON.stringify(reg);
    const todo=[];
    let value=0,project=state.project_id;
    window.setTimeout=(fn,t,...args)=>t===500?todo.push(fn):origTimer(fn,t,...args);
    BACKEND.on=true;
    api=async (path,q)=>{
      assert(path==="/api/register/current"&&q.id===reg.id,"only selected register");
      return {available:q.project_id===project,revision:"rev",value};
    };
    try{
      render();
      const box=document.getElementById("reg-当前值");
      assert(!out.isConnected&&!initial.isConnected&&box.tagName==="OUTPUT","read only");
      await Promise.resolve();await Promise.resolve();
      assert(box.textContent==="0","zero");
      for(const [v,label] of [[false,"关闭"],[true,"开启"],["001","001"],["","（空文本）"],[[1,2],"1\n2"],[[[1,2],[3,4]],"1\t2\n3\t4"]]){
        value=v;await todo.shift()();assert(box.textContent===label,"refresh "+label);
      }
      state.project_id=projectKey();
      await todo.shift()();assert(box.textContent==="尚无运行值","new project");
      assert(JSON.stringify(reg)===before,"read never changes register");
      render();await todo.shift()();assert(!box.isConnected,"old editor detached");
    }finally{
      window.setTimeout=origTimer;api=prior;BACKEND.on=connected;state.project_id=project;
    }
  }
  assert(document.querySelectorAll("#reg-初始化方式 option").length===4,"4 modes");
  change("数据类型","文本");change("初始值","00123");change("备注","Sample");
  change("初始化方式",initModes[3]);
  const orig=state.registers[0];clickReg("复制");
  change("名称","A");change("初始值"," 01E5 ");
  assert(state.registers[1].props["初始值"]===" 01E5 "&&orig.props["初始值"]==="00123","text raw");
  clickReg("上移");assert(state.registers[0].name==="A","reorder");
  change("数据类型","数值表格");
  const dim=(k,v)=>{const q=document.querySelector('.reg-fields [aria-label="'+k+'"]');q.value=v;q.onchange();};
  dim("列数",3);dim("行数",2);
  const cell=document.querySelector(".reg-fields .grid-scroll input");
  cell.onpaste({preventDefault(){},clipboardData:{getData(){return "1\t2\t3\n4\t5\t6";}}});
  assert(P(state.registers[0],"初始值")[1][2]==="6","register grid paste");
  const notify=obj("通知");
  state.notifies.push(notify);const choices=registerChoices(notify);document.body.append(choices);choices.querySelector("input").click();choices.remove();
  assert(notify.regList.length===1&&notify.regList[0]===state.sel.reg,"register selection");
  clickReg("删除");assert(notify.regList.length===0,"remove from notices");
  assert(configData().project_id&&state.registers[0]===orig,"project id");
  const search=document.querySelector(".reg-tools input");
  search.value="absent";search.oninput();assert(document.querySelector(".reg-side").textContent.includes("没有匹配"),"register search");
  state.sel.inst=i.id;render();
  const sensor=obj("Gain",{"所在页面":i.page[0].id,"标签识别方式":"区域 OCR","标签文本":"Gain"});
  let release;
  const oldAPI=api;
  api=(url,params)=>{assert(url==="/api/label/ocr"&&params.text==="Gain","calibration data");return new Promise(r=>release=r);};
  draw(sensor,"框位置",true,10,20,90,60);
  draw(sensor,"框位置",true,95,36,145,56);
  assert(!P(sensor,"框位置_offset"),"no fallback while waiting");
  release({rect:{x:12,y:4,w:40,h:22},score:.98});await Promise.resolve();
  let off=P(sensor,"框位置_offset");
  assert(off.dx===73&&off.dy===12&&off.ocr.anchor.x===22&&off.ocr.area.x===10,"relative to OCR text");
  const stamp=calibrateOCR(sensor,"框位置");
  setProp(i,"output",sensor,"标签文本","Power",null);
  release({rect:{x:4,y:3,w:20,h:12},score:.95});await stamp;
  assert(!P(sensor,"框位置_offset")&&!P(sensor,"OCR定位"),"reject stale OCR");
  api=oldAPI;
}

{
  let steps=0;
  function checkGuide(type,props,want,opened){
    const ob=obj("示例",props), before=JSON.stringify(ob);
    const guide=guidePanel(type,ob,opened);
    assert(guide&&guide.classList.contains("guide"),type||opened);
    const key=opened||({input:"输入框位置",output:"框位置",page:"特征图"})[type];
    const plan=cropSteps(ob,key);
    assert(plan.map(s=>s.id).join(" ")===want,"exact steps "+key);
    assert(guide.querySelectorAll(".guide-tabs button").length===plan.length,"example count");
    for(const id of want.split(" ")){
      const button=guide.querySelector('[data-step="'+id+'"]');
      assert(button,"missing step "+id+" "+opened);
      button.click();
      const svg=guide.querySelector(".guide-body svg");
      assert(button.classList.contains("picked")&&svg.getAttribute("aria-label")===button.textContent+"示例",id);
      assert(!/NaN|undefined/.test(svg.outerHTML)&&svg.querySelector('rect[stroke-width="2"]'),id+" crop");
      const step=plan.find(s=>s.id===id);
      assert(svg.querySelector('rect[stroke-width="2"]').getAttribute("stroke")===step.color,"example color "+id);
      assert(guide.querySelector(".guide-body p").textContent===step.tip,"example hint");
      steps++;
    }
    assert(JSON.stringify(ob)===before,"guide changed calibration");
    const edit=rectEditor(ob,key,"source",type==="input"||type==="output",i);
    const tools=edit.querySelectorAll(".pick-tool"),views=edit.querySelectorAll(".pick-preview");
    assert(tools.length===plan.length&&views.length===plan.length,"tool and result counts "+key);
    plan.forEach((step,j)=>{
      const button=guide.querySelectorAll(".guide-tabs button")[j];
      assert(tools[j].dataset.step===step.id&&views[j].dataset.step===step.id,"same order");
      assert(tools[j].textContent.replace("框选","")===button.textContent&&views[j].getAttribute("aria-label")===step.title+"预览","matching titles");
      for(const item of [tools[j],views[j].parentNode,button])assert(item.style.getPropertyValue("--mark")===step.color,"matching colors "+key);
    });
  }
  assert(!guidePanel("instrument",i),"instrument has no shot");checkGuide("page",{},"crop");
  for(const k of "数字 文本 下拉 单选 开关 表格 滑块".split(" "))
    checkGuide("input",{"数据类型":k,"排列":"纵向","标签识别方式":"区域 OCR"},k==="下拉"?"label box trigger menu":"label box");
  for(const [k,v] of Object.entries({"输出框":"","指示灯":"","进度条":"","下拉框当前值":"","开关":"","图像特征":"","谱图":" xt yt","康托图":" xt yt cb zt"}))
    checkGuide("output",{"形式":k,"采样方式":"流程"},"label box"+v);
  checkGuide("output",{"形式":"谱图","采样方式":"自动"},"label box exclude");
  checkGuide("output",{"形式":"康托图","采样方式":"自动"},"label box exclude");
  for(const name of "特征图 按钮标签图 选中标记图 开启图 关闭图 滑块图 选项图_2 目标图 自定义图标 报错图形".split(" "))checkGuide(null,{},"crop",name);
  console.log("PASS guide steps",steps);
  assert(!objectRefs({props:{"备注":"o1"}}).length&&!flowRefs({name:"reg_set",data:{value:"o1"}}).length,"ignore literals");
  assert(flowRefs({name:"branch",data:{cond:{items:[{items:[{ref:"a",rhs:"输出参数",ref2:"b"}]}]}}}).join()==="a,b","nested reference");
  const page=obj("校准页",{"特征图":"old"});
  const item=obj("读数",{"所在页面":page.id,"框位置_offset":{dx:11}});
  i.page.push(page);i.output.push(item);markReviewedPage(page);page.props["特征图"]="new";
  assert(item.reviewPage===page.id&&page.previousShot==="old"&&P(item,"框位置_offset").dx===11,"page review");
  reviewWarning(item,i).querySelector("button").click();
  assert(!item.reviewPage&&!page.previousShot,"review complete");
  i.page.pop();i.output.pop();
}
{
  HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  HTMLDialogElement.prototype.close=function(){this.open=false;this.onclose?.();};
  const original=api,connected=BACKEND.on,calls=[],pause=()=>new Promise(resolve=>setTimeout(resolve,0));
  BACKEND.on=true;
  api=async(path,params)=>{
    calls.push(path);
    if(path.endsWith("once")){assert(params.ticket==="key","ticket");return {ok:true,ms:5,rows:[{key:"结果",value:"已完成"}]};}
    return {ok:true,ms:4,ticket:"key",image:"test",size:[100,100],marks:[{rect:[1,2,3,4],kind:"label",name:"命中"}],samples:[{value:1}]};
  };
  const cmd=obj("操作",{"点击方式":"单击"});
  chosenProcesses.set(i,{pid:20,created:10});testObj("command",cmd,i);await pause();
  const d=document.querySelector("dialog.obj-test"),go=d.querySelector(".execute");
  assert(go&&d.querySelector(".diag-mark")&&d.querySelector(".sample-list tbody tr"),"diagnosis");
  window.confirm=()=>false;go.click();assert(calls.join()==="/api/test/diagnose","cancel action");
  window.confirm=()=>true;go.click();go.click();await pause();
  assert(calls.join()==="/api/test/diagnose,/api/test/once"&&!d.querySelector(".execute")&&d.textContent.includes("已完成"),"exactly once");
  d.close();api=original;BACKEND.on=connected;
}

{
  const big=()=>document.getElementById("bigEdit");
  function current(id,count){
    const root=big(),tool=root.querySelector(".pick-tool.on"),example=root.querySelector(".guide-tabs .picked");
    assert(root.querySelector(":scope > .selection-head")&&root.querySelectorAll(".pick-preview").length===count,"fixed preview count "+id);
    assert(tool.dataset.step===id&&example.dataset.step===id&&root.querySelector(".selection-tip").textContent.includes(example.textContent),"linked selection "+id);
  }
  const pg=obj("临时页面",{"类型":"子页面"});
  const whole=guidePanel("page",pg).querySelector(".whole-example");
  assert(whole.querySelector("svg")&&!whole.querySelector('rect[stroke-width="2"]'),"whole page has no focus");
  i.page.push(pg);
  newFullShot(pg,"特征图",false,"page-source");
  current("crop",1);
  assert(!big().querySelector(".pick-preview img"),"no full-page selection preview");
  draw(pg,"特征图",false,4,3,18,30);
  draw(pg,"特征图",false,50,3,75,21);
  assert(big().querySelectorAll(".pick-preview img").length===2,"two labels");
  [...big().querySelectorAll("button")].find(b=>b.textContent==="撤销最后一个标签").click();
  assert(big().querySelectorAll(".pick-preview img").length===1,"label undo");
  const d=obj("下拉测试",{"数据类型":"下拉","所在页面":pg.id}),key="输入框位置";
  i.input.push(d);
  openBig(d,key,true,P(pg,"特征图"));current("label",4);
  draw(d,key,true,2,10,30,24);current("box",4);
  draw(d,key,true,40,10,95,24);current("trigger",4);
  draw(d,key,true,99,10,118,24);current("menu",4);
  draw(d,key,true,40,26,120,90);
  const area=P(d,"展开列表范围");
  assert(area.dx===0&&area.dy===16&&area.refW===55&&area.h===64,"inline menu relative to box");
  assert(big().querySelectorAll(".pick-preview img").length===4,"four previews");
  big().querySelector('.guide-tabs [data-step="label"]').click();current("label",4);
  big().querySelector('.pick-tool[data-step="menu"]').click();current("menu",4);
  assert(big().querySelector(".menu-capture"),"menu controls");
  const old=api;
  chosenProcesses.set(i,{pid:20,created:10});
  api=async path=>path.endsWith("process")?[{hwnd:10}]:{anchor:[-1,-7,55,14],image:"TEMP_ONLY",separate:true};
  await snapInto(d,"展开列表",i,false,5);
  current("menu",4);
  assert(big().querySelector(".imgwrap > img").getAttribute("src")==="TEMP_ONLY","delayed menu shown");
  draw(d,key,true,5,4,90,110);
  const savedMenu=P(d,"展开列表范围");
  assert(savedMenu.menuX===5&&savedMenu.menuY===4&&savedMenu.menuW===160&&savedMenu.menuH===120,"menu-local crop and reference size");
  assert(!JSON.stringify(d).includes("TEMP_ONLY"),"independent menu");
  big().querySelector('.pick-tool[data-step="box"]').click();current("box",4);
  assert(big().querySelector(".imgwrap > img").getAttribute("src")==="page-source","restored page");
  menuFrames.delete(d);
  openBig(d,key,true,P(pg,"特征图"));
  assert(big().querySelectorAll(".pick-preview img").length===4,"reopened menu preview");
  api=async path=>{
    if(path.endsWith("process"))return [{hwnd:10}];
    pg.props["特征图"]="new-source";return {image:"STALE"};
  };
  await snapInto(d,"展开列表",i,false,5);
  assert(!menuFrames.has(d),"ignore stale capture");
  api=old;
  bigEdit=null;renderBig();i.input.pop();i.page.pop();
  console.log("PASS enlarged page, dropdown and delayed menu previews");
}
})();
`;
w.eval(script+"\n"+test).then(()=>console.log("PASS object editor")).catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>w.close());
