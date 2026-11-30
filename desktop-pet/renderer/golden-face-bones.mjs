/** Independent face joints in head-local coordinates; iris moves inside a fixed socket. */
import {facialTarget} from './facial-rig.mjs';
import {COFFEE_POSE} from './coffee-pose-config.mjs';

const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
export const FACE_BONES=Object.freeze(['eye-left','iris-left','lid-left','brow-left','eye-right','iris-right','lid-right','brow-right','mouth']);
const neutral=[1,1,0,0,0,0,0,0];
const poses={angry:[.85,.85,.18,-.18,-1,0,0,0],sleep:[0,0,0,0,0,0,0,0],surprise:[1.17,1.17,-.08,.08,-2.6,0,0,0],dizzy:[.8,.8,0,0,0,2,1,0],wink:[1,0,0,0,1,0,0,0],cry:[.76,.76,-.10,.10,-2.2,0,0,.5],heart:[.82,.82,-.04,.04,2,0,0,-.15],smile:[.91,.91,0,0,4,0,0,0],awkward:[.78,.83,-.09,.06,1,1.5,0,0],blush:[.73,.73,-.025,.025,2.5,0,0,.32]};
export function facePose(expression){return [...(poses[expression]||neutral)];}
export const EXPRESSION_SECONDS = .20;
export const expressionWeights = id => [Number(id === 'sleep'), Number(id === 'wink'), Number(id === 'dizzy')];
const blend = (from, to, t) => from.map((v, i) => v + (to[i] - v)*t);

