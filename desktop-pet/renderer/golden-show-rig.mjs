import {paintFaceBones,FACE_BONES} from './golden-face-bones.mjs';
/** Layered seated rig. Drawing, alpha picking and native shapes share these transforms. */
import {armSurface,createArmSkinRenderer,armHitPoint,skinArmPoint} from './arm-skin.mjs';
import {multiply,transform} from './skeleton.mjs';
import {actionScene,actionClock} from './action-motion.mjs';
import {exposureSamples} from './motion-blur.mjs';
import {SHOW_PROFILE,SHOW_MOUTH,showHeadPose} from './golden-show-motion.mjs';
import {COFFEE_POSE} from './coffee-pose-config.mjs';
import {sampleSeatedArms} from './coffee-motion.mjs';
const W=1090,H=1443;
export const SHOW_BONES=Object.freeze([
 ['hips',-1,[563,1050]],['spine',0,[563,854]],['neck',1,[563,790]],['head',2,[563,750]],
 ['upper-arm-left',1,[471,879]],['forearm-left',4,null],['hand-left',5,null],
 ['upper-arm-right',1,[657,879]],['forearm-right',7,null],['hand-right',8,null],
 ['seated-leg-front',0,[638,1120]],['seated-leg-back',0,[590,1110]],
].map(([name,parent,pivot],id)=>Object.freeze({id,name,parent,pivot})));
const coffeeBones=SHOW_BONES.map(bone=>bone.id===4||bone.id===7
 ? {...bone,pivot:COFFEE_POSE.shoulders[bone.id===4?0:1]} : bone);
