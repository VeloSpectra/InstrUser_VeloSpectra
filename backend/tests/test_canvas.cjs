// 离线使用真实框图编辑器，给 jsdom 补充画布及节点的屏幕矩形。
const {JSDOM}=require("jsdom"),path=require("node:path");

async function run(){
  const ok=(value,msg)=>{if(!value)throw Error(msg)};
  const $=id=>document.getElementById(id);
  const fire=(target,type,x,y,button=0,extra={})=>target.dispatchEvent(new MouseEvent(type,{
    clientX:x,clientY:y,button,bubbles:true,cancelable:true,...extra
  }));
  showView(document.querySelector('[data-view="flowView"]'));
  loadFlowData({drawflow:{F:{data:{}}}});
  const a=addFlowNode("start",50,55),b=addFlowNode("end",250,55),c=addFlowNode("const",400,220,{value:"3"});
  editor.addConnection(a,b,"output_1","input_1");
  await Promise.resolve();
  workbench.reset();
  const df=editor.container,board=editor.precanvas,node=id=>$("node-"+id);
  const rect=(left,top,width,height)=>({x:left,y:top,left,top,right:left+width,bottom:top+height,width,height});
  df.getBoundingClientRect=()=>rect(100,80,800,550);
  board.getBoundingClientRect=()=>rect(100+editor.canvas_x,80+editor.canvas_y,800*editor.zoom,550*editor.zoom);
  for(const id of [a,b,c])node(id).getBoundingClientRect=()=>{
    const r=board.getBoundingClientRect(),n=curNodes()[id];
    return rect(r.left+n.pos_x*editor.zoom,r.top+n.pos_y*editor.zoom,120*editor.zoom,60*editor.zoom);
  };
  const count=()=>document.querySelectorAll(".multi").length;
  const gesture=(target,button,from,to,opts={})=>{
    fire(target,"mousedown",...from,button,opts);
    fire(document,"mousemove",...to,button);
    fire(document,"mouseup",...to,button);
  };
  const wheel=(deltaY,ctrlKey=false,target=board)=>{
    const event=new WheelEvent("wheel",{bubbles:true,cancelable:true,clientX:370,clientY:240,deltaY,ctrlKey});
    target.dispatchEvent(event);return event.defaultPrevented;
  };
  const before=JSON.stringify(curNodes());
  gesture(board,0,[495,202],[122,98]);
  ok(count()===2&&node(a).classList.contains("multi")&&node(b).classList.contains("multi"),"默认反向框选");
  ok(!editor.canvas_x&&!editor.canvas_y&&!editor.editor_selected,"左键不平移");
  gesture(board,0,[480,280],[650,400],{ctrlKey:true});
  ok(count()===3,"Ctrl 追加框选");
  gesture(board,0,[135,101],[135,101]);
  ok(!count()&&!RUN.sel,"空白单击取消选择");
  gesture(df,0,[120,105],[312,203]);
  ok(count()===1&&String(RUN.sel)===String(a),"单框选择联动属性");
  const head=node(a).querySelector(".nd-head"),pin=node(c).querySelector(".output_1");
  gesture(head,2,[175,147],[218,172]);
  fire(head,"contextmenu",218,172,2);
  ok(editor.canvas_x===43&&editor.canvas_y===25&&count()===1&&!node(a).classList.contains("has-break"),"右拖不产生断点");
  gesture(head,2,[218,172],[219,173]);
  fire(head,"contextmenu",219,173,2);
  ok(node(a).classList.contains("has-break")&&editor.canvas_x===43,"短按保留断点");
  fire(pin,"mousedown",610,350,2);
  fire(pin,"contextmenu",610,350,2);
  fire(document,"mouseup",635,385,2);
  ok(!pin.classList.contains("pinned")&&editor.canvas_x===68&&editor.canvas_y===60,"按下时的右键菜单不误设探针");
  fire(pin,"mousedown",635,385,2);
  fire(pin,"contextmenu",635,385,2);
  fire(document,"mouseup",635,385,2);
  ok(pin.classList.contains("pinned"),"短按保留探针");
  const world=()=>[(370-100-editor.canvas_x)/editor.zoom,(240-80-editor.canvas_y)/editor.zoom];
  const initial=world();
  ok(wheel(-100,false,head)&&editor.zoom===1.1&&$("flowZoom").textContent==="110%","普通滚轮缩放");
  ok(wheel(100,true)&&editor.zoom===1,"Ctrl 滚轮不重复缩放");
  for(let i=0;i<20;i++)wheel(-100);
  ok(editor.zoom===editor.zoom_max&&editor.zoom===editor.zoom_last_value,"放大上限");
  for(let i=0;i<30;i++)wheel(100);
  ok(editor.zoom===editor.zoom_min&&world().every((v,i)=>Math.abs(v-initial[i])<1e-6),"缩放下限和鼠标锚点");
  const bb=node(b).getBoundingClientRect();
  gesture(board,0,[bb.left-3,bb.top-3],[bb.right+3,bb.bottom+3]);
  ok(count()===1&&String(RUN.sel)===String(b),"平移缩放后选中目标框");
  ok(!wheel(-100,false,$("propBody"))&&editor.zoom===editor.zoom_min,"画布外不拦截滚轮");
  fire(board,"mousedown",190,100);
  fire(document,"mousemove",330,210);
  ok(df.querySelector(".wb-rect"),"框选矩形");
  document.body.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true}));
  ok(!df.querySelector(".wb-rect")&&!df.classList.contains("box-selecting"),"Esc 取消框选");
  fire(board,"mousedown",160,125,2);fire(document,"mousemove",215,165,2);
  window.dispatchEvent(new Event("blur"));
  ok(!df.classList.contains("panning"),"失焦时结束拖动");
  $("flowZoom").click();
  ok(editor.zoom===1&&$("flowZoom").textContent==="100%","工具栏重置");
  fire(pin,"mousedown",570,330);fire(board,"mousedown",640,300);
  ok(board.querySelector("polyline")&&!df.querySelector(".wb-rect"),"布线时左键添加拐点");
  gesture(board,2,[640,300],[640,300]);fire(board,"contextmenu",640,300,2);
  ok(!board.querySelector("polyline")&&!df.style.cursor,"右键取消布线");
  workbench.checkDirty();
  ok(before===JSON.stringify(curNodes())&&!$("fileName").classList.contains("dirty")&&$("wbUndo").disabled,"视口操作不修改工程和历史");
  wheel(100);
  const nodeHead=node(c).querySelector(".nd-head");
  fire(nodeHead,"mousedown",450,250);
  for(let i=1;i<=45;i++)fire(document,"mousemove",450+i,250+i);
  fire(document,"mouseup",495,295);
  ok(curNodes()[c].pos_x===450&&curNodes()[c].pos_y===270&&!editor.drag,"缩放后慢速拖动仅按总位移换算");
  workbench.history();
  ok(JSON.stringify(curNodes())===before,"单框拖动一次撤销");
  switchFlow(MAIL_FLOW);
  ok(editor.zoom===1&&$("flowZoom").textContent==="100%","切换流程时同步缩放值");
  console.log("PASS 画布左键框选、右键平移、滚轮锚点、探针和断点、连线、取消、工程状态");
}

(async()=>{
  const errors=[];
  const dom=await JSDOM.fromFile(path.resolve(process.argv[2]||path.join(__dirname,"../../frontend/index.html")),{
    runScripts:"dangerously",resources:"usable",pretendToBeVisual:true,beforeParse(w){
      w.alert=msg=>{throw Error(msg)};w.confirm=()=>true;
      w.addEventListener("error",e=>errors.push(e.message));
    }});
  const w=dom.window;
  try{
    if(w.document.readyState!=="complete")await new Promise(r=>w.addEventListener("load",r));
    await w.eval("("+run.toString()+")()");
    if(errors.length)throw Error(errors.join("\n"));
  }finally{w.close();}
})().catch(e=>{console.error(e);process.exitCode=1});

