// SPDX-License-Identifier: GPL-3.0-only
// The project vocabulary is stable. Only render display strings, never replace project data.
(() => {
  'use strict';
  const han = /[\u3400-\u9fff]/;
  const segment = /[\u3400-\u9fff]+(?:[，；。！？][\u3400-\u9fff]+)*/g;
  const punctuation = {'，':', ', '。':'. ', '！':'!', '？':'?', '：':': ', '；':'; ', '（':' (', '）':') ', '、':', ', '「':'“','」':'”','　':' ', '【':'[','】':']'};
  const words = new Map(), originals = new WeakMap();
  let locale = 'zh-CN', choice = 'auto', busy = true, installed = false;
  const skip = 'script,style,textarea,input,code,[contenteditable=true],[data-verbatim]';
  const attributes = ['title','aria-label','placeholder','alt'];
  const system = () => navigator.language.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en-US';

  function translate(value) {
    if(locale !== 'en-US' || typeof value !== 'string' || !han.test(value))return value;
    if(words.has(value))return words.get(value);
    if(words.has(value.trim()))return value.replace(value.trim(),()=>words.get(value.trim()));
    const t=value.replace(segment,(s,i,all)=>{
      let v=words.get(s) ?? s.replace(/[\u3400-\u9fff]+/g,k=>words.get(k)??k);
      if(v===s)return s;
      if(/[a-zA-Z0-9\])]/.test(all[i-1]||''))v=' '+v;
      if(/[a-zA-Z0-9#]/.test(all[i+s.length]||''))v+=' ';
      return v;
    });
    if(t===value)return value;
    return t.replace(/[，。！？：；（）、「」　【】]/g,s=>punctuation[s]).replace(/ {2,}/g,' ').replace(/ +([.,:;!?%)])/g,'$1');
  }

  // Store the original per node. Reversing an English dictionary would conflate
  // different labels and could corrupt an arbitrary English name on a round trip.
  function render(node, key, value) {
    let entries=originals.get(node);
    const old=entries?.get(key);
    if(!old && (locale==='zh-CN' || !value || !han.test(value)))return;
    const source=old && value===old.display ? old.source : value;
    const target=translate(source);
    if(target!==source){
      if(!entries)originals.set(node,entries=new Map());
      entries.set(key,{source,display:target});
    }else entries?.delete(key);
    if(target===value)return;
    if(key)node.setAttribute(key,target);
    else {
      const parent=node.parentElement;
      // A bare option derives its value from its text. Freeze the original value first.
      if(parent.tagName==='OPTION' && !parent.hasAttribute('value'))parent.value=parent.textContent;
      node.data=target;
    }
  }
  function visit(node){
    if(node.nodeType===3){
      if(!node.parentElement || node.parentElement.closest(skip) || node.parentElement.matches("[data-custom-flow],[data-custom-name]"))return;
      render(node,'',node.data);
    }else if(node.nodeType===1){
      if(node.matches('script,style,[data-verbatim]'))return;
      for(const k of attributes)if(k!=="title" || !node.hasAttribute("data-custom-name"))render(node,k,node.getAttribute(k));
      if(!node.matches(skip))for(const c of node.childNodes)visit(c);
    }
  }
  const watcher=new MutationObserver(records=>{
    if(locale!=='en-US')return;
    const pending=new Set();
    for(const r of records){
      if(r.type==='childList')for(const n of r.addedNodes)pending.add(n);
      else pending.add(r.target);
    }
    for(const n of pending)if(n.isConnected && !pending.has(n.parentNode) && !n.parentElement?.closest('[data-verbatim]'))visit(n);
  });

  function syncControls(){
    const combo=document.getElementById('interfaceLanguage');
    const quick=document.getElementById('switchLanguage');
    if(combo){combo.value=choice;combo.disabled=busy;}
    if(quick){
      quick.textContent=locale==='en-US'?'简体中文':'English';
      quick.title=translate('切换到英文');
      quick.disabled=busy;
    }
  }
  function apply(result){
    if(!['auto','zh-CN','en-US'].includes(result.choice)||!['zh-CN','en-US'].includes(result.language))
      throw Error('Invalid language setting');
    watcher.disconnect();
    choice=result.choice;
    locale=result.language;
    document.documentElement.lang=locale;
    document.title=translate('InstrUser_VeloSpectra 1.4.0 · 仪器自动化配置');
    const notices=document.getElementById('noticesLink');
    if(notices)notices.href='legal/THIRD_PARTY_NOTICES'+(locale==='zh-CN'?'.zh-CN':'')+'.txt';
    const preview=document.querySelector('#aboutApp iframe');
    if(preview?.dataset.notices==='1' && notices)preview.src=notices.href;
    visit(document.body);
    syncControls();
    if(locale==='en-US')watcher.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:attributes});
    // Resize connectors after label wrapping. Do not import, clear or rebuild a flow.
    requestAnimationFrame(()=>window.dispatchEvent(new Event('instr-language')));
  }
  async function change(value){
    if(busy || !installed || value===choice)return;
    busy=true;syncControls();
    try{
      const result=BACKEND.token?await api('/api/language',{choice:value}):localPreference(value);
      apply(result);
    }catch(e){alert('无法保存语言设置，请重试。');}
    finally{busy=false;syncControls();}
  }
  function localPreference(value){
    if(value)localStorage.setItem('instr.ui.language',value);
    let stored;
    try{stored=localStorage.getItem('instr.ui.language');}catch{return {choice:'auto',language:'zh-CN'};}
    const selected=['zh-CN','en-US'].includes(stored)?stored:'auto';
    return {choice:selected,language:selected==='auto'?system():selected};
  }
  async function start(){
    const load=async lang=>{
      const r=await fetch('locales/'+lang+'.json',{cache:'no-store'});
      if(!r.ok)throw Error('Language resource unavailable');
      return r.json();
    };
    try{
      let saved;
      if(location.protocol==='file:'){
        await new Promise((resolve,reject)=>{
          const script=document.createElement('script');
          script.src='locales/offline.js';script.onload=resolve;script.onerror=reject;
          document.head.append(script);
        });
        for(const [text,label] of Object.entries(window.offlineTranslations))words.set(text,label);
        saved=localPreference();
      }else{
        const [zh,en,preference]=await Promise.all([load('zh-CN'),load('en-US'),
          BACKEND.token?api('/api/language'):localPreference()]);
        for(const k of Object.keys(zh))if(typeof en[k]==='string')words.set(zh[k],en[k]);
        saved=preference;
      }
      const frame=document.querySelector('#aboutApp iframe');
      if(frame)for(const a of document.querySelectorAll('#aboutApp a[target="licenseText"]')){
        a.addEventListener('click',()=>{frame.dataset.notices=a.id==='noticesLink'?'1':'0';});
      }
      installed=true;
      apply(saved);
      busy=false;syncControls();
    }catch(e){
      console.error('Language setup failed',e);
      const notice=document.getElementById('languageFailure');
      if(notice)notice.hidden=false;
    }
    return installed;
  }
  for(const name of ['alert','confirm','prompt']){
    const dialog=window[name].bind(window);
    window[name]=(msg,...args)=>dialog(translate(msg),...args);
  }
  window.uiLanguage={
    get language(){return locale;},get choice(){return choice;},
    change, translate, syncControls, toggle:()=>change(locale==='en-US'?'zh-CN':'en-US'),
    ready:new Promise(resolve=>document.addEventListener('DOMContentLoaded',()=>resolve(start()),{once:true}))
  };
})();
