// Node + jsdom. Exercises Drawflow, including the connection creation event.
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(v,m)=>{if(!v)throw Error(m)};
  showView(document.querySelector('[data-view="flowView"]'));
  const param=(seq,order,value)=>({seq,order,kind:seq===3?"写入":"读取",inst:"模拟仪器",name:"温度",t:"10:00:00.001",value});
  const rows=()=>[...document.querySelectorAll("#paramRows tr")].map(r=>r.lastChild.textContent).join(",");
  showParameters({history_start:0,parameters:[param(1,20,42)]});
  const updates=[param(2,10,0),param(3,30,25),param(4,40,25)];
  showParameters({history_start:0,parameters:updates});
  showParameters({history_start:0,parameters:updates});
  ok(rows()==="0,42,25,25","delayed measurements, repeated writes, poll deduplication");
  showParameters({history_start:4,parameters:[]});
  ok(rows()==="","new run clears history");
  const reset=()=>{loadFlowData({drawflow:{F:{data:{}}}});workbench.reset()};
  const add=(name,d={})=>String(addFlowNode(name,40,60,d));
  const wire=(a,b,j=1,i=1)=>{
    editor.addConnection(a,b,"output_"+j,"input_"+i);
    return curNodes()[a].outputs["output_"+j].connections.some(c=>String(c.node)===b);
  };
  reset();
  state.registers=[{id:"r",name:"r",props:{"数据类型":"数值","初始值":0}}];
  const cond={items:[{ref:"r",cmp:"=",value:"0"}]};
  const s=add("start"),a=add("calc",{a:"7",b:"1"}),w=add("reg_set",{ref:"r"}),e=add("end");
  ok(wire(s,a)&&wire(a,w)&&wire(w,e)&&wire(a,w,2,2),"main setup");
  const m=add("monitor",{trig:"满足条件",from:s,to:e,cond}),r=add("reg_get",{ref:"r"}),
        b=add("calc",{b:"1"}),z=add("monitor_end");
  ok(wire(m,b)&&wire(b,z)&&wire(m,z,2)&&wire(r,b,2,2),"isolated monitor");
  const dest=add("reg_set",{ref:"r"});
  editor.removeSingleConnection(b,z,"output_1","input_1");
  ok(wire(b,dest)&&wire(b,dest,2,2)&&wire(dest,z),"handler data");
  ok(!checkFlow().length,checkFlow().join());
  ok(!wire(a,b,2,2),"main to monitor must not be added as an OR alternative");
  ok(!wire(b,w,2,2),"monitor to main");
  ok(!wire(a,z,3),"error path to monitor");
  ok(!wire(b,e,3),"error path to main");
  const c=add("const",{value:"1",valueType:"数值"});
  ok(wire(c,a,1,2)&&!wire(c,b,1,2),"shared constant");
  const p=add("calc",{a:"1",b:"1"});
  ok(wire(p,b,2,2)&&!wire(a,p,2,2),"indirect bridge");
  ok(!checkFlow().length,checkFlow().join());
  showNodeProps(z);
  ok(!document.querySelector('#propBody input[aria-label*="超时"]'),"no handler deadline");
  ok(document.querySelector("#propBody").textContent.includes("配对监控器 #"+m),"show pair");
  const saved=configData().flow;
  ok(!Object.hasOwn(saved.drawflow.F.data[z].data,"timeout"),"no stored timeout");
  loadFlowData(saved);workbench.reset();showNodeProps(z);
  ok(document.querySelector("#propBody").textContent.includes("配对监控器 #"+m),"reload pair");
  const bad=configData().flow;
  bad.drawflow.F.data[w].inputs.input_2.connections.push({node:b,input:"output_2"});
  loadFlowData(bad);workbench.reset();
  ok(checkFlow().some(x=>x.includes("不能共用")),"loaded cross wire");
  reset();
  const entry=add("start"),end=add("end");
  wire(entry,end);
  const first=add("monitor",{trig:"满足条件",cond,from:entry,to:end}),exit=add("monitor_end");
  ok(monitorPairs(curNodes()).issues.length===1,"missing pair");
  ok(wire(first,exit),"pair");
  const second=add("monitor",{trig:"满足条件",cond,from:entry,to:end});
  ok(!wire(second,exit),"shared endpoint");
  const other=add("monitor_end");
  ok(wire(first,other,2)&&monitorPairs(curNodes()).issues.some(t=>t.includes("2 个")),"ambiguous pair");
  console.log("PASS isolated monitor wires, pairing and import");
  reset();
  const start=add("start"),main=add("wait",{mode:"固定时间",sec:"0"}),finish=add("end");
  const mon=add("monitor",{trig:"满足条件",cond,from:start,to:finish});
  const handle=add("wait",{mode:"固定时间",sec:"1"}),done=add("monitor_end");
  const err=add("monitor",{mtype:"报错",trig:"流程触发"}),handled=add("monitor_end");
  ok(wire(start,main)&&wire(main,finish)&&wire(mon,handle)&&wire(handle,done)&&wire(err,handled),"error setup");
  function errors(id){showNodeProps(id);return document.querySelector('#propBody select[aria-label="出错处理"]')}
  ok([...errors(main).options].some(o=>o.value===err),"main can call error monitor");
  ok(errors(handle).options.length===1,"no nested error monitor option");
  editor.updateNodeDataFromId(handle,{...curNodes()[handle].data,errmon:err});
  ok(errmonProblems().some(x=>x.includes("不能调用出错监控器")),"invalid handler config");
  const sel=errors(handle);
  ok(sel.selectedOptions[0].disabled,"old handler reference stays invalid");
  sel.value="errorFlow";sel.onchange();
  ok(!errmonProblems().length,"can repair invalid handler");
  showNodeProps(mon);
  for(const value of ["-1","0","2.5","1e309","1.00000000000000001","1",""]){
    const field=document.querySelector('#propBody input[aria-label^="最大触发次数"]');
    field.value=value;field.oninput();
    const valid=value==="1"||value==="";
    ok(field.checkValidity()===valid,"limit validation "+value);
    field.onchange();
    ok(checkFlow().some(x=>x.includes("最大触发次数必须"))!==valid,"preflight "+value);
  }
  reset();
  const out=state.instruments[0].output[0];
  out.props["形式"]="输出框";out.props["数据类型"]="数字";out.props["采样方式"]="自动";
  const mixed={items:[{items:[{ref:"@1",cmp:"=",rhs:"输出参数",ref2:out.id}]}]};
  const src=add("read_output",{ref:out.id}),sum=add("calc",{b:"1"}),alt=add("const",{value:"2",valueType:"数值"});
  ok(wire(src,sum,2,2),"read via calc");
  for(const kind of ["branch","while","wait"]){
    const target=add(kind,{cond:mixed,nin:"1",mode:"满足条件",max:"5"});
    ok(wire(alt,target,1,2)&&wire(sum,target,2,2),"wire candidates "+kind);
    const warnings=checkFlow().filter(x=>x.startsWith("警告：")&&x.includes("#"+target+" "));
    ok(warnings.length===1&&warnings[0].includes(out.name),"one mixed warning "+kind);
    ok(document.querySelector("#flowOut .flow-warning"),"non-blocking warning");
    editor.removeSingleConnection(sum,target,"output_2","input_2");
    ok(!samplingWarnings(curNodes()[target],curNodes()).length,"warning disappears "+kind);
  }
  console.log("PASS monitor limits, error policy and mixed sampling warnings");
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
