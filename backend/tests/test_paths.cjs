// Verify the actual property selectors, wiring edits and validation messages.
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(v,message)=>{if(!v)throw Error(message)};
  showView(document.querySelector('[data-view="flowView"]'));
  const reset=()=>{loadFlowData({drawflow:{F:{data:{}}}});workbench.reset()};
  const add=(name,d={})=>String(addFlowNode(name,60,60,d));
  const link=(a,b,j=1)=>editor.addConnection(a,b,"output_"+j,"input_1");
  const select=()=>[...document.querySelectorAll('#propBody select[aria-label*="监控框"]')];
  const choices=el=>Array.from(el.options).filter(o=>o.value&&!o.disabled).map(o=>o.value);
  const choose=(el,value)=>{el.value=value;el.dispatchEvent(new Event("change"))};
  reset();
  state.registers=[{id:"r",name:"r",props:{"数据类型":"数值","初始值":0}}];
  const cond={items:[{ref:"r",cmp:"=",value:"0"}]};
  const start=add("start"),branch=add("branch",{cond,errmon:"errorFlow"});
  const a=add("wait",{sec:0}),b=add("wait",{sec:0}),merge=add("wait",{sec:0}),end=add("end");
  const mon=add("monitor",{mtype:"普通监控",trig:"满足条件",cond,from:branch,to:merge});
  const handler=add("time_op",{op:"启动计时器",timer:"A"}),exit=add("monitor_end");
  link(start,branch);link(branch,a);link(branch,b,2);link(a,merge);link(b,merge);link(merge,end);
  link(mon,handler);link(handler,exit);link(mon,exit,2);
  showNodeProps(mon);
  let [from,to]=select();
  ok(!choices(from).includes(handler)&&!choices(to).includes(handler),"handler-only boundary");
  ok(choices(to).join()===[branch,merge,end].join(),"branch postdominators "+choices(to));
  ok(!checkFlow().length,"valid selection "+checkFlow());
  choose(from,a);
  ok(choices(select()[1]).join()===[a,merge,end].join(),"change first boundary");
  choose(select()[1],a);
  choose(select()[0],merge);
  ok(select()[1].selectedOptions[0]?.disabled&&checkFlow().some(m=>m.includes("绕过")),"inverted range");
  choose(select()[0],branch);
  choose(select()[1],merge);
  link(branch,end,3);
  showNodeProps(mon);
  ok(!choices(select()[1]).includes(merge)&&checkFlow().some(m=>m.includes("绕过")),"error bypass");
  editor.removeSingleConnection(branch,end,"output_3","input_1");
  showNodeProps(mon);
  ok(select()[1].value===merge&&!select()[1].selectedOptions[0]?.disabled,"restore original selection");
  editor.updateNodeDataFromId(mon,{...curNodes()[mon].data,from:handler,to:handler});
  showNodeProps(mon);
  ok(select()[0].selectedOptions[0].disabled&&select()[1].disabled,"stale handler selection");
  ok(checkFlow().some(m=>m.includes("主流程可达")),"handler-only saved boundary");
  for(const name of ["while","loop"]){
    reset();
    const s=add("start"),head=add(name,{cond,mode:"固定次数",n:"2"}),body=add("wait",{sec:0}),
          last=add("wait",{sec:0}),finish=add("end");
    link(s,head);link(head,body);link(body,last);link(last,head);link(head,finish,2);
    const paths=flowPaths(curNodes());
    ok(paths.valid(s,body)===(name==="loop"),"zero iterations "+name);
    ok(paths.valid(body,body)&&paths.valid(body,last)&&paths.valid(body,finish),"loop ranges");
    ok(!paths.valid(last,body),"cannot depend on next round");
    editor.removeSingleConnection(body,last,"output_1","input_1");
    const test=add("branch",{cond}),brk=add("break");
    link(body,test);link(test,last);link(test,brk,2);
    const after=flowPaths(curNodes());
    ok(!after.valid(body,last)&&after.valid(body,finish),"break path");
  }
  console.log("PASS monitor boundaries, editing, inverted range, branch, error, loop and break");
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
