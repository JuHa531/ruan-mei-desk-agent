import {paintFaceBones,FACE_BONES} from './golden-face-bones.mjs';
/** Layered seated rig. Drawing, alpha picking and native shapes share these transforms. */
import {anatomicalArm} from './arm-kinematics.mjs';
import {armSurface,createArmSkinRenderer,armHitPoint,skinArmPoint} from './arm-skin.mjs';
import {multiply,transform} from './skeleton.mjs';
import {actionScene,actionClock} from './action-motion.mjs';
import {exposureSamples} from './motion-blur.mjs';
import {SHOW_PROFILE,SHOW_MOUTH,SHOW_CUP_RIM,showAttachment} from './golden-show-motion.mjs';
const W=1090,H=1443,S=.65;
export const SHOW_BONES=Object.freeze([
 ['hips',-1,[563,1050]],['spine',0,[563,854]],['neck',1,[563,790]],['head',2,[563,750]],
 ['upper-arm-left',1,[466,854]],['forearm-left',4,null],['hand-left',5,null],
 ['upper-arm-right',1,[656,854]],['forearm-right',7,null],['hand-right',8,null],
 ['seated-leg-front',0,[638,1120]],['seated-leg-back',0,[590,1110]],
].map(([name,parent,pivot],id)=>Object.freeze({id,name,parent,pivot})));
const make=(w,h)=>Object.assign(document.createElement('canvas'),{width:w,height:h});
const rotation=(p,a)=>{const c=Math.cos(a),s=Math.sin(a);return[c,s,-s,c,p[0]-c*p[0]+s*p[1],p[1]-s*p[0]-c*p[1]];};
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const inverse=(m,x,y)=>{const d=m[0]*m[3]-m[1]*m[2],px=x-m[4],py=y-m[5];return[(m[3]*px-m[2]*py)/d,(-m[1]*px+m[0]*py)/d];};
const spriteMatrix=(src,dst,scale,angle=0)=>{const c=Math.cos(angle)*scale,s=Math.sin(angle)*scale;return[c,s,-s,c,dst[0]-c*src[0]+s*src[1],dst[1]-s*src[0]-c*src[1]];};
function between(p,a,b,length){const sx=p.b[0]-p.a[0],sy=p.b[1]-p.a[1],sl=Math.hypot(sx,sy),dx=b[0]-a[0],dy=b[1]-a[1],dl=Math.hypot(dx,dy)||.001,u=[sx/sl,sy/sl],v=[-u[1],u[0]],q=[dx/dl,dy/dl],n=[-q[1],q[0]],along=dl/sl,across=length/sl;
 const m=[q[0]*along*u[0]+n[0]*across*v[0],q[1]*along*u[0]+n[1]*across*v[0],q[0]*along*u[1]+n[0]*across*v[1],q[1]*along*u[1]+n[1]*across*v[1],0,0];m[4]=a[0]-m[0]*p.a[0]-m[2]*p.a[1];m[5]=a[1]-m[1]*p.a[0]-m[3]*p.a[1];return m;}
function part(image,rect,extra={}){const[x,y,w,h]=rect,c=make(w,h),ctx=c.getContext('2d',{willReadFrequently:true});ctx.drawImage(image,x,y,w,h,0,0,w,h);const rgba=ctx.getImageData(0,0,w,h),rows=[];
 // Reject residual near-transparent matte pixels from the generated PNG.
 for(let i=3;i<rgba.data.length;i+=4)if(rgba.data[i]<40)rgba.data[i]=0;
 ctx.putImageData(rgba,0,0);
 for(let j=0;j<h;j+=8){let lo=w,hi=-1;for(let yy=j;yy<Math.min(j+8,h);yy++)for(let xx=0;xx<w;xx++)if(rgba.data[(yy*w+xx)*4+3]>4){lo=Math.min(lo,xx);hi=Math.max(hi,xx);}if(hi>=lo)rows.push([lo,j,hi-lo+1,Math.min(8,h-j)]);}
 return{image:c,data:rgba.data,rows,...extra};}
