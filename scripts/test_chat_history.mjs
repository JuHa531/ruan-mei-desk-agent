// Chat history: move from localStorage to files, failures, two windows, deletion.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const html=fs.readFileSync(new URL('../app/agent.html',import.meta.url),'utf8');
const code=html.slice(html.indexOf('function hasSessionContent('),html.indexOf('/* ---------------- 渲染 ---------------- */'));
const copy=v=>JSON.parse(JSON.stringify(v));
const say=(id,...t)=>({id,title:t[0],items:t.map((text,i)=>({role:i%2?'assistant':'user',text,...(i%2?{done:true,tools:[]}:{})}))});

class Storage{                       // localStorage with a size limit
  constructor(limit=Infinity){this.m=new Map();this.limit=limit;}
  get length(){return this.m.size;} key(i){return [...this.m.keys()][i]??null;}
  getItem(k){return this.m.has(k)?this.m.get(k):null;} removeItem(k){this.m.delete(k);}
  setItem(k,v){const n=[...this.m].reduce((a,[x,y])=>a+(x===k?0:y.length),0)+v.length;if(n>this.limit)throw new Error('QuotaExceededError');this.m.set(k,String(v));}
}
class Backend{                       // same answers as app/chat_store.py for the simple cases
  constructor(){this.files=new Map();this.deleted=new Set();this.mode='ok';this.log=[];}
  fetch=async(path,opt)=>{
    this.log.push(path);
    const reply=(status,body)=>({status,ok:status<400,json:async()=>copy(body)});
    if(this.mode==='down')throw new TypeError('Failed to fetch');
    if(this.mode==='old')return {status:404,ok:false,json:async()=>{throw new Error('text');}};
    if(this.mode==='disk'&&opt)return reply(500,{error:'写不进文件：disk full'});
    if(path==='/api/chats')return reply(200,{sessions:[...this.files.values()].reverse(),damaged:this.damaged||[],unreadable:0});
    const body=JSON.parse(opt.body);
    if(path.endsWith('delete')){this.deleted.add(body.id);this.files.delete(body.id);return reply(200,{state:'deleted',id:body.id});}
    const s=body.session,old=this.files.get(s.id);
    if(this.deleted.has(s.id)&&body.migrate)return reply(200,{state:'deleted',id:s.id,rev:0});
    if(old&&body.migrate)return reply(200,{state:JSON.stringify(old.session)===JSON.stringify(s)?'same':'contained',id:s.id,title:s.title,rev:old.rev});
    if(old&&body.rev!==old.rev){const n={...s,id:s.id+'-copy',title:s.title+'（另一个窗口）'};this.files.set(n.id,{session:n,rev:1});
      return reply(200,{state:'copied',id:n.id,title:n.title,rev:1,other:old});}
    const kept=this.mode==='lossy'?{...s,items:s.items.slice(1)}:s;
    this.files.set(s.id,{session:kept,rev:(old?old.rev:0)+1});return reply(200,{state:'saved',id:s.id,title:s.title,rev:this.files.get(s.id).rev});
  }
}
let ids=0;
function open(storage,backend){
  const w={localStorage:storage,fetch:backend.fetch,toasts:[],busy:false,console,setTimeout:()=>0,clearTimeout(){},bootOpener:'',pickOpener:()=>'',
    crypto:{randomUUID:()=>'new-session-'+(++ids)},inp:{focus(){}},render(){},renderSessions(){}};
  w.toast=t=>w.toasts.push(t);vm.createContext(w);
  vm.runInContext(code+`\nthis.api={list:()=>sessions,note:()=>chatNote,sync:chatSync,save:saveSessions,add:newSession,cur,del:id=>delSession(id,{stopPropagation(){}}),pick:id=>curId=id};`,w);
  return w;
}
const texts=w=>copy(w.api.list()).map(s=>s.items.map(i=>i.text).join('|'));
const OLD=JSON.stringify([say('session-3','三'),say('session-2','二','答'),say('session-1','一')]);

