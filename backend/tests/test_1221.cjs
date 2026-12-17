// 新增数据出口和旧工程迁移，在实际 Drawflow DOM 中验证。
const {JSDOM}=require("jsdom"),path=require("node:path");
async function run(){
  const ok=(v,m)=>{if(!v)throw Error(m)};
  const errors=[];
  window.alert=msg=>errors.push(msg);
  showView(document.querySelector('[data-view="flowView"]'));
  loadFlowData({drawflow:{F:{data:{}}}});
  const inst=state.instruments[0];
  const slide=obj("增益",{"数据类型":"滑块","回读校验":"否","允许读取当前值":"否"});
  const sliderField=(name,entry=slide)=>{
    const label=[...propsForm("input",entry,inst).querySelectorAll("label")].find(el=>el.textContent===name);
    return label?.nextElementSibling;
  };
  const method=sliderField("输入方式");
  ok(method.value==="点击"&&[...method.options].map(o=>o.value).join("|")==="点击|拖动","滑块默认点击");
  ok(!sliderField("滑块图"),"关闭回读的点击无需滑块图");
  method.value="拖动";method.onchange();
  const dragCopy=JSON.parse(JSON.stringify(slide));
  ok(sliderField("输入方式",dragCopy).value==="拖动"&&sliderField("滑块图",dragCopy),"保存并载入拖动设置");
  ok(objectStatus("input",slide,inst).title.includes("滑块图"),"拖动必须标定手柄");
  slide.props["滑块图_label"]="mock";
  ok(!objectStatus("input",slide,inst).title.includes("滑块图"),"手柄已标定");
  delete slide.props["滑块图_label"];
  slide.props["允许读取当前值"]="是";
  ok(!sliderField("识别方式")&&sliderField("滑块图"),"拖动回读复用手柄模板");
  slide.props["输入方式"]="点击";
  ok(sliderField("识别方式")&&!sliderField("滑块图"),"点击恢复填充颜色回读");
  slide.props["数据类型"]="数字";
  ok(!sliderField("输入方式"),"输入方式仅适用于滑块");
  const param=obj("积分时间",{"数据类型":"数字","所在页面":inst.page[0].id});
  const confirm=sliderField("确认方式",param);
  ok([...confirm.options].map(x=>x.value).join()==="回车,Tab,不确认,按钮命令","确认方式");
  confirm.value="按钮命令";confirm.onchange();
  ok(sliderField("确认按钮",param)&&objectStatus("input",param,inst).title.includes("确认按钮框选"),"必须单独标定");
  ok(cropSteps(param,"确认按钮")[0].kind==="按钮"&&cropSteps(param,"确认按钮")[0].id==="crop","确认按钮截图步骤");
  param.props["确认按钮_label"]="template";
  param.props["确认按钮_rects"]={crop:{x:2,y:2,w:24,h:16}};
  const copy=JSON.parse(JSON.stringify(param));
  ok(!objectStatus("input",copy,inst).title.includes("确认按钮框选")&&copy.props["确认按钮_rects"].crop.w===24,"确认按钮保存");
  for (const type of ["文本","滑块","表格"]){
    copy.props["数据类型"]=type;
    ok(sliderField("确认方式",copy).value==="按钮命令"&&sliderField("确认按钮",copy),"按钮命令 "+type);
  }
  setProp(inst,"input",param,"所在页面","anotherPage",{});
  ok(!param.props["确认按钮_label"]&&!param.props["确认按钮_rects"],"切换页面后丢弃旧确认按钮");
  slide.props["数据类型"]="滑块";
  delete slide.props["确认方式"];
  ok(sliderField("确认方式").value==="不确认","旧版滑块不增加点击");
  const log=obj("运行日志",{"形式":"输出框","数据类型":"文本","采样方式":"流程"});
  const prop=(name,entry=log)=>{
    const label=[...propsForm("output",entry,inst).querySelectorAll("label")].find(el=>el.textContent===name);
    return label?.nextElementSibling;
  };
  const select=prop("文本模式");
  ok([...select.options].map(o=>o.value).join("|")==="单行文本|多行文本|最后一行|最后 N 行","四个文本模式");
  ok(select.value==="单行文本"&&!prop("读取行数"),"兼容旧的文本框");
  select.value="最后 N 行";select.onchange();
  const count=prop("读取行数");
  ok(count.min==="1"&&count.max==="100000"&&count.step==="1"&&count.placeholder==="5","末尾行数");
  count.value="3";count.onchange();
  const savedText=JSON.parse(JSON.stringify(log));
  ok(prop("读取行数",savedText).value==="3"&&flowObjectType(savedText,"output")==="text","末尾行数保存与类型");
  for(const value of ["0","-1","3.5","100001","1e2"]){
    log.props["读取行数"]=value;
    ok(objectStatus("output",log,inst).title.includes("读取行数"),"拦截无效行数 "+value);
  }
  log.props["文本模式"]="多行文本";
  ok(!prop("读取行数")&&!objectStatus("output",log,inst).title.includes("读取行数"),"隐藏配置不参与检查");
  log.props["数据类型"]="数字";
  ok(!prop("文本模式"),"数字框隐藏文本模式");
  const o=obj("测试光谱",{"形式":"谱图","采样方式":"流程"});
  const m=obj("测量光斑",{"形式":"康托图","采样方式":"流程"});
  inst.output.push(o,m);
  const add=(name,data={})=>addFlowNode(name,100,100,data);
  const get=id=>curNodes()[id];
  const curve=add("read_output",{ref:o.id,qtys:["峰值","X值数组","Y值数组"]});
  const map=add("read_output",{ref:m.id,qtys:["X轴数组","强度值表格","Y轴数组","有效性表格"]});
  const types=(id,ks)=>ks.map(k=>portInfo(get(id),"output_"+k).type).join();
  ok(types(curve,[2,3,4])==="num,array,array","谱图类型");
  ok(types(map,[2,3,4,5])==="array,table,array,table","康托图类型");
  const arr=add("array_op",{op:"取元素"});
  const tab=add("table_op",{op:"取元素"});
  const row=add("table_op",{op:"提取行"});
  const col=add("table_op",{op:"提取列"});
  ok(dinOf(get(arr)).join()==="数组,索引","数组索引");
  ok(dinOf(get(tab)).join()==="表格,行号,列号","二维索引");
  ok(dinOf(get(row)).join()==="表格,行号"&&dinOf(get(col)).join()==="表格,列号","行列入口");
  const loop=add("loop",{mode:"固定次数",n:3}),wh=add("while",{cond:newGroup()});
  ok(portInfo(get(loop),"output_3").name==="循环序号","循环索引");
  ok(types(wh,[3])==="num"&&portInfo(get(wh),"output_4").error,"条件循环错误流程");
  const list=add("loop",{mode:"列表模式",refs:[inst.input[0].id]});
  ok(doutOf(get(list)).length===2&&doutOf(get(list))[1]===inst.input[0].name,"列表变量");
  for(const [a,b,k,j] of [[curve,arr,4,2],[loop,arr,3,3],[map,tab,3,2],[wh,tab,3,3],[loop,tab,3,4]]){
    editor.addConnection(a,b,"output_"+k,"input_"+j);
    ok(get(b).inputs["input_"+j].connections.length===1,"连接失败 "+[a,b,k,j]);
  }
  ok(wireError(get(curve),get(arr),"input_2","output_2"),"标量误接数组");
  ok(wireError(get(map),get(tab),"input_2","output_2"),"坐标数组不能作为表格");
  ok(!wireError(get(map),get(tab),"input_2","output_3"),"表格接线");
  const saved=editor.export();
  loadFlowData(JSON.parse(JSON.stringify(saved)));
  ok(get(tab).inputs.input_2.connections[0].input==="output_3"&&get(arr).inputs.input_2.connections[0].input==="output_4","重新载入");
  showNodeProps(arr);
  const source=document.querySelector('#propBody [aria-label="索引来源"]');
  source.value="固定值";source.onchange();
  ok(!get(arr).inputs.input_3&&get(arr).data.arg1==="1","切换固定值");
  const legacy={drawflow:{F:{data:{
    1:{id:1,name:"while",data:{cond:newGroup(),errmon:"errorFlow"},outputs:{output_3:{connections:[{node:"2",output:"input_1",points:[{pos_x:2,pos_y:6}]}]}}},
    2:{id:2,name:"end",data:{},inputs:{input_1:{connections:[{node:"1",input:"output_3"}]}}}
  }}}};
  loadFlowData(legacy);
  ok(get(1).outputs.output_4.connections[0].points[0].pos_x===2&&get(2).inputs.input_1.connections[0].input==="output_4"&&!get(1).outputs.output_3.connections.length,"旧版错误流程迁移");
  loadFlowData(editor.export());
  ok(get(2).inputs.input_1.connections[0].input==="output_4","旧版重载");
  const view=sampledGraphView({x:[1,2],y:[3,4],z:[[7,8],[9,10]],missing:0});
  view.open=true;view.ontoggle();
  ok(view.querySelector("textarea").value==="Y / X\t1\t2\n3\t7\t8\n4\t9\t10","可复制数据");
  ok(!errors.length,errors.join(";"));
  console.log("PASS 1.2.21 滑块点击与拖动、按钮确认、文本模式、图形出口、索引、循环变量、接线、导入和测试预览");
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
