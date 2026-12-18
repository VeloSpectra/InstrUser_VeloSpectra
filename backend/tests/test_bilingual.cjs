// SPDX-License-Identifier: GPL-3.0-only
const {JSDOM} = require('jsdom'), path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const page = await JSDOM.fromFile(path.resolve(__dirname, '../../frontend/index.html'), {
    runScripts:'dangerously', resources:'usable', pretendToBeVisual:true,
    beforeParse(w) {
      w.alert = message=>{throw Error(message)};
      w.confirm = ()=>true;
      const store = new Map([['instr.ui.language','zh-CN']]);
      Object.defineProperty(w,'localStorage',{value:{getItem:k=>store.get(k), setItem:(k,v)=>store.set(k,v)}});
    }
  });
  const w = page.window, d = w.document;
  try {
    if (d.readyState !== 'complete') await new Promise(resolve=>w.addEventListener('load',resolve,{once:true}));
    assert.equal(await w.uiLanguage.ready,true);
    const view = id=>w.showView(d.querySelector('[data-view="'+id+'"]'));
    const snapshot = ()=>w.eval('JSON.stringify({...configData(),saved_at:null})');
    assert.equal(d.documentElement.lang, 'zh-CN');
    view('flowView');
    w.eval('loadFlowData({drawflow:{"我的工程":{data:{}}}});addFlowNode("const",180,80,{valueType:"文本",value:"保存"})');
    view('objView');
    w.eval('state.instruments[0].name=state.instruments[0].props["名称"]="保存";render()');
    const saved = snapshot();
    const select=d.createElement("select");
    select.append(new w.Option("开启"),new w.Option("关闭"));
    d.body.append(select);
    for(const lang of ['en-US','zh-CN','en-US','zh-CN']){
      await w.uiLanguage.change(lang);
      await new Promise(r=>w.setTimeout(r,20));
      assert.equal(d.documentElement.lang,lang);
      assert.equal(d.querySelector('[data-view="setView"]').textContent,lang==='en-US'?'Settings':'全局设置');
      assert.equal(d.querySelector('#interfaceLanguage').value,lang);
      assert.equal(d.querySelector('#noticesLink').getAttribute('href'),
        lang==='en-US'?'legal/THIRD_PARTY_NOTICES.txt':'legal/THIRD_PARTY_NOTICES.zh-CN.txt');
      assert.equal(select.value,'开启');
      assert.equal(d.querySelector('#root .tab.active').textContent.trim(),'保存');
      assert.equal(snapshot(),saved);
    }
    view('setView');
    const field=d.querySelector('#setRoot input');
    field.value='光谱仪 A / 保存';
    await w.uiLanguage.change('en-US');
    assert.equal(field.value,'光谱仪 A / 保存');
    assert.equal(snapshot(),saved);
    console.log('PASS live bilingual toggles, literal names, options, open edits and diagram serialization');
  } finally {w.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

