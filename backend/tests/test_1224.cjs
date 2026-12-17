// 1.2.24 通过真实表单检查旧工程迁移、单选行列、刻度标定和框图固定值。
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(v,m)=>{if(!v)throw Error(m)};
  showView(document.querySelector('[data-view="flowView"]'));
  loadFlowData({drawflow:{F:{data:{}}}});
  const i=state.instruments[0], names="Halogen\nDeuterium\nHg-Ar\nOff";
  i.page[0].props["特征图"]="mock";
  const prop=(o,key,type="input")=>[...propsForm(type,o,i).querySelectorAll("label")].find(e=>e.textContent===key)?.nextElementSibling;
  const change=(o,key,value,type)=>{const f=prop(o,key,type);ok(f,"缺少 "+key);f.value=value;f.onchange()};
  for(const [old,r,c] of [["横向",1,4],["纵向",4,1]]){
    const legacy=obj("旧工程",{"数据类型":"单选","选项":names,"排列":old});
    migrateInputType(legacy);
    ok(!("排列" in legacy.props)&&radioShape(legacy).join()===[r,c].join(),"迁移 "+old);
  }
  const radio=obj("Light Source",{"数据类型":"数字","所在页面":i.page[0].id});
  i.input.push(radio);
  change(radio,"数据类型","单选");
  ok(prop(radio,"行数").value==="2"&&prop(radio,"列数").value==="2"&&!prop(radio,"排列"),"默认 2×2");
  Object.assign(radio.props,{"标签图":"mock","输入框位置_offset":{dx:0,dy:20,w:160,h:56},"选中标记图":"mock","选项":names});
  ok(objectStatus("input",radio,i).code==="ready",objectStatus("input",radio,i).title);
  change(radio,"行数","3");
  ok(objectStatus("input",radio,i).title.includes("6 个选项"),"检查选项数");
  change(radio,"行数","2");
  const fixed=(o,value)=>{
    const data={ref:o.id,value,mode:"fixed"};
    const id=addFlowNode("set_input",250,50,data);
    return flowValueControl(editor.getNodeFromId(id),data,()=>{});
  };
  const choices=fixed(radio,"Hg-Ar");
  ok(choices.value==="Hg-Ar"&&[...choices.options].slice(1).map(x=>x.value).join("\n")===names,"逐行选项顺序");
  const field=prop(radio,"选项");
  ok(field.value==="Halogen; Deuterium\nHg-Ar; Off","旧工程按两行展示");
  ok(field.placeholder.includes(";"),"单选输入提示");
  field.value="Halogen Light ; Deuterium Lamp\nHg  Ar； All Off ";
  field.dispatchEvent(new Event("input"));
  const expected=["Halogen Light","Deuterium Lamp","Hg  Ar","All Off"];
  ok(objectStatus("input",radio,i).code==="ready","分号分列");
  const savedRadio=JSON.parse(JSON.stringify(radio));
  ok(optionLines(savedRadio).join("|")===expected.join("|"),"重载保留名称内部空格");
  savedRadio.values=["Hg  Ar"];
  const select=valueTable(savedRadio).querySelector("select");
  ok(select.value==="Hg  Ar"&&[...select.options].map(x=>x.value).join("|")===expected.join("|"),"值列表按行显示");
  const picked=fixed(radio,"Deuterium Lamp");
  ok(picked.value==="Deuterium Lamp"&&picked.options.length===5,"固定值保留空格");
  for(const [raw,why] of [["A;B;C\nD","第 1 行"],["A;B\nC;","第 2 行第 2 列"],["A;B\n\nC;D","第 2 行"]]){
    field.value=raw;field.oninput();
    ok(objectStatus("input",radio,i).title.includes(why)&&valueTable(radio).querySelector("button").disabled,"无效分格 "+why);
  }
  field.value="Halogen; Deuterium\nHg-Ar; Off";field.oninput();
  ok(optionLines(radio).join("\n")===names,"修复选项");
  const dropdown=obj("下拉",{"数据类型":"下拉","选项":"A; B\nC； D"});
  ok(optionLines(dropdown).join("|")==="A; B|C； D","下拉保持每行一项");
  for(const type of ["input","output"]){
    const input=type==="input",key=input?"输入框位置":"框位置";
    const o=obj(type,{"所在页面":i.page[0].id,...(input?{"数据类型":"滑块"}:{"形式":"进度条"})});
    i[type].push(o);
    ok(prop(o,"数值模式",type).value==="比例"&&posModes(o).length===2,"旧版比例模式");
    change(o,"数值模式","自动读取刻度",type);
    ok(cropSteps(o,key).map(s=>s.id).join()==="label,box,scale"&&posModes(o).includes("scale"),"刻度标定 "+type);
    ok(objectStatus(type,o,i).title.includes("刻度数字"),"刻度必填");
    const p=o.props;
    p["标签图"]="mock";p["标签参考尺寸"]={W:400,H:300};
    p[key+"_rects"]={label:{x:30,y:10,w:50,h:12},box:{x:30,y:60,w:180,h:18},scale:{x:25,y:30,w:190,h:16}};
    positionOffsets(o,key);
    ok(p[key+"_ticks"].scale.dy===20&&p[key+"_ticks"].scale.dx===-5,"相对标定");
    ok(objectStatus(type,o,i).code==="ready",objectStatus(type,o,i).title);
    p[key+"_ticks"].scale.dy=58;
    ok(objectStatus(type,o,i).title.includes("上方或下方"),"刻度不可与行程交叠");
    if(input)ok(fixed(o,"-500").value==="-500","自动刻度值不截断");
    change(o,"数值模式","手动填写范围",type);
    ok(cropSteps(o,key).length===2&&posModes(o).length===2,"手动模式不读取旧刻度");
    change(o,"左端值","100",type);change(o,"右端值","100",type);
    ok(objectStatus(type,o,i).title.includes("不能相同"),"禁止零量程");
    change(o,"右端值","-100",type);
    ok(objectStatus(type,o,i).code==="ready","反向量程");
    if(input){
      const slider=fixed(o,"-75").querySelector("input[type=range]");
      ok(slider.min==="-100"&&slider.max==="100"&&slider.dir==="rtl"&&slider.value==="-75","反向刻度固定值");
    }
    const saved=JSON.parse(JSON.stringify(o));
    ok(P(saved,"右端值")==="-100"&&P(saved,"数值模式")==="手动填写范围","保存");
  }
  console.log("PASS 单选行列、旧工程迁移、框图选项、输入输出刻度与固定值");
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
