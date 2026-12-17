const {JSDOM}=require("jsdom"),path=require("path");
(async()=>{
const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||"frontend/index.html"),{runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,beforeParse(w){w.showSaveFilePicker=async()=>{};w.alert=msg=>console.log("alert",msg);w.confirm=()=>true;w.prompt=()=>null}});
const w=dom.window;
try{if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
w.cfg=require("fs").readFileSync(path.join(__dirname,"monitor_config.json"),"utf-8");
async function run(){
showView(document.querySelector('[data-view="flowView"]'));
loadFlowData({drawflow:{F:{data:{}}}});workbench.reset();
const add=(t,d={})=>addFlowNode(t,80,80,d);

const check=(ok,msg)=>{if(!ok)throw new Error(msg)};
const toggle=id=>document.getElementById("node-"+id).dispatchEvent(
    new MouseEvent("contextmenu",{bubbles:true,cancelable:true,button:2}));
const expect=(...ids)=>{
  const graph=configData();
  workbench.start(graph,editor.module);
  check(graph._breakpoints.join()===ids.join(),"payload "+graph._breakpoints+" expected "+ids);
  const marked=Array.from(editor.precanvas.querySelectorAll(".has-break"),x=>x.id.slice(5));
  check(marked.join()===ids.join(),"bad marker "+marked);
  check(!configData()._breakpoints,"session flag persisted");
};
const old=add("const",{value:"3"});
toggle(old);expect(old);
workbench.history();expect();
workbench.history(true);expect(old);
workbench.history();const diff=add("reg_set");
check(diff===old,"expected ID reuse");
await Promise.resolve();expect();
toggle(diff);workbench.select([diff]);workbench.remove();expect();
workbench.history();expect(diff);
workbench.history(true);expect();
workbench.history();expect(diff);
add("end");await Promise.resolve();toggle(diff);workbench.history();expect();
workbench.history(true);expect();
toggle(diff);window.prompt=()=>"renamed";renameFlow("F");await Promise.resolve();expect(diff);
workbench.history();expect(diff);
workbench.history(true);expect(diff);
document.getElementById("wbClear").click();workbench.history();expect();
toggle(diff);workbench.select([diff]);workbench.copy();workbench.paste();expect(diff);
const reload=configData().flow;loadFlowData(reload);workbench.reset();expect();
console.log("PASS breakpoint identity, history, rename, copy and project reload");
window.showOpenFilePicker=async()=>[{name:"monitor.json",async getFile(){return {name:this.name, text:async()=>window.cfg}}}];
await openConfig();
check(!checkFlow().length,"popup monitor: "+checkFlow());
const inst=state.instruments.find(i=>i.page.some(p=>P(p,"类型")==="弹窗"));
const popup=inst.page.find(p=>P(p,"类型")==="弹窗");
const status=props=>objectStatus("page",{...popup,props:{...popup.props,...props}},inst);
check(status({}).code==="ready","recognition only");
const wait=add("wait",{mode:"页面出现",page:popup.id,max:"5"});
check(!nodeIssues(curNodes()[wait],curNodes()).length,"wait for popup");
const jump=add("goto_page",{ref:popup.id});
check(nodeIssues(curNodes()[jump],curNodes()).some(m=>m.includes("进入命令")),"navigation still checked");
for(const field of ["进入命令","退出命令"])
  check(status({[field]:"bad"}).code!=="ready","invalid "+field);
for(const props of [{"父页面":popup.id},{"父页面":"bad"},{"特征图":""},{"类型":"分页面"}])
  check(status(props).code!=="ready","invalid "+JSON.stringify(props));
console.log("PASS popup recognition, invalid navigation, missing feature and parent cycle");
}
await w.eval("("+run.toString()+")()");}finally{w.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
