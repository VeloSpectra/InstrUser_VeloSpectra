const {JSDOM}=require("jsdom"),path=require("path");
(async()=>{
const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||"frontend/index.html"),{runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,beforeParse(w){w.showSaveFilePicker=async()=>{};w.alert=msg=>console.log("alert",msg);w.confirm=()=>true;w.prompt=()=>null}});
const w=dom.window;
try{if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));

async function run(){
showView(document.querySelector('[data-view="flowView"]'));
loadFlowData({drawflow:{F:{data:{}}}});workbench.reset();
const add=(t,d={})=>addFlowNode(t,80,80,d);

const check=(ok,msg)=>{if(!ok)throw new Error(msg)};
const data=id=>curNodes()[id].data;
const copy=(...ids)=>{workbench.select(ids);workbench.copy()};
const remove=(...ids)=>{workbench.select(ids);workbench.remove()};
const paste=()=>{
  const existing=curNodes();workbench.paste();
  return Object.keys(curNodes()).filter(id=>!existing[id]);
};
const r=obj("测试",{"数据类型":"数值","初始值":"0"});state.registers.push(r);
const finish=add("monitor_end");
const a=add("start"),b=add("monitor",{trig:"页面出现"}),c=add("wait",{mode:"固定时间",sec:"5"}),d=add("end"),e=add("wait",{mode:"固定时间",sec:"1"});
const link=(from,to)=>editor.addConnection(from,to,"output_1","input_1");
editor.updateNodeDataFromId(b,{trig:"满足条件",cond:{items:[{ref:r.id,cmp:"=",value:"0"}]},from:String(e),to:String(d)});
link(b,finish);link(a,c);link(c,e);link(e,d);
await Promise.resolve();

check(!checkFlow().length,"initial graph");
copy(c);remove(e);
check(!data(b).from&&data(b).to==d,"clear only deleted boundary");
workbench.history();
check(data(b).from==e&&!checkFlow().length,"undo deletion restores reference");
workbench.history(true);
const [fresh]=paste();
check(fresh==e,"force numeric id reuse");
link(c,fresh);link(fresh,d);await Promise.resolve();
check(!data(b).from&&checkFlow().some(s=>s.includes("开始监控框")),"no automatic rebinding");
loadFlowData(configData().flow);workbench.reset();
check(!data(b).from,"reload");
workbench.select([b]);
const sel=document.querySelector('#propBody select[aria-label^="开始监控框"]');
sel.value=fresh;sel.dispatchEvent(new Event("change",{bubbles:true}));
check(data(b).from==fresh&&!checkFlow().length,"manual repair");
copy(b);const [other]=paste();
check(data(other).from==fresh&&data(other).to==d,"preserve same-flow live targets");
copy(b,fresh,d);
const group=paste(),byType=t=>group.find(x=>curNodes()[x].name===t);
check(data(byType("monitor")).from==byType("wait")&&data(byType("monitor")).to==byType("end"),"remap group");
copy(b);remove(fresh,d);
const [lost]=paste();
check(!data(lost).from&&!data(lost).to,"stale clipboard references");
console.log("PASS monitor deletion, undo, redo, reuse, reload, reselect and group copy");
loadFlowData({drawflow:{F:{data:{}},G:{data:{}}}});workbench.reset();
const err=add("monitor",{trig:"流程触发"}),caller=add("wait",{errmon:String(err),sec:"1"});
copy(caller);switchFlow("G");
const [cross]=paste();
check(data(cross).errmon==="missing","cross-flow error reference");
switchFlow("F");copy(err,caller);
const [newErr,newCaller]=paste();
check(data(newCaller).errmon===newErr,"error group copy");
copy(caller);editor.removeNodeId("node-"+err);await Promise.resolve();
check(data(caller).errmon==="missing","native deletion");
loadFlowData(configData().flow);workbench.reset();
check(data(caller).errmon==="missing"&&errmonProblems().some(s=>s.includes("失效")),"reload missing handler");
const invalid=add("monitor",{trig:"满足条件",from:"99999",to:"99999"});
loadFlowData(configData().flow);workbench.reset();
check(!data(invalid).from&&!data(invalid).to,"discard dangling imported references");
console.log("PASS error handler deletion, import and cross-flow references");
for(const x of ["1e-400","-1e-400","2,47E-324","."+"0".repeat(350)+"1"])check(!validCell(x),x);
for(const x of ["5e-324","-5E-324","0","-0.0e-400","0,0e+400"])check(validCell(x),x);
for(const valueType of ["数值","自动","文本"]){
  const id=add("const",{valueType,value:"1e-400"});
  check(!!nodeIssues(curNodes()[id],curNodes()).length===(valueType!=="文本"),"literal "+valueType);
}
const branch=add("branch",{cond:{items:[{ref:r.id,cmp:"=",value:"0",tolerance:"-1e-400"}]}});
check(nodeIssues(curNodes()[branch],curNodes()).some(s=>s.includes("容差")),"tolerance underflow");
let rejected=false;
try{JSON.parse("[1e-400]",checkJsonNumber)}catch{rejected=true}
check(rejected,"raw JSON number");
console.log("PASS signed underflow, zero, subnormals, constants, numeric JSON and tolerance");
}
await w.eval("("+run.toString()+")()");}finally{w.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
