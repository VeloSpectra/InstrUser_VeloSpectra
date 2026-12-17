// Run against source or a packaged index.html. All checks are local.
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  function ok(test,msg){if(!test)throw Error(msg)}
  showView(document.querySelector('[data-view="flowView"]'));
  const reset=()=>{loadFlowData({drawflow:{F:{data:{}}}});workbench.reset()};
  const add=(t,d={})=>addFlowNode(t,80,80,d);
  const wire=(a,b,o=1,i=1)=>editor.addConnection(a,b,"output_"+o,"input_"+i);
  const issue=(id,graph=curNodes())=>nodeIssues(graph[id],graph).join("\n");
  const inst=state.instruments[0],inp=inst.input[0],out=inst.output[0];
  inp.props["数据类型"]="数字";
  state.registers=[{name:"目标",id:"bool",props:{"数据类型":"布尔","初始值":false}}];
  state.registers.forEach(normalizeRegister);
  reset();
  const data=add("const",{valueType:"文本",value:""}),target=add("set_input",{ref:inp.id,src:"数据输入"});
  wire(data,target,1,2);
  ok(!dinConnected(curNodes()[target],0),"reject empty text");
  const val=add("const",{valueType:"文本",value:"2.75"});
  wire(val,target,1,2);
  ok(dinConnected(curNodes()[target],0),"valid numeric text");
  const dst=add("reg_set",{ref:"bool"});
  for(const [type,value,allowed] of [["数值","2",false],["文本","12",false],["数值","1",true],
                                      ["数值","0",true],["文本","关闭",true],["布尔","1",true]]){
    const id=add("const",{valueType:type,value});
    wire(id,dst,1,2);
    ok((curNodes()[dst].inputs.input_2.connections.some(c=>String(c.node)===String(id)))===allowed,"bool "+value);
  }
  const calc=add("calc",{op:"加 A+B",a:"1",b:"1"}),conv=add("convert",{op:"数值转布尔"});
  wire(calc,dst,2,2);
  ok(!curNodes()[dst].inputs.input_2.connections.some(c=>String(c.node)===String(calc)),"reject dynamic");
  wire(calc,conv,2,2);wire(conv,dst,2,2);
  ok(curNodes()[dst].inputs.input_2.connections.some(c=>String(c.node)===String(conv)),"accept converter");
  Object.assign(inp.props,{"数据类型":"表格","允许读取当前值":"是","行数":2,"列数":2});
  Object.assign(out.props,{"回读来源":inp.id,"采样方式":"流程"});
  const rd=add("read_output",{ref:out.id}),tab=add("table_op",{op:"提取行"});
  wire(rd,tab,2,2);
  ok(flowPortType(curNodes()[rd],false)==="table"&&dinConnected(curNodes()[tab],0),"table link");
  delete out.props["回读来源"];Object.assign(out.props,{"形式":"输出框","数据类型":"数字"});
  for(const t of ["wait","monitor","while","branch"]){
    const id=add(t,{mode:"满足条件",trig:"满足条件",max:"1",cond:{items:[{ref:out.id,cmp:"=",value:"0"}]}});
    out.props["采样方式"]="流程";
    ok(issue(id).includes("自动采样")===(t!=="branch"),t+" sampling");
    out.props["采样方式"]="自动";
    ok(!issue(id).includes("自动采样"),t+" automatic");
  }
  reset();
  let prev=add("start");const linked=[],lazy=[];
  for(const t of EXEC_OPT){
    const id=add(t);wire(prev,id);prev=id;linked.push(String(id));lazy.push(String(add(t)));
  }
  const monitor=add("monitor",{mtype:"普通监控",trig:"满足条件",from:linked[0],to:linked.at(-1),cond:{items:[]}});
  showNodeProps(monitor);
  const bounds=[...document.querySelectorAll('#propBody select[aria-label*="监控框"]')];
  ok(bounds.length===2,"both boundary selectors");
  for(const sel of bounds){
    const choices=Array.from(sel.options).filter(o=>!o.disabled).map(o=>o.value);
    ok(linked.every(id=>choices.includes(id))&&!lazy.some(id=>choices.includes(id)),"linked only");
  }
  ok(bounds[0].value===linked[0]&&bounds[1].value===linked.at(-1),"selected boundaries");
  reset();
  const start=add("start"),timer=add("time_op",{op:"启动计时器"}),end=add("end");
  wire(start,timer);wire(timer,end);
  ok(checkFlow().length===0,"standalone timer: "+checkFlow());
  const read=add("time_op",{op:"读取计时器"}),unused=add("time_op",{op:"启动计时器"});
  const manual=checkFlow(true);
  ok(!manual.some(x=>x.includes("数据出口")),"unused data outputs are allowed");
  for(const id of [read,unused])ok(manual.some(x=>x.includes("#"+id+"「")&&x.includes("执行入口没有连线")),"missing input "+id);
  reset();
  const src=add("start"),last=add("time_op",{op:"启动计时器"});
  wire(src,last);
  ok(checkFlow(true).length===0,"unused execution and data outputs: "+checkFlow(true));
  ok(checkFlow().some(x=>x.includes("结束")),"startup must still check the execution path");
  const fixedCalc=add("calc",{a:"0",b:"2"}),manualCalc=add("calc",{a:"",b:""});
  wire(last,fixedCalc);wire(fixedCalc,manualCalc);
  ok(!checkFlow(true).some(x=>x.includes("#"+fixedCalc+"「")&&x.includes("输入连线")),"hidden constants");
  for(const pin of ["A","B"])ok(checkFlow(true).some(x=>x.includes("缺少"+pin+"输入连线")),"calc "+pin);
  const oldApi=window.fetch,on=BACKEND.on;
  try {
    let req;
    BACKEND.on=true;
    window.fetch=async (url,opts)=>{
      req={url,...JSON.parse(opts.body)};
      return {ok:true,json:async()=>({ok:true,warnings:["警告：后台测试提示"]})};
    };
    await checkWithBackend();
    ok(req?.manual===true&&req.url==="/api/run/check"&&req.flow==="F","manual API request");
    const result=document.getElementById("flowOut").textContent;
    ok(result.includes("后台测试提示")&&!result.includes("缺少A"),"one source of results");
  } finally {
    window.fetch=oldApi;
    BACKEND.on=on;
  }
  console.log("PASS 1.2.16 wire types, conditions, "+linked.length+" linked monitor boundaries, timer diagnostics");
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