{ // two different old sessions with one id: both are shown and both are stored, also while the back end is away
  const ls=new Storage(),be=new Backend(),raw=JSON.stringify([say('s','甲'),say('s','乙'),say('t','丙')]);ls.setItem('rm_sessions',raw);
  be.mode='down';let w=open(ls,be);await w.api.sync();assert.deepEqual(texts(w),['甲','乙','丙']);
  be.mode='disk';await w.api.sync();assert.deepEqual(texts(w),['甲','乙','丙']);
  be.mode='ok';await w.api.sync();assert.deepEqual(texts(w).sort(),['丙','乙','甲'].sort());assert.equal(be.files.size,3);
  w=open(ls,be);await w.api.sync();assert.equal(texts(w).length,3);assert.equal(ls.getItem('rm_sessions'),raw);
}
{ // move, verify, keep the old copy, open again
  const ls=new Storage(),be=new Backend();ls.setItem('rm_sessions',OLD);
  let w=open(ls,be);assert.deepEqual(texts(w),['三','二|答','一'],'shown at once');
  await w.api.sync();
  assert.deepEqual(copy([...be.files.values()].map(x=>x.session).reverse()),JSON.parse(OLD));
  assert.equal(JSON.parse(ls.getItem('rm_chat_moved')).count,3);assert.equal(ls.getItem('rm_sessions'),OLD);
  assert.match(w.toasts[0],/3 个会话/);
  w=open(ls,be);await w.api.sync();assert.deepEqual(texts(w),['三','二|答','一']);assert.equal(w.toasts.length,0);
  w.api.del('session-2');await w.api.sync();
  ls.removeItem('rm_chat_moved');                                   // even if moved once more
  w=open(ls,be);await w.api.sync();assert.deepEqual(texts(w),['三','一'],'deleted stays deleted');
  assert.equal(ls.getItem('rm_sessions'),OLD);
  // the second browser profile brings its own history
  const other=new Storage();other.setItem('rm_sessions',JSON.stringify([say('session-9','九')]));
  w=open(other,be);await w.api.sync();assert.equal(w.api.list().length,3);
  console.log('PASS: old sessions are moved, checked and never removed from the browser');
}
{ // a move that does not check out is not marked as done
  const ls=new Storage(),be=new Backend();ls.setItem('rm_sessions',OLD);be.mode='lossy';
  let w=open(ls,be);await w.api.sync();
  assert.equal(ls.getItem('rm_chat_moved'),null);assert.match(w.api.note(),/没核对上/);assert.equal(w.api.list().length,3);
  console.log('PASS: a failed check leaves the old data in charge');
}
for(const [mode,why] of [['old',/旧版本/],['down',/连不上/],['disk',/disk full/]]){
  const ls=new Storage(),be=new Backend();ls.setItem('rm_sessions',OLD);be.mode=mode;
  let w=open(ls,be);await w.api.sync();
  w.api.add();const s=w.api.cur();s.items.push({role:'user',text:'新话'});w.api.save();await w.api.sync();
  w.api.del('session-1');await w.api.sync();
  assert.match(w.api.note(),why);assert.match(w.api.note(),/浏览器里，会自动重试/);assert.ok(w.toasts.length);
  w=open(ls,be);assert.deepEqual(texts(w),['新话','三','二|答'],mode+': survives a restart without files');
  be.mode='ok';w=open(ls,be);await w.api.sync();
  assert.deepEqual(texts(w).sort(),['新话','三','二|答'].sort());assert.equal(be.files.size,3);assert.equal(w.api.note(),'');
  assert.equal([...ls.m.keys()].filter(k=>k.startsWith('rm_chat_out')).length,0);assert.equal(ls.getItem('rm_sessions'),OLD);
}
console.log('PASS: old backend, no backend and full disk are shown and caught up later');
{ // the browser is full as well: say so, never throw
  const ls=new Storage(OLD.length+10),be=new Backend();ls.setItem('rm_sessions',OLD);be.mode='disk';
  const w=open(ls,be);w.api.add();w.api.cur().items.push({role:'user',text:'放不下'});w.api.save();await w.api.sync();
  assert.match(w.api.note(),/会丢掉最近/);
  be.mode='ok';await w.api.sync();assert.ok([...be.files.values()].some(x=>x.session.items[0].text==='放不下'));assert.equal(w.api.note(),'');
  console.log('PASS: a full browser store does not stop the chat');
}
{ // unreadable old data is reported and left alone
  const ls=new Storage(),be=new Backend();ls.setItem('rm_sessions','[{"id":"x","ite');
  const w=open(ls,be);w.api.add();w.api.cur().items.push({role:'user',text:'继续'});w.api.save();await w.api.sync();
  assert.equal(ls.getItem('rm_sessions'),'[{"id":"x","ite');assert.match(w.api.note(),/读不出来/);assert.equal(be.files.size,1);
  console.log('PASS: damaged old data is not wiped');
}
{ // text changed while it is being sent; only changed sessions are sent; `shown` is not stored
  const ls=new Storage(),be=new Backend();ls.setItem('rm_sessions',OLD);const w=open(ls,be);await w.api.sync();be.log.length=0;
  w.api.pick('session-3');const s=w.api.cur();s.items.push({role:'assistant',text:'',shown:'半',done:false});w.api.save();
  s.items[1].text='说完了';s.items[1].done=true;w.api.save();await w.api.sync();
  assert.deepEqual(copy(be.files.get('session-3').session.items[1]),{role:'assistant',text:'说完了',done:true});
  assert.ok(be.log.length<=2);w.api.save();assert.ok(be.log.length<=2);
  console.log('PASS: the latest text wins and unchanged sessions stay quiet');
}
{ // two windows on the same session
  const be=new Backend(),one=open(new Storage(),be);one.api.add();one.api.cur().items.push({role:'user',text:'起头'});one.api.save();await one.api.sync();
  const id=one.api.cur().id,two=open(new Storage(),be);await two.api.sync();two.api.pick(id);
  one.api.cur().items.push({role:'user',text:'甲'});one.api.save();await one.api.sync();
  two.api.cur().items.push({role:'user',text:'乙'});two.api.save();await two.api.sync();
  assert.deepEqual(texts(two).sort(),['起头|乙','起头|甲'].sort());assert.equal(two.api.cur().items[1].text,'乙');
  two.api.cur().items.push({role:'user',text:'丙'});two.api.save();await two.api.sync();assert.equal(be.files.size,2);
  console.log('PASS: two windows keep both versions');
}