export function advanceFace(state, dt) {
 const id = state.expression ?? null;
 if (id !== (state.faceTarget ?? null)) {
  state.faceTarget = id;
  state.faceMotion = {
   age:0, bones:state.faceBones || facePose(null),
   face:state.facial || facialTarget(null), weights:state.faceWeights || expressionWeights(null),
  };
 }
 const motion = state.faceMotion;
 if (!motion) return;
 motion.age += dt;
 const t = motion.age + 1e-9 >= EXPRESSION_SECONDS ? 1 : motion.age / EXPRESSION_SECONDS;
 const u = t*t*(3 - 2*t);
 state.faceBones = blend(motion.bones, facePose(id), u);
 state.facial = blend(motion.face, facialTarget(id), u);
 state.faceWeights = blend(motion.weights, expressionWeights(id), u);
 if (t === 1) state.faceMotion = null;
}
export function faceJoints(state,settings={},scene={}){
 const p=state.faceBones||facePose(state.expression),blink=clamp(state.blink||0,0,1),t=state.time||0;
 let gx=settings.eyeTracking===false?0:clamp(state.gaze?.x||0,-1,1),gy=settings.eyeTracking===false?0:clamp(state.gaze?.y||0,-1,1);
 const attention=scene.cakeAttention||0;gx=gx*(1-attention)+.1*attention;gy=gy*(1-attention)+.85*attention;
 const sip = scene.sip || 0;
 if (sip) {
  gx += (COFFEE_POSE.gaze[0] - gx) * sip;
  gy += (COFFEE_POSE.gaze[1] - gy) * sip;
 }
 gx+=Math.sin(t*3.5)*.3*p[6];gy+=p[7]+Math.cos(t*3.5)*.18*p[6];
 const eyes=[[222,316],[352,316]].map(([x,y],i)=>({socket:[x,y],iris:{parent:i*4,matrix:[1,0,0,1,gx*4,gy*3]},openness:clamp(p[i]*(1-blink),0,1.2),brow:p[2+i]}));
 return{eyes,mouth:{curve:p[4],open:Math.max(p[5],(scene.mouthOpen||0)*12)},dizzy:p[6]};
}
export function paintFaceBones(c,state,settings,scene,art={}){const f=faceJoints(state,settings,scene);
 for(let i=0;i<2;i++){const e=f.eyes[i],o=e.openness,a=art.eyeArt?.[i];
  if(a){
   // Keep skin, hair and the painted brow fixed. Only the lash and eye opening deform.
   // Reveal the continuous unpainted face as the eye closes. Carry just the
   // illustrated lash and aperture through the blink, with no skin-colour cover.
   const left=i===0, outer=left?161:416, inner=left?256:323;
   c.save();c.translate(0,317);c.scale(1,Math.max(.002,o));c.translate(0,-317);
   c.beginPath();c.moveTo(outer,297);c.quadraticCurveTo(a.cx,279,inner,298);
   if(left)c.bezierCurveTo(inner,325,a.cx+10,343,a.cx,342);
   else c.bezierCurveTo(inner+1,321,a.cx-19,340,a.cx,342);
   c.quadraticCurveTo((outer+a.cx)/2,342,outer+(left?15:-15),305);c.closePath();c.clip();
   c.drawImage(a.base,a.x,a.y);
   c.save();c.translate(a.x,a.y);a.mask(c);c.clip();c.translate(-a.x,-a.y);c.translate(0,317);c.scale(1,1/Math.max(.002,o));c.translate(0,-317);c.transform(...e.iris.matrix);c.drawImage(a.iris,a.x,a.y);c.restore();
   if(f.dizzy>0){c.save();c.globalAlpha=f.dizzy;c.strokeStyle='#34334e';c.lineWidth=1.6;c.beginPath();for(let t=0;t<Math.PI*5;t+=.1){const r=t*.7,px=a.cx+Math.cos(t)*r,py=319+Math.sin(t)*r;t?c.lineTo(px,py):c.moveTo(px,py);}c.stroke();c.restore();}
   c.restore();
   if(o<.55){
    c.save();c.globalAlpha=1-o/.55;c.translate(a.cx,317);c.scale(i===0?1:-1,1);
    c.fillStyle='#422d30';c.beginPath();c.moveTo(-40,-4);
    c.bezierCurveTo(-23,-1,4,1,32,-5);c.lineTo(31,1);
    c.quadraticCurveTo(14,6,-9,6);c.lineTo(-12,9);c.lineTo(-14,6);
    c.lineTo(-24,5);c.lineTo(-27,8);c.lineTo(-28,4);
    c.quadraticCurveTo(-36,2,-40,-4);c.fill();c.restore();
   }
  }
  const brow=art.brows?.[i];
  if(brow){
   const [sleep, wink] = state.faceWeights || expressionWeights(state.expression);
   const closure = clamp((state.blink || 0) + (sleep + (i === 1 ? wink : 0))*(1 - o), 0, 1);
   const amount = closure*closure*(3 - 2*closure);
   c.save();c.translate(brow.x+brow.image.width/2,brow.y+9);c.rotate(e.brow);
   if (amount < 1) {
    c.globalAlpha = 1 - amount;
    c.drawImage(brow.image,-brow.image.width/2,-9);
   }
   if (amount > 0) {
    c.globalAlpha = amount;
    c.scale(i===0?1:-1,1);c.translate(0,6*amount);c.fillStyle='#49353a';
    const mix=(x,y)=>x+(y-x)*amount;
    c.beginPath();c.moveTo(mix(-33,-30),0);
    c.bezierCurveTo(-16,mix(-6,-5),4,-4,mix(32,22),mix(2,5));
    c.bezierCurveTo(4,mix(-1,0),-13,-1,mix(-33,-30),2);c.closePath();c.fill();
   }
   c.restore();
  }
 }
 c.strokeStyle='#563338';c.fillStyle='#8c5157';c.lineWidth=1.8;c.lineCap='round';
 const opening = clamp(f.mouth.open / 1.1, 0, 1);
 c.save();
 if (opening < 1) {
  c.globalAlpha = 1 - opening;
  c.beginPath();c.moveTo(279,371);c.quadraticCurveTo(291,372+f.mouth.curve,303,371);c.stroke();
 }
 if (opening > 0) {
  c.globalAlpha = opening;
  c.beginPath();c.ellipse(291,371,Math.max(6,13-f.mouth.open),Math.max(.2,f.mouth.open),0,0,Math.PI*2);c.fill();
 }
 c.restore();
 return f;
}
