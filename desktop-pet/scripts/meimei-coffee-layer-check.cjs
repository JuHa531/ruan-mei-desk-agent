'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const { createServer } = require('node:http');
const path = require('node:path');
const { chromium } = require('playwright');

const workspace = path.resolve(__dirname, '..');
const option = name => process.argv.find(arg => arg.startsWith(name + '='))?.slice(name.length + 1);
const roots = {
  current: path.resolve(option('--renderer-root') || workspace),
  before: option('--before-root') ? path.resolve(option('--before-root')) : null,
};
const server = createServer(async (request, response) => {
  const [, profile, ...segments] = new URL(request.url, 'http://localhost').pathname.split('/');
  const root = roots[profile];
  if (segments[0] === 'review.html') {
    response.setHeader('Content-Type', 'text/html');
    response.end('<!doctype html><body></body>');
    return;
  }
  if (!root) { response.writeHead(404).end(); return; }
  const file = path.resolve(root, ...segments.map(decodeURIComponent));
  if (!file.startsWith(root + path.sep)) { response.writeHead(403).end(); return; }
  try {
    response.setHeader('Content-Type', {'.mjs':'text/javascript', '.png':'image/png'}[path.extname(file)] || 'application/octet-stream');
    response.end(await fs.readFile(file));
  } catch {
    response.writeHead(404).end();
  }
});

