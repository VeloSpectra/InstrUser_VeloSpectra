// Exercise actual DOM controls. File handles are in-memory test doubles.
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(value,msg)=>{if(!value)throw Error(msg)};
  const alerts=[];
  window.alert=m=>alerts.push(m);
  showView(document.querySelector('[data-view="flowView"]'));
  loadFlowData({drawflow:{F:{data:{}}}});
  workbench.reset();
  const input={id:"scan",name:"数值",props:{"数据类型":"数字"},values:["42"]};
  const generate=(...args)=>{
    const ui=valueTable(input);
    ui.querySelectorAll(".gen input").forEach((el,i)=>el.value=args[i]);
    ui.querySelector(".gen button").click();
    return input.values.join(",");
  };
  for(const [a,b,s,expected] of [
    ["0","4e-7","1e-7","0,0.0000001,0.0000002,0.0000003,0.0000004"],
    ["0","2E-10","1e-10","0,0.0000000001,0.0000000002"],
    ["0","0.3",".1","0,0.1,0.2,0.3"],
    ["-0.2","0.11","0.1","-0.2,-0.1,0,0.1"],
    ["1","1.00000000000000002","1e-17","1,1.00000000000000001,1.00000000000000002"],
    ["2e2","200","1e-17","200"]]){
      ok(generate(a,b,s)===expected,"range "+[a,b,s]+" got "+input.values);
  }
  for(const args of [["1","0","1"],["0","1","0"],["0","1","1e-15"],["","1","1"]]){
    ok(generate(...args)==="200"&&alerts.length===1,"invalid range changed list");
    alerts.length=0;
  }
  console.log("PASS exact scan lists, boundaries, invalid input and size guard");
  const pasted={...input,values:["0"]}, partner={...input,id:"partner",values:["4","5","6"]};
  const cell=valueTable(pasted).querySelector("tbody input");
  const paste=new Event("paste",{cancelable:true});
  Object.defineProperty(paste,"clipboardData",{value:{getData:()=>"1\r\n\r\n3\r\n"}});
  cell.dispatchEvent(paste);
  ok(paste.defaultPrevented&&pasted.values.join(",")==="1,,3","keep empty row from Excel");
  state.instruments[0].input.push(pasted,partner);
  const loop={id:"12",name:"loop",inputs:{},data:{refs:["scan","partner"]}};
  ok(nodeIssues(loop,{}).some(x=>x.includes("第 2 行"))&&loopRounds(loop.data)===0,"invalid pair");
  loop.data.combo="组合";
  ok(!nodeIssues(loop,{}).length&&loopRounds(loop.data)===6,"combination ignores empty row");
  loop.data.combo="配对";
  pasted.values[1]="2.1";
  ok(!nodeIssues(loop,{}).length&&loopRounds(loop.data)===3,"complete pair");
  partner.values[2]="bad";
  ok(nodeIssues(loop,{}).some(x=>x.includes("第 3 行")),"invalid number");
  state.instruments[0].input.splice(-2);
  console.log("PASS paste, original row numbers, paired and independent lists");
  const saved=[];
  const handle=(name,id)=>({
    name,
    async getFile(){
      const text=JSON.stringify({...configData(),project_id:id});
      return {name,text:async()=>text};
    },
    async createWritable(){
      let value;
      return {write:async text=>{value=JSON.parse(text)},close:async()=>saved.push([name,value.project_id])};
    }
  });
  const a=handle("A.json","A"), b=handle("B.json","B");
  const open=async h=>{window.showOpenFilePicker=async()=>[h];await openConfig()};
  await open(a);
  const dirty=()=>document.getElementById("fileName").classList.contains("dirty");
  for(const stage of ["createWritable","write","close"]){
    const bad=handle("bad.json","bad");
    const fail=async()=>{throw Error("expected "+stage)};
    if(stage==="createWritable")bad.createWritable=fail;
    else bad.createWritable=async()=>({write:async()=>{},close:async()=>{},[stage]:fail});
    window.showSaveFilePicker=async()=>bad;
    await saveConfig(true);
    ok(alerts.pop()?.includes("expected "+stage),"failed save-as "+stage);
    ok(state.project_id==="A"&&fileHandle===a&&fileName===a.name,"rollback "+stage);
    await saveConfig(false);
    ok(saved.pop().join()==="A.json,A","ordinary save after failure");
  }
  function delayed(h){
    let finish,entered;
    const gate=new Promise(resolve=>finish=resolve);
    const started=new Promise(resolve=>entered=resolve);
    const target={...h,async createWritable(){
      const w=await h.createWritable();
      return {...w,async close(){entered();await gate;await w.close()}};
    }};
    return {target,started,finish};
  }
  const pending=delayed(a);
  await open(pending.target);
  const first=saveConfig(false);
  await pending.started;
  await saveConfig(false);
  await open(b);
  addFlowNode("const",70,80,{value:"3"});
  workbench.checkDirty();
  pending.finish();await first;
  ok(fileHandle===b&&state.project_id==="B"&&fileName==="B.json"&&dirty(),"late close on wrong project");
  await saveConfig(false);
  ok(saved.length===2&&saved[0].join()==="A.json,A"&&saved[1].join()==="B.json,B","independent persisted ids");
  const after=delayed(handle("copy.json","copy"));
  window.showSaveFilePicker=async()=>after.target;
  const second=saveConfig(true);
  await after.started;
  newConfig();
  const fresh=state.project_id;
  after.finish();await second;
  ok(state.project_id===fresh&&fileHandle===null,"new project survives late save-as");
  const dest=handle("C.json","C");
  await open(b);
  window.showSaveFilePicker=async()=>dest;
  await saveConfig(true);
  ok(fileHandle===dest&&state.project_id!=="B"&&saved.at(-1)[1]===state.project_id,"successful save-as");
  ok(!alerts.length,"unexpected error "+alerts);
  console.log("PASS save failures, project switch, dirty flag, concurrent save, new and save-as");
}
(async()=>{
  const errors=[];
  const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||path.join(__dirname,"../../frontend/index.html")),{
    runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,
    beforeParse(w){w.showSaveFilePicker=async()=>{};w.confirm=()=>true;w.alert=m=>{throw Error(m)};w.addEventListener("error",e=>errors.push(e.message))}
  });
  const w=dom.window;
  try{
    if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
    await w.eval("("+run.toString()+")()");
    if(errors.length)throw Error(errors.join("\n"));
  }finally{w.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
