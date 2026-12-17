// 1.2.23 报错确认。通过真实编辑器表单和 Drawflow 检查配置与持久化。
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(v,m)=>{if(!v)throw Error(m)};
  showView(document.querySelector('[data-view="flowView"]'));
  loadFlowData({drawflow:{F:{data:{}}}});
  const i=state.instruments[0],e=obj("测试弹窗",{"触发类型":"弹窗关键字","关键字":"故障"});
  i.error.push(e);
  const prop=name=>[...propsForm("error",e,i).querySelectorAll("label")].find(el=>el.textContent===name)?.nextElementSibling;
  const change=(name,v)=>{const field=prop(name);field.value=v;field.onchange()};
  ok(prop("自动点击").value==="否"&&!prop("错误确认关键字"),"旧工程默认不点击");
  ok(!allObjects("error_ack").some(([id])=>id===e.id),"禁用时不可选");
  change("自动点击","是");
  ok(objectStatus("error",e,i).title.includes("错误确认关键字"),"按钮文字为必填");
  change("错误确认关键字","确定，OK");
  ok(P(e,"关键字")==="故障"&&objectStatus("error",e,i).code==="ready","触发词与按钮词独立");
  for(const t of ["无响应","崩溃"]){
    change("触发类型",t);
    ok(!prop("自动点击")&&!prop("错误确认关键字")&&!canAckError(e),"非弹窗不显示点击");
  }
  for(const t of ["❌图标","报错图形","弹窗关键字"]){
    change("触发类型",t);
    ok(prop("错误确认关键字").value==="确定，OK"&&canAckError(e),"切换后保留按钮文字");
  }
  ok(allObjects("error_ack").some(([id])=>id===e.id),"可选报错对象");
  ok(objectBlocks().some(b=>b.node==="error_ack"&&b.data.ref===e.id),"由对象创建确认框");
  ok(PALETTE.some(([,types])=>types.includes("error_ack")),"框图库可选");
  const id=addFlowNode("error_ack",250,50,{ref:e.id}), n=editor.getNodeFromId(id);
  ok(NODE_TYPES[n.name].t==="报错确认"&&flowBinding(n).o===e&&flowRefs(n).includes(e.id),"双向引用");
  ok(summary(n.name,n.data).includes("确定 / OK"),"显示按钮文字");
  ok(hasErrorFlow(n)&&outputCount(n)===2&&n.outputs.output_2,"下一步及错误出口");
  const data=JSON.parse(JSON.stringify(editor.export()));
  loadFlowData(data);
  const saved=editor.getNodeFromId(id);
  ok(saved.name==="error_ack"&&saved.data.ref===e.id&&saved.outputs.output_2,"重载后绑定及端口保留");
  console.log("PASS 报错确认对象、分类型表单、关键字、框图、引用、错误出口和重载");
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
