// 从分发目录也可以直接检查外部脚本、样式与 HTML 的组合。
const {JSDOM}=require("jsdom");
const path=require("node:path");
(async()=>{
 const html=path.resolve(process.argv[2]||path.join(__dirname,"../../frontend/index.html"));
 const errors=[];
 const dom=await JSDOM.fromFile(html,{
   resources:"usable",runScripts:"dangerously",pretendToBeVisual:true,
   beforeParse(w){
     w.showSaveFilePicker=()=>{};
     w.alert=m=>errors.push(m);
     w.confirm=()=>true;
     w.addEventListener("error",e=>errors.push(e.message));
   }
 });
 const w=dom.window;
 try{
  if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
  await w.eval(String.raw`(async()=>{
    const check=(test,what)=>{if(!test)throw Error(what)};
    const root=document.querySelector("#root"), q=s=>root.querySelector(s);
    const i=state.instruments[0],pg=i.page[0],name="Gain";
    pg.props["特征图"]="data:image/png;base64,";
    check(!q(".shot")&&!q(".guide")&&!root.textContent.includes("身份图"),"instrument requires no image");
    const oldApi=api, priorWindows=BACKEND.windows;
    const win=h=>({hwnd:h,title:"同名",process:"app",cls:"类",pid:90,created:10.25,rect:[0,0,230,120]});
    BACKEND.windows=[win(11),win(12)];render();
    const selector=q('[aria-label="配置进程"]');
    check(selector.options.length===2,"one entry per process");
    selector.value="90";selector.onchange();
    check(windowTarget(i).pid===90&&!P(i,"窗口")&&!JSON.stringify(configData()).includes('"pid":'),"runtime-only PID");
    let windows=BACKEND.windows,received=[];
    api=async(url,args)=>{
      if(url==="/api/windows/process")return windows;
      if(url==="/api/snapshot"){received.push(args.window.hwnd);return {image:"data:image/png;base64,AA"};}
      throw Error(url);
    };
    const snap=()=>snapInto(pg,"特征图",i,false);
    const pick=snap();await Promise.resolve();
    const findText=(tag,str)=>[...document.querySelectorAll(tag)].find(d=>d.textContent===str);
    const second=findText("div","2. 同名 · 类 · 230 × 120");
    check(second,"choose same PID window");second.click();await pick;
    check(received.join()==="12","explicit second window");
    bigEdit=null;renderBig();
    const cancel=snap();await Promise.resolve();findText("button","取消").click();await cancel;
    check(received.length===1,"cancel snapshot");
    windows=[win(33)];await snap();
    check(received.join()==="12,33","direct capture after replacement");
    bigEdit=null;renderBig();
    api=oldApi;BACKEND.windows=priorWindows;
    selectObject(objectEntries().find(x=>x.o===pg));
    check(!q(".actions").textContent.includes("删除")&&!q("form.props input[type=text]"),"home fields locked");
    setProp(i,"page",pg,"名称","改名",null);
    setProp(i,"page",pg,"类型","弹窗",null);
    delObj(pg);
    check(i.page[0]===pg&&pg.name==="主页"&&!childPage(pg),"home immutable");
    const old={props:{"身份图":"old","窗口":{"pid":56}},page:[obj("Other",{"类型":"分页面"}),obj("旧名",{"类型":"主页","特征图":"old"})]};
    const originalId=old.page[1].id;
    normalizeHome(old);
    check(old.page[0].id===originalId&&old.page[0].name==="主页"&&P(old.page[0],"特征图")==="old"&&P(old.page[1],"父页面")===originalId&&!P(old,"窗口")&&!P(old,"身份图"),"legacy home preserved");
    const a=obj(name,{"所在页面":pg.id,"数据类型":"数字","允许读取当前值":"是"});
    a.values=["1","2"];i.input.push(a);
    const b=obj(name,{"回读来源":a.id,"所在页面":pg.id});i.output.push(b);
    const n=obj("报告",{"收件人":"qa@example.invalid"});state.notifies=[n];n.outList=[b.id];
    const r=obj("全局值",{"初始值":"7"});state.registers=[r];n.regList=[r.id];
    const step={name:"read_output",data:{ref:b.id},inputs:{},outputs:{}};
    pendingFlow={drawflow:{"采集":{data:{"1":step}},"假匹配":{data:{"1":{name:"reg_set",data:{ref:r.id,value:b.id}}}}}};
    render();
    const search=v=>{
      const field=q(".lv1 > .tabs > .name-search input");
      field.value=v;field.dispatchEvent(new Event("input",{bubbles:true}));
      q(".name-search button").click();
      return [...root.querySelectorAll(".name-matches button")];
    };
    check(q(".lv1 > .tabs").lastChild.matches(".name-search"),"top right");
    for(const miss of ["Ga","gain","Gain ","7","输入参数"])
      check(!search(miss).length&&q(".name-matches").textContent.includes("未找到"),"not exact "+miss);
    const results=search(name);
    check(results.length===2&&results[0].textContent.includes("输入参数")&&results[1].textContent.includes("输出参数"),"same name results");
    results[1].click();
    check(state.sel["output:"+i.id]===b.id&&state.sel["lv2:"+i.id]==="output","output navigation");
    const usage=q(".object-usage").textContent;
    check(usage.includes("采集")&&usage.includes("报告")&&!usage.includes("假匹配"),"typed refs");
    state.sel.regSearch="absent";search(r.name);
    check(q(".reg-side tr.active")&&state.sel.reg===r.id,"register routing");
    search(n.name);check(state.sel.ntf===n.id,"notice routing");
    search(pg.name);check(q(".page-current").textContent.includes(pg.name),"page routing");
    function checkPageForm(page,review=false){
      const f=q(".page-browser form.props");
      const labels=[...f.querySelectorAll(":scope > label")];
      const expected=FIELDS.page.filter(([name,,show])=>name&&(!show||show(page))).map(([name])=>name);
      check(labels.map(el=>el.textContent).join()===expected.join(),"page fields in order");
      const summary=f.querySelector(":scope > .recheck");
      check(review?summary===f.firstElementChild&&getComputedStyle(summary).gridColumn==="2":
        !summary&&f.firstElementChild===labels[0],"no orphan cell before page fields");
      for(const label of labels){
        const field=label.nextElementSibling;
        check(field.matches("input,select,.page-fixed,.shot"),"value for "+label.textContent);
        check(getComputedStyle(label).gridColumn==="1"&&getComputedStyle(field).gridColumn==="2","columns "+label.textContent);
      }
      if(childPage(page))check(f.querySelector(".page-fixed").textContent.includes(pageName(i,P(page,"父页面"))),"inherited parent");
      else check(f.querySelectorAll(".page-fixed").length===2,"read-only home values");
    }
    checkPageForm(pg);
    a.reviewPage=pg.id;render();checkPageForm(pg,true);
    delete a.reviewPage;render();checkPageForm(pg);
    const topPage=()=>[...root.querySelectorAll(".lv2 > .tabs > .tab")].find(t=>t.textContent.includes("页面"));
    const rows=()=>[...root.querySelectorAll(".page-strip")];
    const clickPage=p=>[...root.querySelectorAll(".page-strip .tab")].find(x=>x.title===p.name).click();
    const branch=(name,parent)=>obj(name,{"类型":"分页面","父页面":parent.id});
    const p2=branch("子页面2",pg),p3=branch("子页面3",pg);
    const p21=branch("子页面2的子页面1",p2),p22=branch("子页面2的子页面2",p2);
    const p211=branch("第三层",p21);
    i.page.push(p2,p3,p21,p22,p211);
    topPage().click();
    check(rows().length===1&&q(".page-current").textContent==="主页"&&!q(".page-strip .active"),"root panel");
    clickPage(p2);
    check(rows().length===2&&rows()[0].querySelector(".active").textContent===p2.name&&
      rows()[1].textContent.includes(p21.name)&&rows()[1].textContent.includes(p22.name)&&
      q(".page-browser form input").value===p2.name,"selected parent with children below");
    checkPageForm(p2);
    const browser=q(".page-browser");
    Object.defineProperty(browser,"clientWidth",{value:950});
    browser.getBoundingClientRect=()=>({left:50,width:950});
    topPage().getBoundingClientRect=()=>({right:192});
    rows()[0].querySelector(".active").getBoundingClientRect=()=>({right:382});
    alignPageStrips();
    check(rows()[0].style.paddingLeft==="142px"&&rows()[1].style.paddingLeft==="332px","align next strip with selected right edge");
    clickPage(p21);check(rows().length===3&&rows()[2].textContent.includes("第三层"),"expand recursively");
    clickPage(p3);check(!q(".page-browser").textContent.includes(p21.name)&&rows().length===2,"collapse old branch");
    topPage().click();check(rows().length===1&&state.sel["page:"+i.id]===pg.id,"page tab returns home");
    search(p211.name);check(rows().length===4&&q(".page-current").textContent===p211.name,"deep search");
    checkPageForm(p211);
    p211.props["类型"]="弹窗";render();checkPageForm(p211);
    p211.props["类型"]="分页面";render();
    console.log("PASS page property columns, home, nested pages, popup and review summary");
    rows()[1].querySelector(".add").click();
    const added=i.page.at(-1);
    check(P(added,"父页面")===p2.id&&rows().length===3,"add child at correct level");
    delObj(added);check(state.sel["page:"+i.id]===p2.id,"return to parent");
    clickPage(p21);clickPage(p2);check(rows().length===2,"select ancestor");
    console.log("PASS nested horizontal page tabs, layout, search, creation, deletion and home");
    const select=o=>selectObject(objectEntries().find(x=>x.o===o));
    const duplicate=o=>{
      select(o);
      const entry=objectEntries().find(x=>x.o===o);
      const buttons=[...root.querySelectorAll(entry.type==="register"?".reg-tools button":"form.props .actions button")];
      const ix=buttons.findIndex(btn=>btn.textContent==="删除");
      const home=entry.type==="page"&&!childPage(o);
      const btn=home?buttons.find(b=>b.textContent==="复制"):buttons[ix+1];
      check((home?ix===-1:ix>=0)&&btn.textContent==="复制","button order "+entry.type);
      const len=entry.list.length;
      btn.click();
      const copy=entry.list[entry.list.indexOf(o)+1];
      check(entry.list.length===len+1&&copy.id!==o.id&&copy.props!==o.props&&!root.textContent.includes(copy.id),"unique hidden ID "+entry.type);
      check(copy.name===copy.props["名称"]&&copy.name!==o.name,"copy name");
      return copy;
    };
    const copied=duplicate(a);
    copied.values[0]="99";copied.props["数据类型"]="文本";
    check(a.values[0]==="1"&&P(a,"数据类型")==="数字"&&P(b,"回读来源")===a.id,"deep copy");
    check(duplicate(a).name!==copied.name,"copy name collision");
    const another=duplicate(b);
    check(!q(".object-usage").textContent.includes("采集")&&P(another,"回读来源")===a.id,"no inbound copy");
    duplicate(i.error[0]);duplicate(i.command[0]);
    const cp=duplicate(pg);
    check(childPage(cp)&&P(cp,"父页面")===pg.id&&!P(cp,"退出命令"),"home copy");
    check(duplicate(r).revision!==r.revision,"register identity");
    const nc=duplicate(n);nc.outList.pop();check(n.outList.length===1,"notice copy");
    const ci=duplicate(i);
    check(ci.page.length===1&&!childPage(ci.page[0])&&!P(ci,"窗口")&&!ci.command.length,"single object only");
    search(i.name);check(state.sel.inst===i.id&&state.sel["lv2:"+i.id]==="info","instrument routing");
    const all=objectEntries();
    check(new Set(all.map(x=>x.o.id)).size===all.length,"all ids distinct");
    const dot=()=>q(".lv3 .tab.active .config-dot");
    select(a);check(dot().classList.contains("missing"),"incomplete");
    Object.assign(a.props,{"标签图":"image","输入框位置_offset":{dx:2,dy:0,w:10,h:10}});
    render();check(dot().classList.contains("ready"),"ready");
    a.reviewPage=pg.id;render();check(dot().classList.contains("review"),"review");
    delete a.reviewPage;a.props["最小值"]=3;a.props["最大值"]=1;
    render();check(dot().classList.contains("error"),"invalid range");
    delete a.props["最小值"];
    const blocked=deletionImpact(pg);
    check(blocked.blocked&&blocked.message.includes(cp.name)&&blocked.message.includes("报告"),"page protection");
    const before=JSON.stringify(configData().instruments);
    let prompt;
    window.confirm=msg=>{prompt=msg;return false;};delObj(a);
    check(prompt.includes("输出参数")&&prompt.includes("报告")&&prompt.includes("采集")&&!prompt.includes("假匹配")&&!prompt.includes(a.id),"impact");
    check(before===JSON.stringify(configData().instruments),"cancel intact");
    const saved=JSON.parse(JSON.stringify(configData()));
    window.confirm=()=>true;delObj(a);
    check(!i.input.includes(a)&&objectStatus("output",b,i).code==="error"&&step.data.ref===b.id,"broken link visible without flow rewrite");
    const open=async data=>{
      window.showOpenFilePicker=async()=>[{getFile:async()=>({name:"example.json",text:async()=>JSON.stringify(data)})}];
      await openConfig();
    };
    await open(saved);
    check(findObj(a.id)&&findObj(b.id)&&flowsUsing([b.id]).includes("采集"),"round trip");
    const legacy=JSON.parse(JSON.stringify(saved));
    legacy.instruments[0].id="o10";delete legacy.instruments[0].error[0].id;
    await open(legacy);
    check(state.instruments[0].id==="o10"&&state.instruments[0].error[0].id,"legacy and missing ids");
    const malformed=JSON.parse(JSON.stringify(saved));malformed.registers[0].id=n.id;
    const prior=state.instruments;
    let warning;window.alert=msg=>warning=msg;
    await open(malformed);
    check(state.instruments===prior&&warning.includes("重复")&&!warning.includes(n.id),"ambiguous IDs");
    console.log("PASS 2.9.2 exact search, 8 object types, identity, 4 statuses, references, deletion and reopen");
  })()`);
  if(errors.length)throw Error(errors.join("\n"));
 }finally{w.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