export async function loadShowRig(){const image=new Image();image.src=new URL('../assets/character/ruanmei-golden-show-atlas-v1.png',import.meta.url).href;await image.decode();
 const parts={head:part(image,[0,0,520,512]),body:part(image,[540,0,460,512]),
 armL:part(image,[1160,185,85,265],{a:[40,0],elbow:[40,90],b:[40,248],rootEnd:55}),armR:part(image,[1320,185,85,265],{a:[42,0],elbow:[42,90],b:[42,248],rootEnd:55}),
 relaxedL:part(image,[85,565,125,210],{a:[73,30],b:[60,150]}),relaxedR:part(image,[297,565,125,210],{a:[42,30],b:[60,150]}),
 cupHand:part(image,[25,800,180,175],{a:[43,135],b:[110,50]}),support:part(image,[235,825,235,145],{a:[45,90],b:[145,55]}),
 cup:part(image,[650,680,220,150],{pivot:[130,82]}),cake:part(image,[1150,570,260,155],{pivot:[130,100]}),fork:part(image,[1240,740,80,240],{pivot:[40,22]}),bite:part(image,[1225,580,110,90],{pivot:[55,45]})};
 // Separate the two illustrated sleeve caps so they can cover the shoulder
 // attachment without hiding the elbow or the forearm crossing the torso.
 const sleeves=make(460,512),sleeveCtx=sleeves.getContext('2d');
 sleeveCtx.beginPath();
 sleeveCtx.moveTo(126,176);sleeveCtx.bezierCurveTo(132,161,148,130,166,119);
 sleeveCtx.lineTo(187,128);sleeveCtx.lineTo(185,181);
 sleeveCtx.bezierCurveTo(174,194,159,198,148,184);
 sleeveCtx.bezierCurveTo(139,187,132,185,126,176);sleeveCtx.closePath();
 sleeveCtx.moveTo(274,122);sleeveCtx.bezierCurveTo(295,124,315,142,343,175);
 sleeveCtx.bezierCurveTo(340,181,331,187,322,185);
 sleeveCtx.bezierCurveTo(314,198,291,193,277,184);sleeveCtx.closePath();
 sleeveCtx.clip();sleeveCtx.drawImage(parts.body.image,0,0);
 const expressions=new Image();expressions.src=new URL('../assets/character/ruanmei-golden-face-base-v4.png',import.meta.url).href;await expressions.decode();
 const heads=[0,768].map(x=>{const c=make(520,512);c.getContext('2d').drawImage(expressions,x,100,768,768,0,0,512,512);return c;});
 parts.head=part(heads[0],[0,0,520,512]);
 const closedHead=part(heads[1],[0,0,520,512]).image,headBase=parts.head.image,face=make(headBase.width,headBase.height),eyes=[[158,279,112,75],[319,279,105,75]].map(rect=>part(headBase,rect));
 const irisArt=new Image();irisArt.src=new URL('../assets/character/ruanmei-golden-show-eyes-v3.png',import.meta.url).href;await irisArt.decode();const irisHead=make(520,512);irisHead.getContext('2d').drawImage(irisArt,0,100,768,768,0,0,512,512);const irises=[];
 // Preserve the illustrated eyes exactly: only the iris cutout has a moving joint.
 const eyeArt=[[158,279,112,75,222],[319,279,105,75,352]].map(([rx,ry,w,h,cx])=>{
  const original=part(irisHead,[rx,ry,w,h]).image,base=make(w,h),bc=base.getContext('2d'),iris=make(w,h),ic=iris.getContext('2d');
  // The socket follows the illustrated lash, independently of the iris joint.
  const left=cx===222;
  const mask=ctx=>{
   ctx.save();ctx.translate(-rx,-ry);ctx.beginPath();
   ctx.moveTo(left?185:327,304);
   ctx.bezierCurveTo(cx-17,298,cx+12,297,left?250:385,304);
   ctx.bezierCurveTo(left?252:385,326,cx+19,342,cx,341);
   ctx.bezierCurveTo(cx-23,341,left?185:326,325,left?185:327,304);
   ctx.closePath();ctx.restore();
  };
  bc.drawImage(original,0,0);bc.save();mask(bc);bc.clip();
  bc.fillStyle='#fff9f3';bc.fillRect(0,0,w,h);bc.restore();

  // A complete iris extends behind the lid. Its rim, pupil and glints share one transform.
  ic.translate(cx-rx,314-ry);
  ic.beginPath();ic.ellipse(0,0,24,26,0,0,2*Math.PI);ic.fillStyle='#241e29';ic.fill();
  ic.beginPath();ic.ellipse(0,-.4,21.7,24,0,0,2*Math.PI);ic.clip();
  const color=ic.createLinearGradient(0,-22,0,23);
  for(const [stop,tone] of [[0,'#222638'],[.28,'#30394e'],[.45,'#32576f'],[.64,'#498fa5'],[.82,'#86c9ce'],[1,'#dce8bc']])color.addColorStop(stop,tone);
  ic.fillStyle=color;ic.fillRect(-24,-26,48,52);
  ic.fillStyle='#101d32';ic.beginPath();ic.ellipse(-1,-2,6.8,10,0,0,2*Math.PI);ic.fill();
  ic.fillStyle='#bd438c';ic.beginPath();ic.ellipse(-3,-11,3.4,2.8,0,0,2*Math.PI);ic.fill();
  ic.fillStyle='#fffefa';ic.beginPath();ic.ellipse(15,-3,4.5,3.5,-.12,0,2*Math.PI);ic.fill();
  ic.beginPath();ic.arc(-16,1,2.3,0,Math.PI*2);ic.fill();ic.strokeStyle='#e8e7a9';ic.lineWidth=3.8;ic.beginPath();ic.ellipse(-1,2,16,16,0,.24,1.72);ic.stroke();
  const closed=part(heads[1],[rx,ry,w,h]).image;
  return{original,base,iris,mask,closed,x:rx,y:ry,w,h,cx};
 });
 const brows=[[174,251,78,18],[324,251,72,18]].map(rect=>{const im=part(irisHead,rect).image,bc=im.getContext('2d'),d=bc.getImageData(0,0,im.width,im.height);for(let k=0;k<d.data.length;k+=4)if(Math.max(d.data[k],d.data[k+1],d.data[k+2])>135)d.data[k+3]=0;bc.putImageData(d,0,0);return{image:im,x:rect[0],y:rect[1]};});
 // Original silhouette, fringe, ornament and face contour surround the blank feature area.
 const exterior=make(520,512),ec=exterior.getContext('2d');ec.drawImage(irisHead,0,0);ec.globalCompositeOperation='destination-out';for(const [x,y,w,h] of [[158,279,112,75],[319,279,105,75],[174,248,78,24],[324,248,72,24],[276,365,31,15]])ec.clearRect(x,y,w,h);ec.globalCompositeOperation='source-over';

 const armRenderer=createArmSkinRenderer(),frameCanvas=make(W,H);
 const rig={profile:SHOW_PROFILE,sleeves,parts,eyes,face,closedHead,irises,eyeArt,brows,exterior,armRenderer,frameCanvas,lastFrame:null,resolution:1,images:{neutral:headBase},renderer:{mode:'seated-layered-bones',boneCount:SHOW_BONES.length+FACE_BONES.length,eyeTrackingAvailable:true},assetsReady:true};
 rig.mesh=rig.renderer;return rig;
}
/** Exact fixed-length 3D solve in normalized arm units; world scale is uniform. */
function arm(root,grip,side,depth,desired,pole=null){const a=anatomicalArm(root.map(v=>v/S),grip.map(v=>v/S),side,depth/S,desired,pole);for(const n of['root','elbow','wrist','grip','target'])a[n]=a[n].map(v=>v*S);a.upper*=S;a.lower*=S;a.handLength*=S;a.reachError*=S;return a;}
export function sampleShowFrame(state,settings={},parts=null){
 const t=state.motionTime??state.time??0,enabled=settings.hairMotion!==false,amp=enabled?clamp(settings.motionAmplitude??1,0,2):0;
 const neck=rotation([563,790],(settings.headTracking===false||settings.eyeTracking===false?0:clamp(state.head?.x||0,-1,1)*.012));
 const hm=multiply(neck,rotation([563,750],(settings.headTracking===false||settings.eyeTracking===false?0:clamp(state.head?.x||0,-1,1)*.017+clamp(state.head?.y||0,-1,1)*.009)+Math.sin(t*.9)*.002*amp));
 const s=actionScene({...state,characterProfile:SHOW_PROFILE},actionClock(state),settings),scene={...s,left:[...s.left],right:[...s.right]};
 for(const n of['prop','fork','bite'])if(s[n])scene[n]={...s[n]};
 const mouth=transform(hm,...SHOW_MOUTH);
 if(scene.prop?.kind==='cup'&&scene.sip){const rim=showAttachment(scene.prop,SHOW_CUP_RIM),dx=(mouth[0]-rim[0])*scene.sip,dy=(mouth[1]-rim[1])*scene.sip;scene.prop.x+=dx;scene.prop.y+=dy;scene.left[0]+=dx;scene.left[1]+=dy;}
 if(scene.fork){const u=scene.mouthOpen/.3,dx=(mouth[0]-SHOW_MOUTH[0])*u,dy=(mouth[1]-SHOW_MOUTH[1])*u;scene.fork.x+=dx;scene.fork.y+=dy;scene.right[0]+=dx;scene.right[1]+=dy;if(scene.bite){scene.bite.x+=dx;scene.bite.y+=dy;}}
 const roots=[[466,854],[656,854]],arms=roots.map((r,i)=>{const target=i?scene.right:scene.left;return arm(r,target,i?'R':'L',60,Math.atan2(target[1]-r[1],target[0]-r[0]),scene.fork?[i?.85:-.85,1,.15]:null);});
 const layers=[{name:'body',m:[1.36,0,0,1.36,248,650],part:'body'},{name:'head',m:multiply(hm,[1.8,0,0,1.8,50,25]),part:'head'}],surfaces=[];
 if(parts){for(let i=0;i<2;i++){const a=arms[i],p=parts[i?'armR':'armL'];surfaces.push(armSurface(p,between({...p,b:p.elbow},a.root,a.elbow,a.upper*.60),between({...p,a:p.elbow},a.elbow,a.wrist,a.lower*1.44)));}
 for(const n of['prop','fork','bite'])if(scene[n]?.opacity>.001){const p=scene[n],name=p.kind,sp=parts[name],scale={cup:.44,cake:.62,fork:.32,bite:.23}[name];layers.push({name,m:spriteMatrix(sp.pivot,[p.x,p.y],scale,p.angle),part:'prop',opacity:p.opacity});}
 for(let i=0;i<2;i++){const side=i?'right':'left',a=arms[i],weights=scene[side+'Grips']||{[scene[side+'Kind']]:1};for(const[k,weight]of Object.entries(weights)){if(weight<.001)continue;const name=k==='cup'?'cupHand':k,sp=parts[name];layers.push({name,m:between(sp,a.wrist,a.grip,a.handLength*1.9),part:'hand',opacity:weight});}}
 }
 const joints=SHOW_BONES.map(b=>b.pivot),joints3D=joints.map(p=>p?[...p,0]:null);
 joints3D[2]=[...transform(neck,563,790),0];joints3D[3]=[...transform(hm,563,750),0];
 for(let i=0;i<2;i++)for(let j=0;j<3;j++)joints3D[4+i*3+j]=arms[i][['root','elbow','wrist'][j]];
 return{scene,arms,layers,surfaces,headMatrix:hm,mouth,neckMatrix:neck,bones:SHOW_BONES,joints:joints3D};
}
function drawFace(rig,state,settings){
 const c=rig.face.getContext('2d');c.clearRect(0,0,520,512);c.drawImage(rig.parts.head.image,0,0);
 if(!rig.faceHair){const hair=make(520,512),hc=hair.getContext('2d');hc.drawImage(rig.parts.head.image,0,0);const d=hc.getImageData(0,0,520,512);for(let y=0;y<512;y++)for(let x=0;x<520;x++){const k=(y*520+x)*4,r=d.data[k],g=d.data[k+1],b=d.data[k+2];if(x<140||x>430||y<230||y>380||Math.max(r,g,b)>135||Math.max(r,g,b)-Math.min(r,g,b)>48)d.data[k+3]=0;}hc.putImageData(d,0,0);rig.faceHair=hair;}
 rig.faceJoints=paintFaceBones(c,state,settings,rig.lastFrame?.scene||{},rig);c.drawImage(rig.exterior,0,0);
 if(state.glasses){c.strokeStyle='#af9664';c.lineWidth=3;for(const x of[218,363]){c.beginPath();c.ellipse(x,316,45,33,0,0,Math.PI*2);c.stroke();}c.beginPath();c.moveTo(263,310);c.lineTo(318,310);c.stroke();}
 return rig.face;
}function drawShowFrame(ctx,rig,state,settings={},layout={x:38,y:68,scale:.48}){
 const f=sampleShowFrame(state,settings,rig.parts);rig.lastFrame=f;
 const tr=ctx.getTransform(),resolution=clamp(Math.ceil(Math.hypot(tr.a,tr.b)*layout.scale*1.5*8)/8,.375,1);
 if(rig.resolution!==resolution){rig.resolution=resolution;rig.frameCanvas.width=Math.round(W*resolution);rig.frameCanvas.height=Math.round(H*resolution);rig.armRenderer.setResolution(resolution);}
 const c=rig.frameCanvas.getContext('2d');c.setTransform(resolution,0,0,resolution,0,0);c.clearRect(0,0,W,H);
 const draw=l=>{c.save();c.transform(...l.m);c.globalAlpha=l.opacity??1;c.drawImage(l.name==='head'?drawFace(rig,state,settings):rig.parts[l.name].image,0,0);c.restore();};
 draw(f.layers[0]);c.drawImage(rig.armRenderer.draw(f.surfaces,0),0,0,W,H);
 c.save();c.transform(...f.layers[0].m);c.drawImage(rig.sleeves,0,0);c.restore();draw(f.layers[1]);c.drawImage(rig.armRenderer.draw(f.surfaces,1),0,0,W,H);
 for(const l of f.layers.slice(2))draw(l);
 if(state.cat){c.save();c.transform(...f.headMatrix);c.fillStyle='#514853';c.strokeStyle='#302932';c.lineWidth=8;for(const[x,sign]of[[245,-1],[775,1]]){c.beginPath();c.moveTo(x-65,180);c.lineTo(x+sign*40,65);c.lineTo(x+65,180);c.closePath();c.fill();c.stroke();}c.restore();}
 if(settings.skeletonPreview){c.strokeStyle='#3adecb';c.fillStyle='#fff5b1';c.lineWidth=3;const chains=[[[563,1050],[563,854],[563,790],transform(f.headMatrix,563,750)],...f.arms.map(a=>[a.root,a.elbow,a.wrist,a.grip])];for(const chain of chains){c.beginPath();chain.forEach((p,i)=>i?c.lineTo(...p.slice(0,2)):c.moveTo(...p.slice(0,2)));c.stroke();for(const p of chain){c.beginPath();c.arc(p[0],p[1],5,0,Math.PI*2);c.fill();}}}
 ctx.clearRect(0,0,600,800);ctx.save();ctx.translate(layout.x,layout.y);ctx.scale(layout.scale,layout.scale);ctx.drawImage(rig.frameCanvas,0,0,W,H);ctx.restore();
}
export function drawShow(ctx,rig,state,settings={},layout={x:38,y:68,scale:.48}){
 const current={...state,gaze:state.gaze||{x:0,y:0},blink:state.blink||0},scene=sampleShowFrame(current,settings).scene;
 const movement=rig.previousScene?Math.max(...['left','right'].map(k=>Math.hypot(...scene[k].map((v,i)=>v-rig.previousScene[k][i])))):0;
 const blinkSwitch=false;
 const samples=blinkSwitch?[{state:current,weight:1,x:0,y:0}]:exposureSamples(rig.previousFrame,current,settings,{pixels:movement,scale:layout.scale});
 if(samples.length===1)drawShowFrame(ctx,rig,current,settings,layout);
 else{
  const transform=ctx.getTransform(),density=Math.max(1,Math.hypot(transform.a,transform.b));
  const width=Math.ceil(600*density),height=Math.ceil(800*density);
  if(rig.exposure?.width!==width||rig.exposure.height!==height){rig.exposure=make(width,height);rig.sample=make(width,height);}
  const ec=rig.exposure.getContext('2d'),sc=rig.sample.getContext('2d');ec.clearRect(0,0,width,height);ec.globalCompositeOperation='lighter';
  sc.setTransform(width/600,0,0,height/800,0,0);
  for(const s of samples){drawShowFrame(sc,rig,s.state,settings,layout);ec.globalAlpha=s.weight;ec.drawImage(rig.sample,s.x*layout.scale*density,s.y*layout.scale*density);}
  ec.globalAlpha=1;ec.globalCompositeOperation='source-over';ctx.clearRect(0,0,600,800);ctx.drawImage(rig.exposure,0,0,600,800);
 }
 rig.previousFrame={...current,gaze:{...current.gaze},head:{...current.head},facial:current.facial?.slice()};rig.previousScene=scene;
}
export function pickShow(rig,x,y){const f=rig.lastFrame;if(!f)return null;for(const l of [...f.layers.slice(2).reverse(),{armPass:true},...f.layers.slice(0,2).reverse()]){if(l.armPass){for(const surface of f.surfaces){const hit=armHitPoint(surface,x,y);if(hit)return hit;}continue;}if((l.opacity??1)<.05)continue;const p=rig.parts[l.name],[sx,sy]=inverse(l.m,x,y).map(Math.floor);if(sx<0||sy<0||sx>=p.image.width||sy>=p.image.height)continue;if(p.data[(sy*p.image.width+sx)*4+3]<32)continue;if(l.name==='head')return sy>260&&sy<405?'face':'head';if(l.name==='body')return sy>255?'legs':'body';return l.part;}for(const s of f.surfaces){const hit=armHitPoint(s,x,y);if(hit)return hit;}return null;}
function rectangle(m,r,pad=4){const[x,y,w,h]=r,p=[[x,y],[x+w,y],[x+w,y+h],[x,y+h]].map(v=>transform(m,...v)),xs=p.map(v=>v[0]),ys=p.map(v=>v[1]),lo=Math.min(...xs)-pad,top=Math.min(...ys)-pad;return{x:lo,y:top,width:Math.max(...xs)-lo+pad,height:Math.max(...ys)-top+pad};}
export function showRectangles(rig,state,settings,layout){const rects=[];for(const dt of[0,.08,.16]){const f=sampleShowFrame({...state,actionTime:actionClock(state)+dt,motionTime:(state.motionTime??state.time??0)+dt},settings,rig.parts);
 for(const l of f.layers){if((l.opacity??1)<.001)continue;for(const row of rig.parts[l.name].rows)rects.push(rectangle(l.m,row,8));}
 for(const s of f.surfaces)for(const row of s.part.rows){const[x,y,w,h]=row,p=[[x,y],[x+w,y],[x,y+h],[x+w,y+h]].map(v=>skinArmPoint(s,...v)),xs=p.map(v=>v[0]),ys=p.map(v=>v[1]);rects.push({x:Math.min(...xs)-8,y:Math.min(...ys)-8,width:Math.max(...xs)-Math.min(...xs)+16,height:Math.max(...ys)-Math.min(...ys)+16});}}
 if(state.cat)rects.push({x:125,y:40,width:760,height:170});
 if(settings.skeletonPreview)rects.push({x:420,y:720,width:280,height:350});
 return rects.map(r=>({x:r.x*layout.scale+layout.x,y:r.y*layout.scale+layout.y,width:r.width*layout.scale,height:r.height*layout.scale}));}