const make=(w,h)=>Object.assign(document.createElement('canvas'),{width:w,height:h});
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
// Paint in sleeve-local coordinates so the hair and raised forearms keep
// their usual occlusion. Positive local X points inward on both shoulders.
function paintSleeveOrnaments(ctx,leftSleeve,includeTails,tailsOnly=false){
 for(const [x,y,side,angle] of [[143,159,1,.025],[322,159,-1,-.025]]){
  ctx.save();ctx.translate(x,y);ctx.scale(side,1);ctx.rotate(angle);
  const patch=(path,fill,ink,width=1.4)=>{
   const shape=new Path2D(path);ctx.fillStyle=fill;ctx.fill(shape);
   if(ink){ctx.strokeStyle=ink;ctx.lineWidth=width;ctx.lineJoin='round';ctx.stroke(shape);}
  };
  // The hanging ribbon emerges behind the left cuff. Subtract the cuff
  // silhouette in body coordinates before painting either tail.
  if(includeTails){
   ctx.save();
   if(side===1){
    const local=ctx.getTransform();
    ctx.resetTransform();
    const outside=new Path2D();outside.rect(0,0,460,512);outside.addPath(leftSleeve);
    ctx.clip(outside,'evenodd');ctx.setTransform(local);
   }
   const silk=ctx.createLinearGradient(0,3,0,55);
   silk.addColorStop(0,'#328598');silk.addColorStop(.40,'#76abb9');
   silk.addColorStop(.72,'#c19eb1');silk.addColorStop(1,'#f087a2');
   patch('M -4 2 Q -8 15 -17 32 L -24 45 L -15 50 Q -8 30 2 7 Z',silk,'#423541',2.1);
   patch('M -1 2 Q -4 17 -12 34 L -19 53 L -8 57 Q -5 41 -1 29 Q 3 16 5 6 Z',silk,'#433542',2.2);
   patch('M -17 50 L -9 54 L -8 51 L -16 47 Z','#f4a4b6');
   ctx.restore();
  }
  if(tailsOnly){ctx.restore();continue;}
  patch('M 0 9 C 8 5 17 11 16 16 C 15 20 10 20 7 17 Q 12 18 12 15 C 10 11 5 12 3 15 Q -1 20 -9 20 Q -3 17 0 9 Z','#ddcbbf');
  patch('M -1 -3 C -8 -10 -16 -2 -13 5 C -11 12 -2 10 2 4 Z','#347b8a','#223d49',2.4);
  patch('M -4 3 C -7 -4 0 -11 7 -9 C 14 -7 13 0 9 5 C 5 10 -2 10 -4 3 Z','#348da0','#223d49',2.4);
  patch('M 0 1 Q -1 -5 5 -6 Q 8 -6 7 -3 Q 2 -4 2 2 Z','#79bac2');
  ctx.restore();
 }
}
export async function loadShowRig(){const image=new Image();image.src=new URL('../assets/character/ruanmei-golden-show-atlas-v1.png',import.meta.url).href;await image.decode();
 const parts={head:part(image,[0,0,520,512]),body:part(image,[540,0,460,512]),
 armL:part(image,[1160,185,85,265],{a:[40,0],elbow:[40,90],b:[40,248],rootEnd:90,elbowBlend:.28}),armR:part(image,[1320,185,85,265],{a:[42,0],elbow:[42,90],b:[42,248],rootEnd:90,elbowBlend:.28}),
 relaxedL:part(image,[85,565,125,210],{a:[73,30],b:[60,150]}),relaxedR:part(image,[297,565,125,210],{a:[42,30],b:[60,150]}),
 cupHand:part(image,[25,800,180,175],{a:[43,135],b:[110,50]}),support:part(image,[235,825,235,145],{a:[45,90],b:[145,55]}),
 cup:part(image,[650,680,220,150],{pivot:[130,82]}),cake:part(image,[1150,570,260,155],{pivot:[130,100]}),fork:part(image,[1240,740,80,240],{pivot:[40,22]}),bite:part(image,[1225,580,110,90],{pivot:[55,45]})};
 // The utensil is in the character's left hand (screen right), knuckles outward.
 const forkArt=new Image();
 forkArt.src=new URL('../assets/character/ruanmei-fork-left-dorsal-v3.png',import.meta.url).href;
 await forkArt.decode();
 const gripCanvas=make(384,256);
 gripCanvas.getContext('2d').drawImage(forkArt,0,0,384,256);
 parts.forkGrip=part(gripCanvas,[0,0,384,256],{a:[289.5,158.75],b:[108.75,85.5]});
 const palm=parts.support,mirror=make(palm.image.width,palm.image.height),mc=mirror.getContext('2d');
 mc.translate(mirror.width,0);mc.scale(-1,1);mc.drawImage(palm.image,0,0);
 parts.supportR=part(mirror,[0,0,mirror.width,mirror.height],{a:[mirror.width-palm.a[0],palm.a[1]],b:[mirror.width-palm.b[0],palm.b[1]]});
 // The left tile restores the fixed seat behind the shoes. The right tile
 // contains only the lower legs, in the same local pixel coordinates.
 const seated=new Image();
 seated.src=new URL('../assets/character/ruanmei-seated-lower-legs.png',import.meta.url).href;
 await seated.decode();
 const bodyCanvas=parts.body.image,bodyCtx=bodyCanvas.getContext('2d');
 bodyCtx.clearRect(220,365,120,115);
 bodyCtx.drawImage(seated,0,0,120,115,220,365,120,115);
 parts.body=part(bodyCanvas,[0,0,460,512]);
 parts.legs=part(seated,[120,0,120,115]);
 // Separate the two illustrated sleeve caps so they can cover the shoulder
 // attachment without hiding the elbow or the forearm crossing the torso.
 const sleeves=make(460,512),sleeveCtx=sleeves.getContext('2d');
 sleeveCtx.save();sleeveCtx.beginPath();
 const leftSleeve=new Path2D('M124 176 Q142 150 157 124 L178 112 L178 168 Q180 186 198 201 Q185 204 173 196 Q164 197 157 182 Q140 191 124 177 Z');
 const sleeveCaps=new Path2D(leftSleeve);
 sleeveCaps.addPath(new Path2D('M278 120 L300 110 Q316 144 345 175 Q338 187 319 184 Q315 194 306 196 L297 201 L284 197 L272 183 L272 138 Z'));
 sleeveCtx.clip(sleeveCaps);sleeveCtx.drawImage(parts.body.image,0,0);sleeveCtx.restore();
 paintSleeveOrnaments(sleeveCtx,leftSleeve,false);
 const undecoratedBody=parts.body.image;
 paintSleeveOrnaments(bodyCtx,leftSleeve,true);
 parts.body=part(bodyCanvas,[0,0,460,512]);
 const coffeeCaps=[
  new Path2D('M124 176 Q138 161 149 139 Q158 112 180 98 Q183 106 179 121 Q177 144 177 163 Q178 183 198 201 Q185 204 173 196 Q164 197 157 182 Q140 191 124 177 Z'),
  new Path2D('M277 98 Q291 106 302 125 Q321 158 345 175 Q339 186 320 184 Q317 192 307 198 Q300 201 289 198 Q299 191 305 180 Q314 167 309 153 Q304 134 294 121 Q283 111 277 98 Z'),
 ];
 const coffeeBody=make(460,512),coffeeBodyCtx=coffeeBody.getContext('2d');
 coffeeBodyCtx.drawImage(undecoratedBody,0,0);
 const coffeeCapsCombined=new Path2D();coffeeCaps.forEach(path=>coffeeCapsCombined.addPath(path));
 coffeeBodyCtx.save();
 coffeeBodyCtx.globalCompositeOperation='source-atop';
 coffeeBodyCtx.fillStyle='#433d4b';
 coffeeBodyCtx.strokeStyle='#433d4b';coffeeBodyCtx.lineWidth=2;coffeeBodyCtx.lineJoin='round';
 coffeeBodyCtx.fill(coffeeCapsCombined);coffeeBodyCtx.stroke(coffeeCapsCombined);
 coffeeBodyCtx.restore();
 const coffeeSleeves=coffeeCaps.map((path,i)=>{
  const half=make(460,512),cc=half.getContext('2d');
  const x=i*230;
  cc.save();cc.clip(path);cc.drawImage(undecoratedBody,0,0);cc.restore();
  cc.save();cc.beginPath();cc.rect(x,0,230,512);cc.clip();
  paintSleeveOrnaments(cc,leftSleeve,false);cc.restore();
  return half;
 });
 const sleeveCrops=[[111,91,104,134],[258,91,104,134]];
 parts.coffeeSleeves=coffeeSleeves.map((image,i)=>{
  const crop=sleeveCrops[i], px=crop[0],py=crop[1];
  const cloth=COFFEE_POSE.sleeves[i];
  const a=[cloth.anchor[0]-px,cloth.anchor[1]-py];
  const b=[cloth.cuff[0]-px,cloth.cuff[1]-py];
  const elbow=a.map((n,axis)=>(n+b[axis])/2);
  const ornament=[cloth.ornament[0]-px,cloth.ornament[1]-py];
  const mesh=part(image,crop,{a,b,elbow,ornament,elbowBlend:1,puff:cloth});
  const dx=b[0]-a[0],dy=b[1]-a[1],span=dx*dx+dy*dy;
  let hemRatio=1;
  for(let y=0;y<mesh.image.height;y++){
   for(let x=0;x<mesh.image.width;x++){
    if(mesh.data[(y*mesh.image.width+x)*4+3]<120)continue;
    hemRatio=Math.max(hemRatio,((x+.5-a[0])*dx+(y+.5-a[1])*dy)/span);
   }
  }
  return {...mesh,hemRatio};
 });
 const ribbonImage=make(460,512);
 paintSleeveOrnaments(ribbonImage.getContext('2d'),new Path2D(),true,true);
 const ribbonBoxes=[[115,154,42,67],[309,154,42,67]];
 parts.coffeeRibbons=ribbonBoxes.map((box,i)=>{
  const p=COFFEE_POSE.sleeves[i].ornament;
  return part(ribbonImage,box,{anchor:[p[0]-box[0],p[1]-box[1]]});
 });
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
 const rig={profile:SHOW_PROFILE,sleeveCaps,sleeves,coffeeBody,parts,eyes,face,closedHead,irises,eyeArt,brows,exterior,armRenderer,frameCanvas,lastFrame:null,resolution:1,images:{neutral:headBase},renderer:{mode:'seated-layered-bones',boneCount:SHOW_BONES.length+FACE_BONES.length,eyeTrackingAvailable:true},assetsReady:true};
 rig.mesh=rig.renderer;return rig;
}
/** Exact fixed-length 3D solve in normalized arm units; world scale is uniform. */
export function sampleShowFrame(state,settings={},parts=null){
 const t=state.motionTime??state.time??0,enabled=settings.hairMotion!==false,amp=enabled?clamp(settings.motionAmplitude??1,0,2):0;
 const scene = actionScene({...state, characterProfile:SHOW_PROFILE}, actionClock(state), settings);
 const coffeeWeight=scene.coffeeWeight||0;
 const forkWeight = scene.forkWeight || 0;
 const cupLift = clamp(scene.sip || 0, 0, 1);
 const {neck, head:hm} = showHeadPose(state, settings, cupLift);
 const mouth = transform(hm, ...SHOW_MOUTH);
 const arms=sampleSeatedArms(scene);
 const strength=clamp(settings.motionAmplitude??1,0,2);
 const swing=(.45+.55*Math.pow(Math.sin(t*.21),2))*Math.sin(t*1.48);
 const legShear=strength*.075*swing;
 const hairShift=amp*(3.8*Math.sin(t*1.05)+1.7*Math.sin(t*1.68));
 const layers=[{name:'body',m:[1.36,0,0,1.36,248,650],part:'body'},{start:420,shift:hairShift,name:'head',m:multiply(hm,[1.8,0,0,1.8,50,25]),part:'head'}],surfaces=[];
 // A knee-anchored shear keeps the top edge attached throughout the swing.
 const legs={name:'legs',part:'legs',m:multiply(layers[0].m,[1,0,legShear,1,220,365])};
 if(parts){for(let i=0;i<2;i++){const a=arms[i],p=parts[i?'armR':'armL'];surfaces.push(armSurface(p,between({...p,b:p.elbow},a.root,a.elbow,a.upper*(.64 - .07*forkWeight)),between({...p,a:p.elbow},a.elbow,a.wrist,a.lower*(1.16 - .12*forkWeight))));}
 for(const n of['prop','fork','bite'])if(scene[n]?.opacity>.001){const p=scene[n],name=p.kind,sp=parts[name],scale={cup:.44,cake:.62,fork:.32,bite:.23}[name];layers.push({name,m:spriteMatrix(sp.pivot,[p.x,p.y],scale,p.angle),part:'prop',opacity:p.opacity});}
 for(let i=0;i<2;i++){const side=i?'right':'left',a=arms[i],weights=scene[side+'Grips']||{[scene[side+'Kind']]:1};for(const[k,weight]of Object.entries(weights)){if(weight<.001)continue;const name=k==='cup'?'cupHand':i&&k==='support'?'supportR':k,sp=parts[name];layers.push({name,m:between(sp,a.wrist,a.grip,a.handLength*1.24),part:'hand',opacity:weight});}}
 }
 const palmIndex=layers.findIndex(l=>l.name==='supportR'||l.name==='support'),cupIndex=layers.findIndex(l=>l.name==='cup'||l.name==='cake');
 if (scene.prop?.kind === 'cup' && cupIndex >= 0) {
  layers.push(...layers.splice(cupIndex, 1));
 } else if (palmIndex > cupIndex && cupIndex >= 0) {
  layers.splice(cupIndex, 0, layers.splice(palmIndex, 1)[0]);
 }
 const bones=coffeeWeight===1?coffeeBones:coffeeWeight>0?coffeeBones.map(bone=>
  bone.id===4||bone.id===7?{...bone,pivot:arms[bone.id===4?0:1].root.slice(0,2)}:bone):SHOW_BONES;
 const joints=bones.map(b=>b.pivot),joints3D=joints.map(p=>p?[...p,0]:null);
 joints3D[2]=[...transform(neck,563,790),0];joints3D[3]=[...transform(hm,563,750),0];
 for(let i=0;i<2;i++)for(let j=0;j<3;j++)joints3D[4+i*3+j]=arms[i][['root','elbow','wrist'][j]];
 const sleeveSurfaces=coffeeWeight>0&&parts?parts.coffeeSleeves.map((part,i)=>{
  const {root,elbow}=arms[i];
  const dx=elbow[0]-root[0],dy=elbow[1]-root[1],projected=Math.hypot(dx,dy);
  const exposure=Math.min(COFFEE_POSE.sleeveExposurePx[i],projected*COFFEE_POSE.sleeveExposureMaxFraction);
  const stop=(1-exposure/(projected||1))/part.hemRatio;
  const cuff=[root[0]+dx*stop,root[1]+dy*stop];
  const sourceLength=Math.hypot(part.b[0]-part.a[0],part.b[1]-part.a[1]);
  const fabric=between(part,root,cuff,sourceLength*part.puff.acrossScale);
  const lift=clamp(scene.sip??0,0,1);
  return {...armSurface(part,fabric,fabric),puff:.45+.55*lift,cuff,exposure};
 }):[];
 const ribbons=sleeveSurfaces.map((sleeve,i)=>{
  const part=parts.coffeeRibbons[i],point=skinArmPoint(sleeve,...sleeve.part.ornament);
  return {part,m:spriteMatrix(part.anchor,point,1.32,(i?-1:1)*.12*cupLift)};
 });
 const lip=transform(hm,50+291*1.8,25+371*1.8);
 return{scene,arms,layers,legs,surfaces,headMatrix:hm,mouth,lip,neckMatrix:neck,bones,joints:joints3D,
  coffeeWeight,sleeveSurfaces,ribbons};
}
// Bend the hanging ends progressively, keeping the upper attachment fixed.
function rowShift(layer,y,height){
 const u=clamp((y-layer.start)/(height-layer.start),0,1);
 return Math.round(layer.shift*u*u);
}
function swaySprite(rig,layer,image){
 if(!layer.shift||Math.abs(layer.shift)<.5)return image;
 rig.swayCanvases??={};
 const canvas=rig.swayCanvases[layer.name]??=make(image.width+48,image.height);
 const ctx=canvas.getContext('2d');
 ctx.clearRect(0,0,canvas.width,canvas.height);
 let first=0,offset=0;
 for(let y=layer.start;y<=image.height;y++){
  const next=rowShift(layer,y,image.height);
  if(next===offset&&y<image.height)continue;
  ctx.drawImage(image,0,first,image.width,y-first,24+offset,first,image.width,y-first);
  first=y;offset=next;
 }
 return canvas;
}
function drawCatEars(ctx,headMatrix){
 ctx.save();
 ctx.transform(...headMatrix);
 for(const [rootX,rootY,side,tilt,size] of [[310,198,1,-.035,1],[720,212,-1,.045,1.10]]){
  ctx.save();
  ctx.translate(rootX,rootY);
  ctx.scale(side*size,size);
  ctx.rotate(tilt);
  function patch(path,color,outline=false){
   const shape=new Path2D(path);
   ctx.fillStyle=color;
   ctx.fill(shape);
   if(outline){ctx.strokeStyle='#302329';ctx.lineWidth=4.5;ctx.lineJoin='round';ctx.stroke(shape);}
  }
  const coat=ctx.createLinearGradient(-55,-150,30,0);
  coat.addColorStop(0,'#756779');coat.addColorStop(.46,'#554956');coat.addColorStop(1,'#39303f');
  patch('M -85 24 Q -93 4 -96 -19 Q -91 -16 -87 -16 Q -97 -34 -96 -49 Q -91 -44 -86 -42 Q -94 -61 -91 -76 Q -86 -69 -83 -67 Q -84 -93 -74 -123 C -69 -143 -57 -151 -42 -143 Q -8 -129 20 -99 Q 17 -105 16 -111 Q 35 -99 47 -78 Q 46 -85 45 -89 Q 67 -73 88 -33 Q 36 8 -85 24 Z',coat,true);
  patch('M -75 -104 Q -84 -86 -80 -64 Q -75 -69 -72 -75 Q -78 -53 -74 -41 Q -82 -47 -85 -57 Q -84 -43 -78 -34 Q -89 -40 -90 -50 Q -89 -70 -85 -86 Q -80 -100 -75 -104 Z','#6e606e');
  patch('M -62 -123 Q -69 -89 -63 -40 Q -62 -96 -55 -121 Q -51 -134 -41 -130 Q -24 -123 -12 -110 Q -30 -132 -44 -138 Q -58 -143 -62 -123 Z','#91808c');
  patch('M -51 -125 Q -42 -133 -29 -121 Q 4 -92 45 -36 Q 4 -12 -52 -4 Q -60 -73 -54 -111 Q -53 -120 -51 -125 Z','#453441');
  const inner=ctx.createLinearGradient(-38,-115,-5,-12);
  inner.addColorStop(0,'#ad7e88');inner.addColorStop(.62,'#dca9a7');inner.addColorStop(1,'#947583');
  patch('M -49 -110 Q -47 -121 -37 -116 Q -12 -101 36 -38 Q -2 -18 -48 -12 Q -55 -65 -49 -110 Z',inner);
  patch('M -54 -6 Q -61 -41 -55 -72 Q -51 -58 -46 -54 Q -40 -48 -34 -37 Q -41 -68 -32 -83 Q -23 -60 -17 -43 Q -12 -52 -9 -59 Q -4 -48 -3 -37 Q 8 -42 16 -42 Q 9 -29 3 -22 L 22 -25 Q 8 -10 -12 -5 Z','#f0d6cb');
  ctx.restore();
 }
 ctx.restore();
}
function drawFace(rig,state,settings){
 const c=rig.face.getContext('2d');c.clearRect(0,0,520,512);c.drawImage(rig.parts.head.image,0,0);
 if(!rig.faceHair){const hair=make(520,512),hc=hair.getContext('2d');hc.drawImage(rig.parts.head.image,0,0);const d=hc.getImageData(0,0,520,512);for(let y=0;y<512;y++)for(let x=0;x<520;x++){const k=(y*520+x)*4,r=d.data[k],g=d.data[k+1],b=d.data[k+2];if(x<140||x>430||y<230||y>380||Math.max(r,g,b)>135||Math.max(r,g,b)-Math.min(r,g,b)>48)d.data[k+3]=0;}hc.putImageData(d,0,0);rig.faceHair=hair;}
 const scene=rig.lastFrame?.scene||{};
 rig.faceJoints=paintFaceBones(c,{...state,blink:Math.max(state.blink||0,scene.sipBlink||0)},settings,scene,rig);c.drawImage(rig.exterior,0,0);
 if(state.glasses){c.strokeStyle='#af9664';c.lineWidth=3;for(const x of[218,363]){c.beginPath();c.ellipse(x,316,45,33,0,0,Math.PI*2);c.stroke();}c.beginPath();c.moveTo(263,310);c.lineTo(318,310);c.stroke();}
 return rig.face;
}function drawShowFrame(ctx,rig,state,settings={},layout={x:38,y:68,scale:.48}){
 const f=sampleShowFrame(state,settings,rig.parts);rig.lastFrame=f;
 const tr=ctx.getTransform(),resolution=clamp(Math.ceil(Math.hypot(tr.a,tr.b)*layout.scale*1.5*8)/8,.375,1);
 if(rig.resolution!==resolution){rig.resolution=resolution;rig.frameCanvas.width=Math.round(W*resolution);rig.frameCanvas.height=Math.round(H*resolution);rig.armRenderer.setResolution(resolution);}
 const c=rig.frameCanvas.getContext('2d');c.setTransform(resolution,0,0,resolution,0,0);c.clearRect(0,0,W,H);
 const draw=l=>{c.save();c.transform(...l.m);c.globalAlpha=l.opacity??1;const source=l.name==='head'?drawFace(rig,state,settings):rig.parts[l.name].image;const sprite=swaySprite(rig,l,source);c.drawImage(sprite,sprite===source?0:-24,0);c.restore();};
 const coffee=f.coffeeWeight;
 if(coffee<1)draw(f.layers[0]);
 if(coffee>0){
  c.save();c.globalAlpha=coffee;c.transform(...f.layers[0].m);c.drawImage(rig.coffeeBody,0,0);c.restore();
 }
 draw(f.legs);
 const anchorFeather=coffee>0?{...COFFEE_POSE.armRootFeather,
  fraction:1-(1-COFFEE_POSE.armRootFeather.fraction)*coffee}:undefined;
 c.drawImage(rig.armRenderer.draw(f.surfaces,0,anchorFeather),0,0,W,H);
 if(coffee<1){
  c.save();c.globalAlpha=1-coffee;c.transform(...f.layers[0].m);c.drawImage(rig.sleeves,0,0);c.restore();
 }
 if(coffee>0){
  c.save();c.globalAlpha=coffee;
  for(const {part,m} of f.ribbons){
   c.save();c.transform(...m);c.drawImage(part.image,0,0);c.restore();
  }
  c.drawImage(rig.armRenderer.draw(f.sleeveSurfaces),0,0,W,H);
  c.restore();
 }
 if(state.cat)drawCatEars(c,f.headMatrix);draw(f.layers[1]);
 if (coffee<1) {
  // The original sleeve/side-lock layering for the other actions.
  for(const [index,a] of f.arms.entries()){
   const lift=clamp((a.root[1]-a.elbow[1])/28,0,1)*(1-coffee);
   if(!lift)continue;
   c.save();
   const exposed=new Path2D();exposed.rect(0,0,W,H);
   exposed.addPath(rig.sleeveCaps,new DOMMatrix(f.layers[0].m));
   c.clip(exposed,'evenodd');c.globalAlpha=lift;
   c.drawImage(rig.armRenderer.draw([f.surfaces[index]],0),0,0,W,H);
   c.restore();
  }
 }
 c.drawImage(rig.armRenderer.draw(f.surfaces,1),0,0,W,H);
 for(const l of f.layers.slice(2))draw(l);

 // Restore the actual lower face above the fork tip and cake, leaving only
 // the animated mouth opening visible. The bite is removed once fully hidden.
 if(f.scene.lipCover>0){
  c.save();
  c.transform(...f.layers[1].m);
  const aperture=rig.faceJoints.mouth.open;
  const lips=new Path2D();
  lips.ellipse(291,371,14,10,0,0,2*Math.PI);
  if(aperture>.2){
   const opening=new Path2D();
   opening.ellipse(291,371,Math.max(6,13-aperture),aperture,0,0,2*Math.PI);
   lips.addPath(opening);
  }
  c.clip(lips,'evenodd');c.globalAlpha=f.scene.lipCover;
  c.drawImage(rig.face,273,358,36,26,273,358,36,26);
  c.restore();
 }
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
export function pickShow(rig,x,y){
 const f=rig.lastFrame;if(!f)return null;
 for(const l of [...f.layers.slice(2).reverse(),{armPass:true},f.layers[1],{sleevePass:true},f.legs,f.layers[0]]){
  if(l.armPass){for(const surface of f.surfaces){const hit=armHitPoint(surface,x,y);if(hit)return hit;}continue;}
  if(l.sleevePass){
   if(f.coffeeWeight>=.05){
    if(f.sleeveSurfaces.some(surface=>armHitPoint(surface,x,y)))return 'body';
    for(const {part,m} of f.ribbons){
     const [sx,sy]=inverse(m,x,y).map(Math.floor);
     if(sx>=0&&sy>=0&&sx<part.image.width&&sy<part.image.height&&part.data[(sy*part.image.width+sx)*4+3]>=32)return 'body';
    }
   }
   continue;
  }
  if((l.opacity??1)<.05)continue;
  const p=rig.parts[l.name],[rawX,sy]=inverse(l.m,x,y).map(Math.floor),sx=rawX-(l.shift?rowShift(l,sy,p.image.height):0);
  if(sx<0||sy<0||sx>=p.image.width||sy>=p.image.height||p.data[(sy*p.image.width+sx)*4+3]<32)continue;
  if(l.name==='head')return sy>260&&sy<405?'face':'head';
  if(l.name==='body')return sy>255?'legs':'body';
  return l.part;
 }
 for(const s of f.surfaces){const hit=armHitPoint(s,x,y);if(hit)return hit;}
 return null;
}
function rectangle(m,r,pad=4){const[x,y,w,h]=r,p=[[x,y],[x+w,y],[x+w,y+h],[x,y+h]].map(v=>transform(m,...v)),xs=p.map(v=>v[0]),ys=p.map(v=>v[1]),lo=Math.min(...xs)-pad,top=Math.min(...ys)-pad;return{x:lo,y:top,width:Math.max(...xs)-lo+pad,height:Math.max(...ys)-top+pad};}
export function showRectangles(rig,state,settings,layout){const rects=[];for(const dt of[0,.08,.16]){const f=sampleShowFrame({...state,actionTime:actionClock(state)+dt,time:(state.time??0)+dt,motionTime:(state.motionTime??state.time??0)+dt},settings,rig.parts);
 for(const l of [...f.layers,f.legs]){if((l.opacity??1)<.001)continue;for(const row of rig.parts[l.name].rows)rects.push(rectangle(l.m,l.shift?[row[0]+rowShift(l,row[1],rig.parts[l.name].image.height),...row.slice(1)]:row,8));}
 for(const {part,m} of f.ribbons)for(const row of part.rows)rects.push(rectangle(m,row,8));
 for(const s of [...f.surfaces,...f.sleeveSurfaces])for(const row of s.part.rows){const[x,y,w,h]=row,p=[[x,y],[x+w,y],[x,y+h],[x+w,y+h]].map(v=>skinArmPoint(s,...v)),xs=p.map(v=>v[0]),ys=p.map(v=>v[1]);rects.push({x:Math.min(...xs)-8,y:Math.min(...ys)-8,width:Math.max(...xs)-Math.min(...xs)+16,height:Math.max(...ys)-Math.min(...ys)+16});}}
 if(state.cat)rects.push({x:125,y:20,width:760,height:255});
 if(settings.skeletonPreview)rects.push({x:420,y:720,width:280,height:350});
 return rects.map(r=>({x:r.x*layout.scale+layout.x,y:r.y*layout.scale+layout.y,width:r.width*layout.scale,height:r.height*layout.scale}));}
