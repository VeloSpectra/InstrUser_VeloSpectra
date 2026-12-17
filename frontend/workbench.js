/* SPDX-License-Identifier: GPL-3.0-only */
// Transient editor state. No history, debug settings or reminder data is written to disk.
const workbench=(()=>{
  const $=id=>document.getElementById(id);
  const graph=()=>editor.drawflow.drawflow[editor.module].data;
  const box=id=>$("node-"+id);
  const serialize=()=>JSON.stringify(editor.drawflow);
  const objects=()=>JSON.stringify([state.instruments,state.registers,state.notifies,state.settings]);
  const flow=()=>editor?serialize():JSON.stringify(pendingFlow);
  const period=20*60*1000;
  let cleanObjects,cleanGraph,dirtySince=null,remindAt=0,dirtyTimer;
  let current=null,past=[],future=[],restoring=false,queued=false,group=null,groupAt=0;
  let selected=new Set(),clip=null,pasteCount=0,drag=null,multiMode=false,suppressMenu=false;
  let breaks=new Map(),session=null,send=Promise.resolve(),lastTrace=0,traceSession,play=[],animation;
  // History shares a transient flag only across snapshots of the same node.
  // Drawflow can recycle numeric IDs after import, undo, or paste.
  function snapshot(text,name){
    const next=new Map();
    for(const [flowName,module] of Object.entries(editor.drawflow.drawflow)){
      const previous=breaks.get(flowName),ids=Object.keys(module.data);
      if(previous?.size===ids.length&&ids.every(id=>previous.has(id))){
        next.set(flowName,previous);
      }else{
        const flags=new Map();
        for(const id of ids)flags.set(id,previous?.get(id)||{on:false});
        next.set(flowName,flags);
      }
    }
    breaks=next;
    return {text,name,breaks};
  }
  const pinned=id=>!!breaks.get(editor.module)?.get(String(id))?.on;
  function pins(name=editor.module){
    const ids=[];
    for(const [id,flag] of breaks.get(name)||[])if(flag.on)ids.push(id);
    return ids;
  }
  const live=()=>constantsLocked()||RUN.remote;
  const editing=e=>e?.closest?.("input,textarea,select,[contenteditable=true]");
  function tick(now=Date.now()){
    if(dirtySince!==null&&now>=remindAt){
      $("saveReminder").hidden=false;
      $("remindText").textContent="工程已有 "+Math.floor((now-dirtySince)/60000)+" 分钟未保存";
      remindAt=now+period;
    }
  }
  function checkDirty(){
    clearTimeout(dirtyTimer);
    const dirty=cleanGraph!==flow()||cleanObjects!==objects();
    if(dirty&&dirtySince===null){dirtySince=Date.now();remindAt=dirtySince+period;}
    if(!dirty){dirtySince=null;$("saveReminder").hidden=true;}
    $("fileName").classList.toggle("dirty",dirty);
    tick();
  }
  function later(){clearTimeout(dirtyTimer);dirtyTimer=setTimeout(checkDirty,350);}
  function saved(stamp){
    [cleanGraph,cleanObjects]=stamp||[flow(),objects()];
    dirtySince=null;$("saveReminder").hidden=true;checkDirty();
  }
  function reset(){
    breaks=new Map();clip=null;session=null;clearTrace();resetHistory();if(editor)paintBreaks();saved();
  }
  function resetHistory(){
    past=[];future=[];group=null;selected.clear();
    current=editor?snapshot(serialize(),editor.module):null;
    buttons();
  }
  function buttons(){
    $("wbUndo").disabled=!past.length||live();
    $("wbRedo").disabled=!future.length||live();
    $("wbCount").textContent=selected.size?"已选 "+selected.size+" 个":"";
    $("wbClear").disabled=!editor||!pins().length;
    $("wbPaste").disabled=!clip||live();
  }
  function capture(target=null){
    if(restoring||!editor||!current)return;
    const text=serialize(),name=editor.module;
    if(current.text===text){current.name=name;return;}
    const now=Date.now();
    if(!target||group!==target||now-groupAt>900){
      // Remember both ends of the operation. Switching tabs alone must not redirect redo.
      past.push({...current,returnName:name});
      let size=0;
      for(let i=past.length-1;i>=0;i--){
        size+=past[i].text.length;
        if(i<past.length-1&&(size>16000000||past.length-i>60)){past.splice(0,i+1);break;}
      }
    }
    group=target;groupAt=now;future=[];current=snapshot(text,name);
    buttons();later();
  }
  function queue(){
    if(queued||restoring)return;
    queued=true;
    queueMicrotask(()=>{queued=false;if(typeof document!=="undefined"&&editor?.container?.isConnected&&!drag)capture();});
  }
  function clearSelection(){
    for(const id of selected)box(id)?.classList.remove("multi");
    selected.clear();
    editor.node_selected?.classList.remove("selected");
    editor.connection_selected?.classList.remove("selected");
    editor.node_selected=editor.connection_selected=null;
    RUN.sel=null;propsIdle();buttons();
  }
  function select(ids){
    clearSelection();
    selected=new Set([...ids].filter(id=>graph()[id]).map(String));
    for(const id of selected)box(id)?.classList.add("multi");
    if(selected.size===1)focusFlowNode([...selected][0],false);
    else if(selected.size)$("propBody").textContent="已选 "+selected.size+" 个框，可拖动、复制或删除。";
    buttons();
  }
  function display(data,name,ids=[]){
    clearSelection();clearFlowCheck();endpointProbes.leave();
    editor.module=name;editor.import(data);
    refreshAll();renderFlowTabs();renderPalette();showStepInterval();select(ids);
  }
  function history(redo=false){
    if(live()||drag||editor.container.style.cursor==="crosshair")return;
    capture();const src=redo?future:past,dst=redo?past:future;
    if(!src.length)return;
    const entry=src.pop(),data=JSON.parse(entry.text);
    restoring=true;
    try{
      dst.push({...current,name:entry.returnName,returnName:entry.name});group=null;
      breaks=entry.breaks;
      syncBoundOutputs(data);
      display(data,Object.hasOwn(data.drawflow,entry.name)?entry.name:Object.keys(data.drawflow)[0]);
      current={text:serialize(),name:editor.module,breaks};checkDirty();
    }finally{restoring=false;buttons();}
  }
  function ids(){
    return selected.size?[...selected]:RUN.sel&&graph()[RUN.sel]?[String(RUN.sel)]:[];
  }
  function copy(){
    const which=ids();if(!which.length)return;
    capture();
    // The per-node history flags double as identities, independent of their on/off state.
    clip={nodes:which.map(id=>editor.getNodeFromId(id)),identities:breaks.get(editor.module)};
    pasteCount=0;buttons();
    flash("已复制 "+clip.nodes.length+" 个框");
  }
  function paste(){
    if(live()||!clip)return;
    const {nodes,identities}=clip;
    if(nodes.some(n=>!canDrop(n.name,editor.module)))return flash("所选框与当前流程不兼容");
    if(nodes.some(n=>n.name==="start")&&Object.values(graph()).some(n=>n.name==="start"))return flash("当前流程已有开始框，请取消选中开始框后复制");
    capture();
    const data=editor.export(),ns=data.drawflow[editor.module].data;
    let next=1;
    for(const m of Object.values(data.drawflow))for(const id in m.data)next=Math.max(next,Number(id)+1);
    const map=new Map(nodes.map(n=>[String(n.id),String(next++)]));
    const shift=36*(++pasteCount);
    const currentIds=breaks.get(editor.module);
    const resolve=id=>map.get(id)??(identities?.has(id)&&identities.get(id)===currentIds?.get(id)?id:null);
    for(const n of JSON.parse(JSON.stringify(nodes))){
      n.id=Number(map.get(String(n.id)));n.pos_x+=shift;n.pos_y+=shift;
      for(const port of [...Object.values(n.inputs),...Object.values(n.outputs)]){
        port.connections=port.connections.filter(c=>map.has(String(c.node)));
        for(const c of port.connections){
          c.node=map.get(String(c.node));
          for(const p of c.points||[]){p.pos_x+=shift;p.pos_y+=shift;}
        }
      }
      remapNodeRefs(n,resolve);
      ns[n.id]=n;
    }
    display(data,editor.module,map.values());capture();
  }
  function remove(){
    if(live())return;
    capture();const list=ids();
    for(const id of list)editor.removeNodeId("node-"+id);
    clearSelection();styleConns();capture();
  }
  function setMultiMode(on){
    multiMode=on;$("wbSelect").setAttribute("aria-pressed",String(on));
    editor.container.classList.toggle("selecting",on);
  }
  function consume(e){e.preventDefault();e.stopImmediatePropagation();}
  function down(e){
    if(drag){consume(e);return;}
    suppressMenu=false;
    const df=editor.container;
    if(e.button===2){
      consume(e);
      drag={kind:"pan",x:e.clientX,y:e.clientY,ox:editor.canvas_x,oy:editor.canvas_y,target:e.target};
      return;
    }
    if(e.button!==0||df.style.cursor==="crosshair")return;
    if(e.target.closest(".input,.output,.point,.connection,.drawflow-delete")){
      if(selected.size&&e.target.closest(".connection"))clearSelection();
      return;
    }
    const node=e.target.closest(".drawflow-node"),id=node?.id.slice(5),add=e.ctrlKey||e.metaKey;
    if(node&&(add||e.shiftKey||multiMode)){
      e.preventDefault();e.stopImmediatePropagation();
      const list=new Set(ids());if(!list.delete(id))list.add(id);select(list);return;
    }
    if(!node){
      consume(e);
      df.focus({preventScroll:true});
      editor.contextmenuDel();
      drag={kind:"box",x:e.clientX,y:e.clientY,pane:df.getBoundingClientRect(),initial:add||multiMode?ids():[]};
      return;
    }
    if(node&&selected.has(id)&&selected.size>1&&!live()){
      e.preventDefault();e.stopImmediatePropagation();capture();
      const origins=[],points=[];
      for(const key of selected){
        const n=graph()[key];origins.push([key,n.pos_x,n.pos_y]);
        for(const port of Object.values(n.outputs))for(const c of port.connections)
          if(selected.has(String(c.node)))for(const p of c.points||[])points.push([p,p.pos_x,p.pos_y]);
      }
      drag={kind:"group",x:e.clientX,y:e.clientY,origins,points};return;
    }
    if(selected.size)clearSelection();
  }
  function move(e){
    if(!drag)return;
    if(e.isTrusted&&e.type==="mousemove"&&!(e.buttons&(drag.kind==="pan"?2:1))){
      cancelDrag();return;
    }
    consume(e);
    const {kind,x,y,origins,points}=drag;
    if((kind==="box"||kind==="pan")&&!drag.moved){
      if(Math.hypot(e.clientX-x,e.clientY-y)<4)return;
      drag.moved=true;
      editor.container.classList.add(kind==="pan"?"panning":"box-selecting");
    }
    if(kind==="pan"){
      setFlowViewport(drag.ox+e.clientX-x,drag.oy+e.clientY-y);
      return;
    }
    if(kind==="box"){
      const {pane}=drag;
      if(!drag.rect){
        drag.rect=el("div",{class:"wb-rect"});
        editor.container.append(drag.rect);
      }
      const endX=pane.width?Math.max(pane.left,Math.min(pane.right,e.clientX)):e.clientX;
      const endY=pane.height?Math.max(pane.top,Math.min(pane.bottom,e.clientY)):e.clientY;
      drag.bounds={left:Math.min(x,endX),top:Math.min(y,endY),right:Math.max(x,endX),bottom:Math.max(y,endY)};
      Object.assign(drag.rect.style,{left:(drag.bounds.left-pane.left)+"px",top:(drag.bounds.top-pane.top)+"px",
        width:Math.abs(x-endX)+"px",height:Math.abs(y-endY)+"px"});
      return;
    }
    const dx=(e.clientX-x)/editor.zoom,dy=(e.clientY-y)/editor.zoom;
    for(const [id,a,b] of origins){
      const n=graph()[id];n.pos_x=a+dx;n.pos_y=b+dy;
      box(id).style.left=n.pos_x+"px";box(id).style.top=n.pos_y+"px";
    }
    for(const [p,a,b] of points){p.pos_x=a+dx;p.pos_y=b+dy;}
    for(const [id] of origins)editor.updateConnectionNodes("node-"+id);
  }
  function finishDrag(){
    const state=drag;
    drag=null;
    state?.rect?.remove();
    editor.container.classList.remove("panning","box-selecting");
    return state;
  }
  function cancelDrag(){
    if(!drag)return;
    const state=finishDrag();
    if(state.kind==="pan")suppressMenu=true;
    if(state.kind==="node"){editor.drag=false;editor.ele_selected=null;}
    if(state.origins)capture();
  }
  function up(e){
    if(!drag||e.button!==(drag.kind==="pan"?2:0))return;
    move(e);
    const state=finishDrag();
    if(state.kind==="pan"){
      suppressMenu=!!state.moved;
      // 有些环境在按下时就发 contextmenu，等松开确认是单击后再处理。
      if(!state.moved&&state.earlyMenu&&state.target.isConnected)
        state.target.dispatchEvent(new MouseEvent("contextmenu",{button:2,bubbles:true,cancelable:true,clientX:state.x,clientY:state.y}));
      return;
    }
    if(state.kind==="box"){
      const {bounds,initial}=state;
      if(!bounds){if(!initial.length)clearSelection();return;}
      const hits=Object.keys(graph()).filter(id=>{
        const r=box(id).getBoundingClientRect();
        return r.right>=bounds.left&&r.left<=bounds.right&&r.bottom>=bounds.top&&r.top<=bounds.bottom;
      });
      select([...initial,...hits]);
      setMultiMode(false);
    }else{
      if(state.kind==="node")editor.dragEnd(e);
      if(state.points.length)display(editor.export(),editor.module,ids());
      capture();
    }
  }
  function wheel(e){
    consume(e);
    if(!e.deltaY||drag||editor.drag||editor.drag_point||editor.connection)return;
    const step=e.deltaMode===0?Math.min(1,Math.abs(e.deltaY)/100):1;
    zoomFlow(editor.zoom-Math.sign(e.deltaY)*step*editor.zoom_value,e);
  }
  function setBreak(id,clear=false){
    const name=editor.module;
    if(name===MAIL_FLOW)return flash("邮件命令独立运行，不设置断点");
    capture();
    const flags=breaks.get(name);
    if(!flags)return;
    if(clear){for(const flag of flags.values())flag.on=false;}
    else{
      const flag=flags.get(String(id));
      if(!flag)return;
      flag.on=!flag.on;
    }
    paintBreaks();
    if(session?.flow===name&&live()){
      const body={flow:name,session:session.token,nodes:pins(name)};
      send=send.then(()=>api("/api/run/breakpoints",body)).catch(err=>flash("断点未同步："+err.message));
    }
  }
  function paintBreaks(){
    for(const n of editor.precanvas.querySelectorAll(".drawflow-node"))n.classList.toggle("has-break",pinned(n.id.slice(5)));
    buttons();
  }
  function decorate(n,node){
    node.classList.toggle("has-break",pinned(n.id));
    const head=node.querySelector(".nd-head");
    if(head)head.title=editor.module===MAIL_FLOW?"":"右键设置或取消断点（F9）";
    let note=node.querySelector(".wb-note");
    if(!n.data.note){note?.remove();return;}
    if(!note){note=el("div",{class:"wb-note"});node.querySelector(".nd-sum").after(note);}
    note.title=note.textContent=n.data.note;
  }
  function annotate(body,n){
    const area=el("textarea",{rows:2,"aria-label":"备注",placeholder:"添加框图注释",class:"wb-comment"});
    area.value=n.data.note||"";
    area.oninput=()=>{
      if(area.value)n.data.note=area.value;else delete n.data.note;
      const target=graph()[n.id];if(!target)return;
      if(area.value)target.data.note=area.value;else delete target.data.note;
      decorate(target,box(n.id));editor.updateConnectionNodes("node-"+n.id);
    };
    body.append(el("label",{},"备注"),area);
  }
  function clearTrace(){
    clearTimeout(animation);animation=null;play=[];
    document.querySelectorAll(".wb-step,.wb-pulse,.wb-hit").forEach(n=>n.classList.remove("wb-step","wb-pulse","wb-hit"));
  }
  function animate(){
    document.querySelectorAll(".wb-step,.wb-pulse").forEach(n=>n.classList.remove("wb-step","wb-pulse"));
    animation=null;
    if(!play.length||!$("wbHighlight").checked)return;
    const [,name,src,dest,out,inp]=play.shift();
    if(name===editor.module){
      box(src)?.classList.add("wb-step");
      if(dest){
        const line=editor.precanvas.querySelector(".connection.node_out_node-"+src+".node_in_node-"+dest+"."+out+"."+inp);
        line?.classList.add("wb-pulse");box(dest)?.classList.add("wb-step");
      }
    }
    animation=setTimeout(animate,play.length>8?60:165);
  }
  function update(s){
    buttons();
    const token=s.probes?.[0]?.session;
    if(token!==traceSession){clearTrace();traceSession=token;lastTrace=0;}
    const hit=s.status==="paused"&&s.break_at&&!s.in_mail&&s.flow===editor.module;
    for(const n of document.querySelectorAll(".wb-hit"))n.classList.remove("wb-hit");
    if(hit){
      const node=box(s.break_at);
      if(node&&!node.classList.contains("running"))node.classList.add("running");
      node?.classList.add("wb-hit");
      $("runStatus").append(el("b",{style:"color:#ad2525"},"　断点 #"+s.break_at+" · 执行前"));
    }
    if(s.status==="paused"||s.status==="stopped"||s.emergency){
      clearTimeout(animation);animation=null;play=[];
      document.querySelectorAll(".wb-step,.wb-pulse").forEach(n=>n.classList.remove("wb-step","wb-pulse"));
    }
    for(const item of s.trace||[]){
      if(item[0]<=lastTrace)continue;
      lastTrace=item[0];
      if($("wbHighlight").checked&&item[1]===editor.module&&!["paused","stopped"].includes(s.status)&&!s.emergency)
        play.push(item);
    }
    if(play.length>18)play=play.slice(-18);
    if(!animation&&play.length)animate();
  }
  function start(config,name){
    const token=config._probe_session;
    config._breakpoints=pins(name).filter(id=>config.flow.drawflow[name]?.data[id]);
    return ()=>{session={flow:name,token};};
  }
  function keyboard(e){
    if(editing(e.target)||e.isComposing||document.querySelector("dialog[open]"))return;
    const mod=e.ctrlKey||e.metaKey,k=e.key.toLowerCase();
    if(mod&&k==="s"){e.preventDefault();saveConfig(e.shiftKey);return;}
    if(!editor||$("flowView").style.display==="none"||!document.querySelector(".nav.on[data-view=flowView]"))return;
    if(e.key==="Escape"){cancelDrag();setMultiMode(false);if(selected.size)clearSelection();return;}
    if(editor.container.style.cursor==="crosshair"||drag)return;
    let act;
    if(k==="f9"&&ids().length===1)act=()=>setBreak(ids()[0]);
    else if(mod&&k==="a")act=()=>select(Object.keys(graph()));
    else if(mod&&k==="z")act=()=>history(e.shiftKey);
    else if(mod&&k==="y")act=()=>history(true);
    else if(mod&&k==="c"&&ids().length)act=copy;
    else if(mod&&k==="v"&&clip)act=paste;
    else if(k==="delete"&&ids().length)act=remove;
    if(act){e.preventDefault();e.stopImmediatePropagation();act();}
  }
  function attach(){
    const df=editor.container;
    df.addEventListener("mousedown",down,true);
    // Drawflow 完成节点选择后共用多选的绝对位移，避免每帧读取取整的 offsetLeft/Top。
    editor.on("clickEnd",e=>{
      if(e.type!=="mousedown"||e.button!==0||!editor.drag||!editor.node_selected)return;
      const id=editor.node_selected.id.slice(5),n=graph()[id];
      drag={kind:"node",x:e.clientX,y:e.clientY,origins:[[id,n.pos_x,n.pos_y]],points:[]};
    });
    df.addEventListener("wheel",wheel,{capture:true,passive:false});
    df.addEventListener("contextmenu",e=>{
      if(drag?.kind==="pan"){drag.earlyMenu=true;consume(e);return;}
      if(suppressMenu){suppressMenu=false;consume(e);return;}
      if(df.style.cursor==="crosshair"||e.target.closest(".dport,.connection.dconn"))return;
      const node=e.target.closest(".drawflow-node");
      if(node&&!e.target.closest(".input,.output")){
        consume(e);setBreak(node.id.slice(5));
      }else if(e.target.closest(".main-path")){
        // 保留执行线的删除菜单，不能让右键拖动改动原来的选择。
        if(selected.size)clearSelection();
        editor.click(e);
      }else consume(e);
    },true);
    document.addEventListener("mousemove",move,true);document.addEventListener("mouseup",up,true);
    window.addEventListener("blur",cancelDrag);
    df.addEventListener("pointercancel",cancelDrag);
    for(const event of ["nodeCreated","nodeRemoved","connectionCreated","connectionRemoved","nodeMoved","rerouteMoved","addReroute","removeReroute","moduleCreated","moduleRemoved","import"])
      editor.on(event,queue);
    editor.on("nodeRemoved",id=>{
      id=String(id);
      selected.delete(id);
      if(String(RUN.sel)===id){RUN.sel=null;propsIdle();}
      // Invalidate references in the same undo entry as the deletion.
      for(const n of Object.values(graph())){
        if(!remapNodeRefs(n,target=>target===id?null:target))continue;
        refreshNode(n.id);
        if(String(RUN.sel)===String(n.id))showNodeProps(n.id);
      }
    });
    editor.on("moduleChanged",()=>{
      cancelDrag();clearSelection();setMultiMode(false);clearTrace();queue();
      df.style.backgroundPosition=df.style.backgroundSize="";
      $("flowZoom").textContent="100%";
    });
    $("flowView").addEventListener("input",e=>{if(editing(e.target))capture(e.target);});
    $("flowView").addEventListener("focusout",()=>{group=null;});
    $("flowView").addEventListener("change",()=>capture());
    $("flowView").addEventListener("click",queue);
    $("flowView").addEventListener("dblclick",queue);
    $("flowView").addEventListener("paste",queue);
    $("wbUndo").onclick=()=>history();$("wbRedo").onclick=()=>history(true);
    $("wbCopy").onclick=copy;$("wbPaste").onclick=paste;
    $("wbSelect").onclick=()=>setMultiMode(!multiMode);
    $("wbClear").onclick=()=>setBreak(null,true);
    $("wbHighlight").onchange=()=>{
      if(!$("wbHighlight").checked){
        clearTimeout(animation);play=[];animate();
        editor.precanvas.querySelectorAll(".running").forEach(n=>n.classList.remove("running"));
      }
    };
  }
  function install(){
    reset();
    document.addEventListener("keydown",keyboard,true);
    for(const event of ["input","change","click","paste","drop"])
      document.addEventListener(event,e=>{if(!e.target.closest?.("#flowView"))later();},true);
    $("dismissReminder").onclick=()=>{$("saveReminder").hidden=true;remindAt=Date.now()+period;};
    setInterval(tick,5000);
    // Catch asynchronous object changes, including delayed capture and OCR.
    setInterval(checkDirty,30000);
  }
  return {reset,saved,install,attach,decorate,annotate,start,update,history,copy,paste,remove,select,capture,tick,checkDirty,
    stamp:()=>[flow(),objects()],ready:()=>send,paintBreaks,
    initialized(){resetHistory();cleanGraph=flow();checkDirty();},
    forget(name,next){
      breaks=new Map(breaks);
      if(next&&breaks.has(name))breaks.set(next,breaks.get(name));
      breaks.delete(name);selected.clear();buttons();
    }};
})();
