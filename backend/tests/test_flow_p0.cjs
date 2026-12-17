// node backend/tests/test_flow_p0.cjs，直接调用网页里的迁移、导入和拖放规则。
const fs = require("node:fs"), assert = require("node:assert/strict"), path = require("node:path");
const src = fs.readFileSync(path.join(__dirname, "../../frontend/index.html"),"utf8").replaceAll("\r","");
new Function(src.match(/<script>([\s\S]*?)<\/script>/)[1]);
function part(a,b) {
  const i=src.indexOf(a), j=src.indexOf(b,i+1);
  assert(i>=0 && j>i, a);
  return src.slice(i,j);
}
const editor={import(d){this.graph=structuredClone(d)},changeModule(){}};
const noop=()=>{}, nodeHtml=()=>"", seedMailFlow=noop, refreshAll=noop, renderFlowTabs=noop,
      renderPalette=noop, showStepInterval=noop;
let forms = {};
const findObj=id=>id?{o:{name:id}}:null;
const formOf=id=>forms[id], isGraph=id=>["谱图","康托图"].includes(formOf(id));
const {loadFlowData,upgradeFlow,canDrop}=eval("(()=>{"+
  part("const NODE_TYPES","function portInfo")+part("const FAILABLE","const EXEC_HINT")+
  part("function migrateProcess","// ---------- 连线")+part("function canDrop","function initFlowEditor")+
  "return {loadFlowData,upgradeFlow,canDrop}})()");
for(const t of ["command","set_input","branch","wait","end","calc"]) assert(canDrop(t,"邮件命令"));
assert(!canDrop("start","邮件命令") && !canDrop("mail_recv","普通流程"));
assert(canDrop("mail_recv","邮件命令") && canDrop("start","普通流程"));
function load(data,version) {
  const graph={drawflow:{F:{data}}};
  upgradeFlow(graph,version);loadFlowData(graph);
  return editor.graph.drawflow.F.data;
}
const p=(...connections)=>({connections});
const out=(node,output="input_2")=>({node:String(node),output,points:[{pos_x:8,pos_y:13}]});
const input=(node,key)=>p({node:String(node),input:key});
forms.g="谱图";
let nodes={
  1:{name:"read_output",data:{ref:"g",qtys:["峰值","峰位"]},inputs:{input_1:p()},
     outputs:{output_1:p(),output_2:p(out(2),out(4)),output_3:p(out(2,"input_3"))}},
  2:{name:"calc",data:{op:"取余数 A÷B"},inputs:{input_1:p(),input_2:input(1,"output_2"),input_3:input(1,"output_3")},
     outputs:{output_1:p(),output_2:p(out(3)),output_3:p(out(5))}},
  3:{name:"reg_set",inputs:{input_2:input(2,"output_2")}},
  4:{name:"reg_set",inputs:{input_2:input(1,"output_2")}},
  5:{name:"reg_set",inputs:{input_2:input(2,"output_3")}}
};
const before=structuredClone(nodes);
nodes=load(nodes,1);
for (const id of [1,2]) {
  assert.deepEqual(nodes[id].outputs,{...before[id].outputs,output_4:p()});
  assert.equal(nodes[id].data.errmon,"errorFlow");
}
for (const id of [2,3,4,5]) assert.deepEqual(nodes[id].inputs.input_2,before[id].inputs.input_2);
assert.deepEqual(load(JSON.parse(JSON.stringify(nodes)),2),nodes);
assert.throws(()=>load({},99));
const legacy=load({1:{name:"read_output",data:{qtys:["峰值"]},outputs:{output_1:p(out(2))}},
  2:{name:"reg_set",inputs:{input_2:input(1,"output_1")}}},1);
assert.equal(legacy[2].inputs.input_2.connections[0].input,"output_2");
assert.equal(legacy[1].outputs.output_2.connections.length,1);
for(const name of ["curve","contour","demo","monitor"]){
  const cfg=JSON.parse(fs.readFileSync(path.join(__dirname,name+"_config.json"),"utf8"));
  forms=Object.fromEntries(cfg.instruments.flatMap(i=>i.output.map(o=>[o.id,o.props["形式"]])));
  upgradeFlow(cfg.flow,cfg.schema_version);loadFlowData(cfg.flow);
  const first=editor.graph;
  loadFlowData(structuredClone(first));assert.deepEqual(editor.graph,first);
  console.log(name,"round-trip OK");
}
console.log("PASS: data ports, fan-out, bend points, legacy imports, mail palette");