async function checkVisibility() {
  const {loadCharacter,drawCharacter}=await import('./renderer/faithful-character.mjs');
  const {sampleShowFrame}=await import('./renderer/golden-show-rig.mjs');
  const {armSurface}=await import('./renderer/arm-skin.mjs');
  const {multiply}=await import('./renderer/skeleton.mjs');
  const rig=await loadCharacter();
  const make=(width,height)=>Object.assign(document.createElement('canvas'),{width,height});
  const ctx=make(1200,1600).getContext('2d');
  ctx.scale(2,2);

  // Tag the two arms and replay the live compositor including clip, transform
  // and opacity. Every non-arm draw contributes its original alpha in black.
  const [x,y,width,height]=[270,640,620,470];
  const source=rig.frameCanvas.getContext('2d');
  const tagged=make(width,height).getContext('2d',{willReadFrequently:true});
  const sections=[0,1].map(()=>make(width,height));
  const sprites=sections.map(()=>[make(width,height),make(width,height)]);
  const revealBatch=make(width,height),revealSprite=make(width,height);
  const rawArmDraw=rig.armRenderer.draw.bind(rig.armRenderer);
  const settings={hairMotion:true,headTracking:false,motionBlur:false};
  const sideOf=surface=>surface.part===rig.parts.armL?0:1;
  let prepared,armBatch,reflection;
  function drawTag(sprite,side,section,reveal){
    const c=sprite.getContext('2d');
    c.globalCompositeOperation='source-over';c.clearRect(0,0,width,height);
    c.drawImage(rawArmDraw([prepared[side]],section,reveal),x,y,width,height,0,0,width,height);
    c.globalCompositeOperation='source-in';c.fillStyle=side===0?'#f00':'#0f0';c.fillRect(0,0,width,height);
  }
  rig.armRenderer.draw=(surfaces,section,reveal)=>{
    if(!surfaces.every(({part})=>part===rig.parts.armL||part===rig.parts.armR)){
      if(!reflection||surfaces.length!==2)return rawArmDraw(surfaces,section,reveal);
      const left=surfaces[0];
      const mirrored={...armSurface(left.part,multiply(reflection,left.upper),multiply(reflection,left.fore)),puff:left.puff};
      return rawArmDraw([left,mirrored],section,reveal);
    }
    const sides=surfaces.map(sideOf);
    let tag=sides.length===2?sections[section]:sprites[section][sides[0]];
    if(reveal?.fraction<1){
      const combined=revealBatch.getContext('2d');
      combined.clearRect(0,0,width,height);
      for(const side of sides){
        drawTag(revealSprite,side,section,reveal);
        combined.drawImage(revealSprite,0,0);
      }
      tag=revealBatch;
    }
    const image=rawArmDraw(sides.map(side=>prepared[side]),section,reveal);
    armBatch={tag,image};
    return image;
  };
  for(const name of ['save','restore','transform','clearRect','clip']){
    const original=source[name].bind(source);
    source[name]=(...args)=>{tagged[name](...args);return original(...args);};
  }
  const setTransform=source.setTransform.bind(source);
  source.setTransform=(a,b,c,d,e,f)=>{
    tagged.setTransform(a,b,c,d,e-x,f-y);
    return setTransform(a,b,c,d,e,f);
  };
  const drawImage=source.drawImage.bind(source);
  source.drawImage=(image,...args)=>{
    const arm=armBatch?.image===image?armBatch:null;
    if(arm)armBatch=null;
    tagged.globalAlpha=source.globalAlpha;
    if(arm){
      tagged.filter='none';
      tagged.drawImage(arm.tag,x,y);
    }else{
      tagged.filter='brightness(0)';
      tagged.drawImage(image,...args);
    }
    return drawImage(image,...args);
  };

  function measure(time,mirror=false){
    const state={pose:'tea',time:time+1.25,actionTime:time,motionTime:time+1.25,head:{x:0,y:0},gaze:{x:0,y:0}};
    const frame=sampleShowFrame(state,settings,rig.parts);
    prepared=frame.surfaces;
    reflection=null;
    if(mirror){
      // Match both the limbs and their sleeve meshes for the symmetry control.
      const left=prepared[0];
      reflection=[-1,0,0,1,frame.arms[0].root[0]+frame.arms[1].root[0],0];
      prepared=[left,armSurface(left.part,multiply(reflection,left.upper),multiply(reflection,left.fore))];
    }
    for(const [section,batch] of sections.entries()){
      const combined=batch.getContext('2d');
      combined.clearRect(0,0,width,height);
      for(const [side,sprite] of sprites[section].entries()){
        drawTag(sprite,side,section);
        combined.drawImage(sprite,0,0);
      }
    }
    drawCharacter(ctx,rig,state,settings);
    const pixels=tagged.getImageData(0,0,width,height).data;
    const visible=[0,0];
    for(let i=0;i<pixels.length;i+=4)for(let side=0;side<2;side++){
      if(pixels[i+side]*pixels[i+3]/255>=32)visible[side]++;
    }
    return visible;
  }

  const fps=60,maximumDrop=[{percent:0},{percent:0}],minimumVisible=[Infinity,Infinity];
  let prior=null;
  for(let frame=0;frame<=17*fps;frame++){
    const time=frame/fps;
    const visible=measure(time);
    for(let side=0;side<2;side++){
      minimumVisible[side]=Math.min(minimumVisible[side],visible[side]);
      if(!prior)continue;
      const percent=100*(prior[side]-visible[side])/prior[side];
      if(percent>maximumDrop[side].percent)maximumDrop[side]={percent,time,before:prior[side],after:visible[side]};
    }
    prior=visible;
  }
  const mirrored=[2.85,3.1,3.5,4.3].map(time=>{
    const arms=measure(time,true);
    return {time,arms,percent:100*Math.abs(arms[0]-arms[1])/Math.max(...arms)};
  });
  return {fps,frames:17*fps+1,minimumVisible,maximumDrop,mirrored};
}

