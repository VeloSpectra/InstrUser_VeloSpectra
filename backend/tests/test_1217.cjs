// 1.2.17 – real editor and Drawflow, no external services.
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(b,s)=>{if(!b)throw Error(s)};
  showView(document.querySelector('[data-view="flowView"]'));
  state.instruments=[];state.notifies=[];
  state.registers=[{name:"R",id:"r",props:{"数据类型":"数值","初始值":0}}];
  state.registers.forEach(normalizeRegister);
  const reset=()=>{loadFlowData({drawflow:{F:{data:{}}}});workbench.reset()};
  const add=(t,d={})=>addFlowNode(t,80,80,d);
  const wire=(a,b,o=1,i=1)=>editor.addConnection(a,b,"output_"+o,"input_"+i);
  const count=id=>curNodes()[id].inputs.input_1.connections.length;
  const title=id=>document.querySelector("#node-"+id+" .input_1").title;
  const cond={items:[{ref:"r",cmp:"<",value:"3"}]};
  for(const t of ["loop","while"]){
    reset();
    const start=add("start"),lp=add(t,{mode:"固定次数",n:"3",cond}),end=add("end"),
          br=add("branch",{cond}),sink=add("reg_set",{ref:"r",src:"固定值",value:"3"});
    wire(start,lp);wire(lp,br);wire(lp,end,2);wire(br,lp);wire(br,sink,2);wire(sink,lp);
    await Promise.resolve();
    ok(count(lp)===3&&NODE_TYPES[t].ins===1,t+" single execution input");
    ok(title(lp).includes("3 条线")&&title(lp).includes("任一"),t+" tooltip");
    showNodeProps(lp);
    ok(document.getElementById("portRule").textContent.includes("3 条线"),"properties");
    ok(!checkFlow().length,checkFlow().join(" "));
    workbench.capture();
    editor.removeSingleConnection(sink,lp,"output_1","input_1");
    await Promise.resolve();
    ok(count(lp)===2&&title(lp).includes("2 条线"),"disconnect");
    workbench.history();
    ok(count(lp)===3&&title(lp).includes("3 条线"),"undo");
    const graph=JSON.parse(JSON.stringify(configData().flow));
    loadFlowData(graph);
    ok(count(lp)===3&&title(lp).includes("3 条线"),"reopen");
  }
  for(const t of ["while","wait","branch"]){
    reset();
    const id=add(t,{mode:"满足条件",nin:"3",cond:{items:[{ref:"@1",rhs:"输出参数",ref2:"@3",cmp:"="}]}}),
          a=add("const",{valueType:"数值",value:"1"}),b=add("const",{valueType:"数值",value:"2"});
    wire(a,id,1,2);wire(b,id,1,4);
    ok(dinConnected(curNodes()[id],0)&&dinConnected(curNodes()[id],2),"independent data inputs");
    ok(document.querySelector("#node-"+id+" .input_3").style.display==="none","inactive input");
    wire(b,id,1,2);
    const p=curNodes()[id].inputs.input_2.connections;
    ok(p.length===2&&String(p[0].node)===String(a)&&String(p[1].node)===String(b),"two alternatives on one port");
    loadFlowData(JSON.parse(JSON.stringify(configData().flow)));
    ok(curNodes()[id].inputs.input_2.connections.length===2,"restore both data sources");
  }
  reset();
  const one=add("const",{valueType:"数值",value:"3"}),two=add("const",{valueType:"数值",value:"4"});
  const dst=add("reg_set",{ref:"r",src:"连入的值"});
  wire(one,dst,1,2);wire(two,dst,1,2);
  const cfg=configData();
  endpointProbes.begin(cfg,"F")();
  const sample={node:String(dst),port:"input_2",value:4,time:1,count:1};
  endpointProbes.update({probes:[{flow:"F",project:state.project_id,session:cfg._probe_session,
    points:[sample],wires:[{...sample,source:String(two),output:"output_1"}]}]});
  const vals=[...document.querySelectorAll("#wireBody .probe-value")].map(b=>b.textContent);
  ok(vals.length===2&&vals[0]==="尚无数据"&&vals[1]==="4","per-wire samples "+vals);
  reset();
  const sel=add("select_value");
  showNodeProps(sel);
  ok(document.getElementById("propBody").textContent.includes("真值和假值都就绪"),"selector");
  console.log("PASS 1.2.17 control merges, returns, undo, reopen, data inputs, selector");
}
(async()=>{
  const errors=[];
  const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||path.join(__dirname,"../../frontend/index.html")),{
    runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,
    beforeParse(w){w.confirm=()=>true;w.alert=m=>{throw Error(m)};w.addEventListener("error",e=>errors.push(e.message))}
  });
  const w=dom.window;
  try{
    if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
    await w.eval("("+run.toString()+")()");
    if(errors.length)throw Error(errors.join("\n"));
  }finally{w.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
