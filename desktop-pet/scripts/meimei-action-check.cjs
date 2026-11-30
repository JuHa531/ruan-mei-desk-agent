'use strict';
const {createServer}=require('node:http'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright'),workspace=path.resolve(__dirname,'..'),out=path.join(workspace,'artifacts');
const root=path.resolve(process.argv.find(arg=>arg.startsWith('--renderer-root='))?.slice(16)??workspace);
const record=process.argv.includes('--record');
const allActions=process.argv.includes('--all-actions');
const cycleSeconds=Number(process.argv.find(arg=>arg.startsWith('--cycle='))?.slice(8)??17);
assert.ok(Number.isFinite(cycleSeconds)&&cycleSeconds>0,'--cycle must be a positive number of seconds');
const server=createServer((req,res)=>{const pathname=new URL(req.url,'http://localhost').pathname;if(pathname==='/review.html'){res.setHeader('Content-Type','text/html');res.end('<!doctype html><body style="margin:0;background:#edf3ef"></body>');return;}
 const file=path.resolve(root,'.'+pathname);if(!file.startsWith(root+path.sep)){res.writeHead(403).end();return;}
 try{res.setHeader('Content-Type',({'.mjs':'text/javascript','.png':'image/png'})[path.extname(file)]||'application/octet-stream');res.end(fs.readFileSync(file));}catch{res.writeHead(404).end();}});
(async()=>{await new Promise(r=>server.listen(0,'127.0.0.1',r));const browser=await chromium.launch({channel:'msedge',headless:true});try{
 const page=await browser.newPage({viewport:{width:1200,height:1600}});await page.goto(`http://127.0.0.1:${server.address().port}/review.html`);
 const report=await page.evaluate(async({record,cycleSeconds,allActions})=>{
  const{loadCharacter,warmCharacterPoses,drawCharacter}=await import('/renderer/faithful-character.mjs');
  const{SHOW_PROFILE}=await import('/renderer/golden-show-motion.mjs');
  const{createPetState,applyAction,advance}=await import('/renderer/state.mjs');
  const{rememberPaintedScene}=await import('/renderer/action-motion.mjs');
  const{createCharacterHitRegion}=await import('/renderer/hit-region.mjs');
  const rig=await loadCharacter(),settings={hairMotion:true,motionBlur:true,actionSpeed:1,poseTransition:true},c=document.createElement('canvas');c.width=600;c.height=800;const ctx=c.getContext('2d',{willReadFrequently:true});await warmCharacterPoses(rig,settings);
  if(rig.profile!==SHOW_PROFILE)throw new Error('This check requires the live seated rig');
  const makeState=()=>({...createPetState(),characterProfile:SHOW_PROFILE});
  const paint=(state,options=settings)=>{
   drawCharacter(ctx,rig,state,options);
   const frame=rig.lastFrame;
   rememberPaintedScene(state,frame.scene);
   return frame;
  };
  const sheet=document.createElement('canvas');sheet.width=1200;sheet.height=1800;const sc=sheet.getContext('2d');sc.fillStyle='#edf3ef';sc.fillRect(0,0,1200,1800);
  const cases=allActions?
   [['idle',2],['cake',0],['cake',4.25],['tea',0],['tea',4.2]]:
   [['idle',2],['tea',0],['tea',1.6],['tea',4.3],['tea',6.8],['tea',15.5]];
  const coveragePoses=allActions?['idle','cake','tea']:['idle','tea'],frames=[];
  for(const[i,[pose,time]]of cases.entries()){
   const s={...makeState(),pose,time,actionTime:time};const frame=paint(s,{...settings,motionBlur:false});sc.drawImage(c,i%3*400,Math.floor(i/3)*600,400,533);sc.fillStyle='#22584d';sc.font='18px sans-serif';sc.fillText(pose+' '+time+'s',i%3*400+15,Math.floor(i/3)*600+560);
   frames.push({pose,time,scene:frame.scene,arms:frame.arms,mouth:frame.mouth});
  }
  if(allActions){
   const s=makeState();applyAction(s,{type:'pose',id:'cake'},settings);
   s.time=s.actionTime=.4;paint(s,{...settings,motionBlur:false});sc.drawImage(c,0,1200,400,533);
  }
  const report={renderer:rig.renderer.mode,frames,coverage:[],transitions:[],sheet:sheet.toDataURL()};
  for(const pose of coveragePoses)for(const time of[0,1,2.8,4.3,7.6,9.6,11.8,15.5]){
   const s={...makeState(),pose,time,actionTime:time};paint(s);
   const region=createCharacterHitRegion(rig,s,settings),mask=new Uint8Array(600*800);for(const r of region.rects)for(let y=Math.max(0,r.y);y<Math.min(800,r.y+r.height);y++)mask.fill(1,y*600+Math.max(0,r.x),y*600+Math.min(600,r.x+r.width));
   const pixels=ctx.getImageData(0,0,600,800).data;let missing=0;for(let y=0;y<800;y+=2)for(let x=0;x<600;x+=2)if(pixels[(y*600+x)*4+3]>32&&!mask[y*600+x])missing++;report.coverage.push({pose,time,missing,rectangles:region.rects.length});
  }
  for(const from of coveragePoses)for(const to of coveragePoses){
   if(from===to)continue;const state={...makeState(),pose:from,time:4.2,actionTime:4.2,motionTime:0},still={...settings,hairMotion:true,motionBlur:false};
   paint(state,still);const before=ctx.getImageData(0,0,600,800).data;
   applyAction(state,{type:'pose',id:to},still);paint(state,still);const after=ctx.getImageData(0,0,600,800).data;
   let firstFrameError=0;for(let i=0;i<before.length;i++)firstFrameError+=Math.abs(before[i]-after[i]);report.transitions.push({from,to,firstFrameError});
   for(const t of[.3,.65,1.1,1.7,2.2]){
    const current={...state,actionTime:4.2+t,time:4.2+t};paint(current);const region=createCharacterHitRegion(rig,current,settings),pixels=ctx.getImageData(0,0,600,800).data;
    const mask=new Uint8Array(600*800);for(const r of region.rects)for(let y=Math.max(0,r.y);y<Math.min(800,r.y+r.height);y++)mask.fill(1,y*600+Math.max(0,r.x),y*600+Math.min(600,r.x+r.width));
    let missing=0;for(let y=0;y<800;y+=3)for(let x=0;x<600;x+=3)if(pixels[(y*600+x)*4+3]>32&&!mask[y*600+x])missing++;report.coverage.push({from,pose:to,time:t,missing,rectangles:region.rects.length});
   }
  }
  if(record){
   const chunks=[],output=document.createElement('canvas');output.width=600;output.height=800;
   document.body.append(output);
   const oc=output.getContext('2d'),recordSettings={...settings,headTracking:false,skeletonPreview:record==='skeleton'};
   const stream=output.captureStream(30);
   const recorder=new MediaRecorder(stream,{mimeType:'video/webm;codecs=vp9',videoBitsPerSecond:3500000});
   recorder.ondataavailable=event=>{if(event.data.size)chunks.push(event.data);};
   const done=new Promise((resolve,reject)=>{
    recorder.onstop=resolve;recorder.onerror=event=>reject(event.error);
   });
   recorder.start();
   const state=makeState();
   let last,frames=0,selected=false,released=false,idleAt=null,firstFrameAt;
   const phases={'seated-rest':'待机','hold-cup':'端杯','raise-or-lower-cup':'举杯 / 放低','sip':'杯口到嘴边'};
   await new Promise((resolve,reject)=>{
    function tick(now){
     try {
      firstFrameAt??=now;
      const dt=last===undefined?0:(now-last)/1000;last=now;
      if(now-firstFrameAt>60000)throw new Error('Timed out recording the cup cycle');
      if(!selected&&state.time>=.65){
       applyAction(state,{type:'pose',id:'tea'},recordSettings);
       selected=true;
      }
      if(selected&&!released&&!state.poseMotion&&state.actionTime-state.actionStartedAt>=cycleSeconds){
       if(state.pose!=='idle')applyAction(state,{type:'pose',id:'idle'},recordSettings);
       released=true;
      }
      advance(state,dt,recordSettings);
      const frame=paint(state,recordSettings);
      oc.fillStyle='#edf3ef';oc.fillRect(0,0,600,800);oc.drawImage(c,0,0);
      oc.font='17px Microsoft YaHei';oc.fillStyle='#22584d';oc.fillText('双手端杯喝咖啡',16,28);
      oc.font='14px Microsoft YaHei';
      const label=state.poseMotion?(released?'放回杯子':'伸手端杯'):(phases[frame.scene.phase]||'');
      if(label)oc.fillText(label,16,52);
      frames++;
      if(released&&!state.poseMotion)idleAt??=now;
      if(idleAt!==null&&now-idleAt>=400)resolve();
      else requestAnimationFrame(tick);
     } catch(error){reject(error);}
    }
    requestAnimationFrame(tick);
   });
   recorder.stop();await done;stream.getTracks().forEach(track=>track.stop());
   const video=new Blob(chunks,{type:'video/webm'});
   report.video=await new Promise((resolve,reject)=>{
    const file=new FileReader();file.onload=()=>resolve(file.result.split(',')[1]);file.onerror=()=>reject(file.error);
    file.readAsDataURL(video);
   });
   report.videoFrames=frames;
   report.videoDurationSeconds=(last-firstFrameAt)/1000;
  }return report;
 },{record:record&&(process.argv.includes('--skeleton')?'skeleton':'video'),cycleSeconds,allActions});
 fs.mkdirSync(out,{recursive:true});fs.writeFileSync(path.join(out,'meimei-action-sheet.png'),Buffer.from(report.sheet.split(',')[1],'base64'));delete report.sheet;
 if(report.video){fs.writeFileSync(path.join(out,'meimei-coffee.webm'),Buffer.from(report.video,'base64'));delete report.video;}
 fs.writeFileSync(path.join(out,'meimei-action-check.json'),JSON.stringify(report,null,2));
 for(const r of report.coverage)assert.equal(r.missing,0,`native shape clips ${r.pose}@${r.time}: ${r.missing}`);
 for(const r of report.transitions)assert.equal(r.firstFrameError,0,`action selection jumps at ${r.from} to ${r.to}`);
 console.log(JSON.stringify({renderer:report.renderer,coverageSamples:report.coverage.length,missing:report.coverage.reduce((n,v)=>n+v.missing,0),transitions:report.transitions,videoFrames:report.videoFrames,videoDurationSeconds:report.videoDurationSeconds}));
 }finally{await browser.close();server.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