async function cropFrames() {
  const {loadCharacter,drawCharacter}=await import('./renderer/faithful-character.mjs');
  const rig=await loadCharacter();
  const create=(width,height)=>Object.assign(document.createElement('canvas'),{width,height});
  const ctx=create(1200,1600).getContext('2d');
  ctx.scale(2,2);
  const settings={hairMotion:true,headTracking:false,motionBlur:false};
  const headMatrices=[];
  const coffee=[3.5,4,4.25,4.5,5].map(videoTime=>{
    const time=videoTime-1.25;
    const state={pose:'tea',time:videoTime,actionTime:time,motionTime:videoTime,head:{x:0,y:0},gaze:{x:0,y:0}};
    drawCharacter(ctx,rig,state,settings);
    headMatrices.push(rig.lastFrame.headMatrix);
    const crop=create(490,460),c=crop.getContext('2d');
    c.fillStyle='#edf3ef';c.fillRect(0,0,490,460);
    c.drawImage(ctx.canvas,395,675,490,460,0,0,490,460);
    return crop.toDataURL();
  });
  const other=[];
  for(const pose of ['idle','cake'])for(const time of [0,2.25,5.6,7.25]){
    drawCharacter(ctx,rig,{pose,time,actionTime:time,motionTime:time},settings);
    other.push({pose,time,pixels:ctx.canvas.toDataURL()});
  }
  return {coffee,headMatrices,other};
}

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin='http://127.0.0.1:'+server.address().port;
  let browser;
  try {
    browser=await chromium.launch({channel:'msedge',headless:true});
    const page=await browser.newPage({viewport:{width:1200,height:1600}});
    await page.goto(origin+'/current/review.html');
    const result=await page.evaluate(checkVisibility);
    console.log(JSON.stringify(result,null,2));
    assert.ok(result.minimumVisible.every(v=>v>0),'Each arm must stay drawn through the cycle');
    for(const row of result.maximumDrop)assert.ok(row.percent<=10,JSON.stringify(row));
    for(const row of result.mirrored)assert.ok(row.percent<=15,JSON.stringify(row));
    if(roots.before){
      const after=await page.evaluate(cropFrames);
      await page.goto(origin+'/before/review.html');
      const before=await page.evaluate(cropFrames);
      assert.deepEqual(before.headMatrices,after.headMatrices,'Cup animation changed the head matrices');
      const deltas=await page.evaluate(async ({before,after})=>{
        const canvas=Object.assign(document.createElement('canvas'),{width:1200,height:1600});
        const ctx=canvas.getContext('2d',{willReadFrequently:true});
        const pixels=async url=>{
          const image=new Image();image.src=url;await image.decode();
          ctx.clearRect(0,0,1200,1600);ctx.drawImage(image,0,0);
          return ctx.getImageData(0,0,1200,1600).data;
        };
        const result=[];
        for(const [index,frame] of before.entries()){
          const a=await pixels(frame.pixels);
          const b=await pixels(after[index].pixels);
          let alpha=0,channel=0,changed=0;
          for(let i=0;i<a.length;i+=4){
            const rgb=Math.max(Math.abs(a[i]-b[i]),Math.abs(a[i+1]-b[i+1]),Math.abs(a[i+2]-b[i+2]));
            const coverage=Math.abs(a[i+3]-b[i+3]);
            if(rgb||coverage)changed++;
            channel=Math.max(channel,rgb);
            alpha=Math.max(alpha,coverage);
          }
          result.push({pose:frame.pose,time:frame.time,alpha,channel,changed});
        }
        return result;
      },{before:before.other,after:after.other});
      // Separate WebGL contexts can round a handful of edge colors by 1/255.
      for(const row of deltas)assert.ok(row.alpha===0&&row.channel<=1&&row.changed<=8,JSON.stringify(row));
      console.log(JSON.stringify({otherActionFrames: deltas, coffeeHeadMatricesUnchanged:before.headMatrices.length}));
      const montage=await page.evaluate(async ({before,after})=>{
        const canvas=Object.assign(document.createElement('canvas'),{width:1028,height:2514}),ctx=canvas.getContext('2d');
        ctx.fillStyle='#f4f7f5';ctx.fillRect(0,0,canvas.width,canvas.height);
        ctx.fillStyle='#183e35';ctx.font='bold 25px Microsoft YaHei';ctx.fillText('修改前',16,34);ctx.fillText('修改后',522,34);
        const videoTimes=['3.50','4.00','4.25','4.50','5.00'];
        const actionTimes=['2.25','2.75','3.00','3.25','3.75'];
        for(let i=0;i<before.length;i++){
          const y=54+i*488;
          ctx.font='16px Microsoft YaHei';ctx.fillText('录屏 '+videoTimes[i]+' 秒  ·  动作 '+actionTimes[i]+' 秒',16,y+18);
          for(const [column,source] of [before[i],after[i]].entries()){
            const img=new Image();img.src=source;await img.decode();ctx.drawImage(img,16+506*column,y+25);
          }
        }
        return canvas.toDataURL().split(',')[1];
      },{before:before.coffee,after:after.coffee});
      const output=option('--output') || path.join(workspace,'artifacts','meimei-coffee-layer-comparison.png');
      await fs.mkdir(path.dirname(output),{recursive:true});
      await fs.writeFile(output,Buffer.from(montage,'base64'));
    }
  } finally {
    await browser?.close();
    server.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
