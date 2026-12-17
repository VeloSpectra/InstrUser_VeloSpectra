const {JSDOM}=require("jsdom");
const path=require("node:path");
(async()=>{
 const errors=[];
 const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||path.join(__dirname,"../../frontend/index.html")),{
   resources:"usable",runScripts:"dangerously",pretendToBeVisual:true,
   beforeParse(w){
     w.showSaveFilePicker=()=>{};
     w.alert=m=>errors.push(m);w.confirm=()=>true;
     w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
     w.HTMLDialogElement.prototype.close=function(){this.open=false;this.onclose?.();};
     w.addEventListener("error",e=>errors.push(e.message));
   }
 });
 const w=dom.window;
 try{
  if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
  await w.eval(String.raw`(async()=>{
    const check=(x,msg)=>{if(!x)throw Error(msg)};
    const root=document.getElementById("root");
    const get=(selector,text)=>[...root.querySelectorAll(selector)].find(e=>e.textContent.includes(text));
    const inst=state.instruments[0],pg=inst.page[0];
    pg.props["特征图"]="data:image/png;base64,AA";
    get(".lv2 .tab","菜单命令").click();
    check(root.querySelector(".menu-example svg")&&!inst.menu.length,"empty state guide only");
    root.querySelector(".lv3 .tab.add").click();
    const o=inst.menu[0];
    check(o.steps.length===1,"default path");
    const before=JSON.stringify(o);
    const example=root.querySelector(".menu-example");
    const tabs=example.querySelectorAll(".guide-tabs button");
    check(tabs.length===4,"four example stages");
    ["菜单入口","菜单范围","展开项","最终项"].forEach((kind,i)=>{
      tabs[i].click();
      const svg=example.querySelector("svg");
      check(svg.getAttribute("aria-label").includes(kind)&&svg.querySelector('rect[stroke-width="2"]'),"highlight "+kind);
      check(svg.textContent.includes("设置")&&!svg.textContent.includes("积分时间"),"menu graphic");
    });
    check(example.querySelector("svg").textContent.includes("连续采集"),"terminal action");
    example.querySelector(".guide-heading button").click();
    check(example.querySelector(".guide-body").hidden,"guide collapse");
    render();
    check(root.querySelector(".menu-example .guide-tabs").hidden,"fold state");
    root.querySelector(".menu-example .guide-heading button").click();
    check(root.querySelector(".menu-example svg").textContent.includes("连续采集"),"preserve stage");
    check(JSON.stringify(o)===before,"guide must not modify configuration");
    check(guidePanel(null,o,"按钮标签图").textContent.includes("菜单入口"),"entry guide");
    check(get("button","测试展开")&&get("button","测试入口")&&get("button","完整执行"),"menu tests");
    o.props["所在页面"]=pg.id;o.props["按钮标签图_label"]="tpl";
    render();
    check(allObjects("command").some(([id,title])=>id===o.id&&title.includes("菜单")),"command picker");
    check(findObj(o.id).kind==="menu","lookup");
    const child=obj("二级",{"类型":"分页面","父页面":pg.id,"进入命令":o.id});
    inst.page.push(child);
    check(propsForm("page",child,inst).querySelector('option[value="'+o.id+'"]'),"page navigation");
    check(objectStatus("menu",o,inst).code==="missing","incomplete");
    BACKEND.on=true;chosenProcesses.set(inst,{pid:9,created:1});
    const calls=[];
    api=async(path,req)=>{
      calls.push([path,req]);
      if(path.endsWith("diagnose"))return {ok:true,ticket:"single"};
      return {ok:true,capture:{separate:true,image:"data:image/png;base64,AA"}};
    };
    await menuOperation(o,inst,"capture",0);
    check(calls.length===2&&calls[0][1].index===0&&calls[1][1].ticket==="single","calibration preview and confirm");
    check(bigEdit?.name==="菜单项"&&bigEdit.o===o.steps[0],"item selection");
    check(document.querySelector("#bigEdit .menu-example svg").textContent.includes("采集模式"),"expanded guide");
    document.querySelector("#bigEdit .guide-tabs button").click();
    check(bigEdit.name==="菜单项"&&calls.length===2,"example must not send inputs or change crop");
    bigEdit=null;o.steps[0].props["菜单项_label"]="template";render();
    check(objectStatus("menu",o,inst).code==="ready","calibrated");
    o.props["单级展开超时(秒)"]="0.05";
    check(objectStatus("menu",o,inst).code!=="ready","minimum timeout");
    o.props["单级展开超时(秒)"]="0.25";
    check(objectStatus("menu",o,inst).code==="ready","minimum for default stability");
    get("button","添加下一级").click();
    check(o.steps.length===2&&root.querySelector(".menu-step").textContent.includes("只展开子菜单"),"automatic prefix");
    check(!root.querySelector(".menu-step input[type=checkbox]"),"no mutable role flag");
    check(get(".menu-step button","延时手动标定"),"manual capture button");
    await menuOperation(o,inst,"manual",1,8);
    check(calls[2][1].menuMode==="manual"&&calls[2][1].index===1&&calls[2][1].delay===8,"manual capture request");
    check(bigEdit?.o===o.steps[1],"manual capture opens same selector");
    bigEdit=null;render();
    for(const field of ["菜单范围","菜单项"]){
      const guide=guidePanel(null,o.steps[1],field);
      check(guide.querySelector("svg").textContent.includes("连续采集"),"submenu illustration "+field);
    }
    get("button","下移").click();
    check(o.steps[1].props["菜单项_label"]&&root.querySelectorAll(".menu-step")[1].textContent.includes("最终命令"),"reorder roles");
    get(".menu-step button","删除").click();
    check(o.steps.length===1,"remove");
    const saved=JSON.stringify(o);
    api=async()=>({ok:false,error:"展开失败",ms:1,rows:[]});
    await menuOperation(o,inst,"capture",0);
    const failDialog=document.querySelector("dialog.obj-test");
    check(failDialog?.textContent.includes("改用延时手动标定")&&JSON.stringify(o)===saved,"failure offers manual without mutation");
    failDialog.close();
    copyObject(o);
    check(inst.menu[1].steps!==o.steps&&inst.menu[1].id!==o.id,"independent copy");
    check(deletionImpact(o).message.includes("二级"),"navigation reference tracking");
    const roundTrip=JSON.parse(JSON.stringify(inst));normalizeHome(roundTrip);
    check(roundTrip.menu[0].steps[0].props["菜单项_label"]==="template","project round trip");
  })()`);
  if(errors.length)throw Error(errors.join(" | "));
  console.log("Menu object editor OK");
 }finally{w.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
