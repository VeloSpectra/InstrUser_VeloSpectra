// Run against the actual HTML and bundled Drawflow, optionally with a packaged server.
const {JSDOM}=require("jsdom"),path=require("node:path");
async function exercise(){
  const ok=(test,msg)=>{if(!test)throw Error(msg)}, $=id=>document.getElementById(id);
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms)), flush=()=>Promise.resolve();
  const event=(target,type,attrs={})=>target.dispatchEvent(new MouseEvent(type,{bubbles:true,cancelable:true,...attrs}));
  const key=(k,ctrlKey=false)=>document.body.dispatchEvent(new KeyboardEvent("keydown",{key:k,ctrlKey,bubbles:true,cancelable:true}));
  showView(document.querySelector('[data-view="flowView"]'));
  loadFlowData({drawflow:{F:{data:{}}}});
  state.instruments=[];state.notifies=[];state.registers=[{name:"A",id:"a",props:{"数据类型":"数值","初始值":"0"}}];state.registers.forEach(normalizeRegister);
  workbench.reset();
  const add=(t,d={},x=80)=>addFlowNode(t,x,100,d),seq=(a,b,o=1,i=1)=>editor.addConnection(a,b,"output_"+o,"input_"+i);
  const start=add("start"),a=add("array_op",{},210),b=add("stats",{op:"求和"},420),sink=add("reg_set",{ref:"a"},560),end=add("end",{},780);
  seq(start,sink);seq(sink,end);seq(a,b,2,2);seq(b,sink,2,2);
  await flush();showNodeProps(a);
  const choose=(label,value)=>{
    const field=$("propBody").querySelector('[aria-label="'+label+'"]');
    ok(field,"missing "+label);field.value=value;field.dispatchEvent(new Event(field.tagName==="SELECT"?"change":"input",{bubbles:true}));
  };
  choose("长度","3");choose("初值","7");choose("备注","第一行\n<test>");
  ok($("node-"+a).querySelector(".wb-note").textContent==="第一行\n<test>","note");
  key("z",true);ok(!curNodes()[a].data.note,"undo note");key("y",true);ok(curNodes()[a].data.note,"redo note");
  showNodeProps(a);choose("初值来源","数据输入");
  ok(dinOf(curNodes()[a])[1]==="初值","dynamic input");
  key("z",true);ok(dinOf(curNodes()[a]).length===0,"undo source");
  const point={pos_x:350,pos_y:90};
  const g=editor.export();g.drawflow.F.data[a].outputs.output_2.connections[0].points=[point];
  editor.import(g);refreshAll();await flush();
  const mouse=(id,opts={})=>event($("node-"+id).querySelector(".nd-head"),"mousedown",{ctrlKey:true,...opts});
  mouse(a);mouse(b);
  ok(document.querySelectorAll(".multi").length===2,"multi-select");
  mouse(a,{ctrlKey:false,clientX:50,clientY:50});
  event(document,"mousemove",{clientX:80,clientY:70});event(document,"mouseup",{clientX:80,clientY:70});
  ok(curNodes()[a].pos_x===240&&curNodes()[b].pos_x===450&&curNodes()[a].outputs.output_2.connections[0].points[0].pos_x===380,"group move");
  key("c",true);key("v",true);
  const copies=Object.values(curNodes()).filter(n=>![start,a,b,sink,end].includes(+n.id));
  const [x,y]=copies;
  ok(copies.length===2&&String(x.outputs.output_2.connections[0].node)===String(y.id)&&!y.outputs.output_2.connections.length,"copy inner wires");
  ok(x.data.note&&x.outputs.output_2.connections[0].points[0].pos_x===416,"copy note + reroute");
  key("Delete");ok(Object.keys(curNodes()).length===5,"delete group");
  key("z",true);ok(Object.keys(curNodes()).length===7,"undo group delete");
  key("z",true);ok(Object.keys(curNodes()).length===5,"undo paste");
  key("z",true);ok(curNodes()[a].pos_x===210,"undo move");
  key("y",true);ok(curNodes()[a].pos_x===240,"redo move");
  $("wbSelect").click();
  event(editor.container,"mousedown",{clientX:-5,clientY:-5});event(document,"mouseup",{clientX:50,clientY:50});
  ok(document.querySelectorAll(".multi").length===5,"marquee selection");key("Escape");
  const now=Date.now();workbench.checkDirty();workbench.tick(now+1199000);ok($("saveReminder").hidden,"reminder early");
  workbench.tick(now+1201000);ok(!$("saveReminder").hidden,"reminder 20 minutes");
  $("dismissReminder").click();ok($("saveReminder").hidden,"reminder dismiss");
  workbench.saved();workbench.tick(now+3600000);ok($("saveReminder").hidden,"clean project");
  const saved=configData();ok(saved.schema_version===5,"schema");upgradeFlow(saved.flow,saved.schema_version);loadFlowData(saved.flow);workbench.reset();
  ok(curNodes()[a].data.note&&curNodes()[a].data.arg0==="3","save/reload");
  // Check that cancelling the save picker does not mark an edited project clean.
  showNodeProps(a);choose("备注","edited");
  workbench.checkDirty();
  window.showSaveFilePicker=async()=>{throw new DOMException("cancel","AbortError")};
  await saveConfig(true);
  ok($("fileName").classList.contains("dirty"),"cancel retains dirty flag");
  let persisted=null;
  window.showSaveFilePicker=async()=>({name:"local-test.json",createWritable:async()=>({write:async text=>{persisted=JSON.parse(text)},close:async()=>{}})});
  await saveConfig(false);
  ok(!$("fileName").classList.contains("dirty")&&persisted.flow.drawflow.F.data[a].data.note==="edited","save resets reminder");
  workbench.reset();
  editor.removeSingleConnection(String(a),String(b),"output_2","input_2");await flush();
  ok(!curNodes()[b].inputs.input_2.connections.length,"disconnect");
  key("z",true);
  ok(curNodes()[b].inputs.input_2.connections.length===1&&curNodes()[a].outputs.output_2.connections[0].points.length===1,"restore both ends and bend");
  editor.addModule("F2");switchFlow("F2");await flush();
  const other=add("const",{value:"0"});await flush();
  switchFlow("F");await flush();
  key("z",true);ok(editor.module==="F2"&&!curNodes()[other],"undo on affected flow");
  key("y",true);ok(editor.module==="F2"&&curNodes()[other],"redo on affected flow");
  switchFlow("F");await flush();
  loadFlowData(persisted.flow);workbench.reset();
  console.log("PASS cancelled/successful save, disconnect undo, cross-flow undo and redo");
  event($("node-"+sink),"contextmenu",{button:2});
  ok($("node-"+sink).classList.contains("has-break"),"right click breakpoint");
  const cfg=configData();cfg.settings={};delete cfg.flow.drawflow["邮件命令"];
  const accept=endpointProbes.begin(cfg,"F"),started=workbench.start(cfg,"F");
  ok(cfg._breakpoints.join()==sink&&!configData()._breakpoints,"session breakpoint");
  console.log("PASS selection, group move, copy, delete, undo/redo, notes, 20 min reminder and breakpoint UI");
  if(window.testToken){
    BACKEND.token=window.testToken;
    let health;for(let i=0;i<80;i++){try{health=await api("/api/health");break}catch{await wait(200)}}
    ok(health?.pid===window.testPid,"health");ok((await api("/api/selfcheck")).ok,"OCR");
    const request={flow:"F",config:cfg,step:false};
    await api("/api/run/check",request);
    let s=await api("/api/run/start",request);accept();started();
    for(let i=0;i<80&&s.status!=="paused";i++){await wait(30);s=await api("/api/run/state");}
    showRun(s);ok(s.status==="paused"&&s.break_at==sink&&s.registers[0].value===0&&$("node-"+sink).classList.contains("wb-hit"),"pause before write");
    $("wbClear").click();await workbench.ready();
    s=await api("/api/run/step",{});
    for(let i=0;i<80&&(!s.registers[0].value||s.status!=="paused");i++){await wait(30);s=await api("/api/run/state");}
    showRun(s);ok(s.status==="paused"&&s.registers[0].value===21,"single step");
    await api("/api/run/resume",{});
    for(let i=0;i<80;i++){await wait(30);s=await api("/api/run/state");if(!s.busy)break;}
    showRun(s);ok(s.status==="finished"&&s.registers[0].value===21,"finished");
    ok($("wireBody").textContent.includes("21"),"wire value");
    console.log("PASS packaged OCR, array -> sum -> breakpoint -> step write 21 -> resume -> end");
  }
  workbench.update({status:"running",probes:[{session:"other"}],trace:[[1,"F",String(a),String(b),"output_2","input_2"]]});
  ok(document.querySelector(".connection.wb-pulse"),"wire pulse");
  $("wbHighlight").click();ok(!document.querySelector(".wb-pulse"),"disable highlight");
  for(const type of PROCESS_TYPES){
    const id=add(type);showNodeProps(id);
    if(type!=="select_value")for(const op of Object.keys(PROCESS_OPS[type])){
      choose("处理方式",op);ok(curNodes()[id].data.op===op,"op "+op);
    }
  }
  for(const type in NODE_TYPES){const id=add(type);showNodeProps(id);ok($("propBody").querySelector(".wb-comment"),"notes "+type);}
  console.log("PASS processing palette, execution highlight and notes on every node type");
}
(async()=>{
 const errors=[];
 const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||path.join(__dirname,"../../frontend/index.html")),{
  runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,beforeParse(w){
    w.showSaveFilePicker=async()=>{};w.alert=m=>{throw Error(m)};w.confirm=()=>true;
    w.addEventListener("error",e=>errors.push(e.message));
    if(process.env.VTOKEN){
      w.testToken=process.env.VTOKEN;w.testPid=+process.env.VPID;
      w.fetch=(url,opt)=>fetch("http://127.0.0.1:"+process.env.VPORT+url,opt);
    }
  }});
 const w=dom.window;
 try{
   if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
   await w.eval("("+exercise.toString()+")()");
   if(errors.length)throw Error(errors.join("\n"));
 }finally{w.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
