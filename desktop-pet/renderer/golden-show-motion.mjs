/** Seated performance reference: BV1de411i7ed, 106–111 seconds.
 * Screen-left is the character's right hand. Coordinates belong to this rig only.
 */
import {multiply, transform} from './skeleton.mjs';
import {angleDifference} from './arm-kinematics.mjs';
import {COFFEE_POSE} from './coffee-pose-config.mjs';
import {blendCoffeeArmPose, sampleCoffeeMotion, showAttachment, SHOW_CUP_GRIP, SHOW_CUP_SUPPORT} from './coffee-motion.mjs';

export const SHOW_PROFILE='golden-and-gears';
export const SHOW_MOUTH=Object.freeze([580,695]);
export {SHOW_CUP_GRIP,SHOW_CUP_RIM,showAttachment} from './coffee-motion.mjs';
const clamp=v=>Math.max(0,Math.min(1,v));
const ease=v=>{v=clamp(v);return v*v*v*(v*(v*6-15)+10);};
const mix=(a,b,t)=>a+(b-a)*t;
const point=(a,b,t)=>a.map((v,i)=>mix(v,b[i],t));
const prop=(kind,p,opacity=1)=>({kind,x:p[0],y:p[1],angle:0,opacity,scale:1});
export function showRest(age=0,enabled=true){const a=enabled?Math.sin(age*.9)*1.2:0;return{showProfile:SHOW_PROFILE,left:[542,982+a],right:[603,982+a],leftKind:'relaxedL',rightKind:'relaxedR',prop:null,fork:null,bite:null,sip:0,mouthOpen:0,chew:0,phase:'seated-rest'};}
// Seconds in the seated coffee cycle; each lift and pause has zero end velocity.
export const COFFEE_KEYS=Object.freeze([[0,0],[.9,0],[4.3,1],[6.3,1],[7.6,.84],[8.1,.84],[9.6,1],[11.8,1],[15.5,0]]);
export function referenceSip(t){if(t<=0||t>=COFFEE_KEYS.at(-1)[0])return 0;for(let i=1;i<COFFEE_KEYS.length;i++){const[a,x]=COFFEE_KEYS[i-1],[b,y]=COFFEE_KEYS[i];if(t<=b)return mix(x,y,ease((t-a)/(b-a)));}return 0;}
export function showSettled(id,age=0,{idleActions=true}={}){
 const t=idleActions?Math.max(0,age)*.55:0,s=showRest(t,idleActions);
 if(id==='tea'){
  const phase=(idleActions?Math.max(0,age):0)%17;
  const lift=referenceSip(phase);
  Object.assign(s,sampleCoffeeMotion(lift),{leftKind:'cup',rightKind:'support',sip:lift});
  const closedAt = ([start, end]) => ease((phase - start + COFFEE_POSE.eyeCloseSeconds) / COFFEE_POSE.eyeCloseSeconds) *
   (1 - ease((phase - end) / COFFEE_POSE.eyeOpenSeconds));
  s.sipBlink = COFFEE_POSE.sipWindows.reduce((sum, interval) => sum + closedAt(interval), 0);
  s.phase=lift>.95?'sip':lift>.01?'raise-or-lower-cup':'hold-cup';
 }else if(id==='cake'){
  const c=t%10,lift=ease((c-2)/1.5)*(1-ease((c-4.5)/1.3));
  s.prop=prop('cake',[560,952]);s.left=[539,973];s.leftKind='support';
  const tip=point([570,925],SHOW_MOUTH,lift);tip[0]+=18*Math.sin(Math.PI*lift);s.fork=prop('fork',tip);s.fork.angle=mix(-2.18,-1.04,lift);
  s.right=showAttachment(s.fork,[0,65]);s.rightKind='forkGrip';
  s.forkLift=lift;
  const closing=ease((c-3.65)/.63);
  s.mouthOpen=.60*ease((c-2.85)/.64)*(1-closing);
  s.lipCover=ease((c-3.42)/.23)*(1-ease((c-4.53)/.37));
  if(c>2.3&&c<4.28)s.bite=prop('bite',tip,ease((c-2.3)/.2));
  s.phase=lift>.9?'bite':'hold-dessert';
  s.cakeAttention=ease((c-.3)/.7)*(1-ease((c-3)/.8));
 }
 return s;
}
const rotation = ([x, y], angle) => {
 const c = Math.cos(angle), s = Math.sin(angle);
 return [c, s, -s, c, x - c*x + s*y, y - s*x - c*y];
};
const headPivot = [563, 750];
const coffeePitch = COFFEE_POSE.headLeanDegrees * Math.PI / 180;
const raisedLean = rotation(headPivot, coffeePitch);
const raisedMouth = transform(raisedLean, ...SHOW_MOUTH);

export function showHeadPose(state, settings, coffeeLift = 0) {
 const time = state.motionTime ?? state.time ?? 0;
 const track = settings.headTracking !== false && settings.eyeTracking !== false;
 const x = track ? Math.max(-1, Math.min(1, state.head?.x || 0)) : 0;
 const y = track ? Math.max(-1, Math.min(1, state.head?.y || 0)) : 0;
 const amp = settings.hairMotion === false ? 0 : Math.max(0, Math.min(2, settings.motionAmplitude ?? 1));
 const neck = rotation([563, 790], x * .012);
 const trackingHead = multiply(neck, rotation(headPivot, x*.017 + y*.009 + Math.sin(time*.9)*.002*amp));
 if (!coffeeLift) return {neck, head:trackingHead};

 const lean = rotation(headPivot, coffeePitch * coffeeLift);
 const head = multiply(trackingHead, lean);
 const neutralMouth = transform(lean, ...SHOW_MOUTH);
 const trackedMouth = transform(head, ...SHOW_MOUTH);
 head[4] += (COFFEE_POSE.headTrackingMouthX - raisedMouth[0] + neutralMouth[0] - trackedMouth[0]) * coffeeLift;
 head[5] += COFFEE_POSE.headDropPx * coffeeLift;
 return {neck, head};
}

function offsetProp(p, dx, dy) {
 return {...p, x:p.x + dx, y:p.y + dy};
}

/** Resolve the hand and prop targets in the same coordinates used for painting. */
export function showScene(id, age, settings, head) {
 const scene = showSettled(id, age, settings);
 scene.forkWeight = Number(Boolean(scene.fork));
 if (scene.forkLift) {
  const lip = transform(head, 50 + 291*1.8, 25 + 371*1.8);
  const dx = (lip[0] - SHOW_MOUTH[0]) * scene.forkLift, dy = (lip[1] - SHOW_MOUTH[1]) * scene.forkLift;
  scene.fork = offsetProp(scene.fork, dx, dy);
  scene.right = [scene.right[0] + dx, scene.right[1] + dy];
  if (scene.bite) scene.bite = offsetProp(scene.bite, dx, dy);
 }
 return scene;
}

const properties = ['sip', 'sipBlink', 'forkWeight', 'lipCover', 'mouthOpen', 'cakeAttention'];
const pieces = ['prop', 'fork', 'bite'];
const cupContacts = {left:SHOW_CUP_GRIP, right:SHOW_CUP_SUPPORT};
const cupReady = .58;
const propOwner = {prop:'left', fork:'right', bite:'right'};
const carryEase = .20;
function easeInOut(t, endRamp = carryEase) {
 // Integrate a smooth speed ramp at each end of the carry.
 const distance = 1 - (carryEase + endRamp) / 2;
 if (t < carryEase) {
  const u = t / carryEase;
  return carryEase * u*u*u * (1 - u / 2) / distance;
 }
 if (t > 1 - endRamp) {
  const u = (1 - t) / endRamp;
  return 1 - endRamp * u*u*u * (1 - u / 2) / distance;
 }
 return (t - carryEase / 2) / distance;
}

function blendPose(from, to, amount) {
 const scene = {...to};
 for (const key of properties) scene[key] = mix(from[key] || 0, to[key] || 0, amount);
 for (const side of ['left', 'right']) {
  scene[side] = point(from[side], to[side], amount);
  const a = from[side + 'Grips'] || {[from[side + 'Kind']]:1};
  const b = to[side + 'Grips'] || {[to[side + 'Kind']]:1};
  const kinds = new Set([...Object.keys(a), ...Object.keys(b)]);
  scene[side + 'Grips'] = Object.fromEntries([...kinds].map(kind => [kind, mix(a[kind] || 0, b[kind] || 0, amount)]));
 }
 return scene;
}

// A cup first lowers to its resting height with both hands still attached.
// The tray and fork settle in the lap before their hands release them.
function parkedScene(from) {
 if (from.prop.kind === 'cup') {
  const parked = showSettled('tea', 0);
  return {...parked, forkWeight:0};
 }
 const rest = showRest(0, false);
 const parked = showSettled('cake', 0);
 parked.left = [rest.left[0], rest.left[1] - 4];
 parked.prop = offsetProp(parked.prop, parked.left[0] - 539, parked.left[1] - 973);
 parked.right = [rest.right[0], rest.right[1] - 10];
 const forkGrip = showAttachment(parked.fork, [0, 65]);
 parked.fork = offsetProp(parked.fork, parked.right[0] - forkGrip[0], parked.right[1] - forkGrip[1]);
 parked.forkWeight = .45;
 parked.bite = from.bite && {...parked.fork, kind:'bite', angle:0, opacity:0};
 return parked;
}

function blendHeldProps(scene, from, to, amount) {
 for (const key of pieces) {
  const a = from[key], b = to[key];
  if (!a && !b) continue;
  const side = propOwner[key];
  const src = a || offsetProp({...b, opacity:0}, from[side][0] - to[side][0], from[side][1] - to[side][1]);
  const dst = b || offsetProp({...a, opacity:0}, to[side][0] - from[side][0], to[side][1] - from[side][1]);
  const p = {
   ...dst,
   x:mix(src.x, dst.x, amount), y:mix(src.y, dst.y, amount),
   angle:src.angle + angleDifference(dst.angle, src.angle) * amount,
   opacity:mix(src.opacity, dst.opacity, amount),
  };
  scene[key] = p;
  if (key === 'fork') {
   scene.right = showAttachment(p, [0, 65]);
  } else if (key === 'prop' && p.kind === 'cup') {
   for (const [hand, offset] of Object.entries(cupContacts)) scene[hand] = showAttachment(p, offset);
  } else if (key === 'bite' && scene.fork) {
   scene.bite = {...p, x:scene.fork.x, y:scene.fork.y};
  }
 }
}

function fadeInProps(scene, to, amount) {
 for (const key of pieces) {
  const p = to[key];
  if (!p) continue;
  const side = propOwner[key];
  const attached = offsetProp(p, scene[side][0] - to[side][0], scene[side][1] - to[side][1]);
  const ready = p.kind === 'cup' ? cupReady : .30;
  scene[key] = {...attached, opacity:p.opacity * clamp(ease((amount - ready) / (1 - ready)))};
 }
 if (to.prop?.kind === 'cup') {
  // Center the incoming cup between the two grips as both hands approach it.
  const right = showAttachment(scene.prop, cupContacts.right);
  scene.prop = offsetProp(scene.prop, (scene.right[0] - right[0]) / 2, (scene.right[1] - right[1]) / 2);
  const grip = ease(amount / cupReady);
  for (const [side, offset] of Object.entries(cupContacts)) {
   scene[side] = point(scene[side], showAttachment(scene.prop, offset), grip);
  }
 }
}

const carriesProp = scene => scene.prop?.opacity > 0 || scene.fork?.opacity > 0;
const travel = (a, b) => Math.max(...['left', 'right'].map(side =>
 Math.hypot(a[side][0] - b[side][0], a[side][1] - b[side][1])));

/** Length of the hand path a transition will follow, including setting an item down. */
export function showCarryDistance(from, to) {
 if (!carriesProp(from) || from.prop?.kind === to.prop?.kind) return travel(from, to);
 const parked = parkedScene(from);
 return travel(from, parked) + travel(parked, to);
}

/** When the outgoing item is let go. Fixed per transition, so it cannot be regrabbed. */
export function showReleasePlan(from, to) {
 if (!carriesProp(from) || from.prop?.kind === to.prop?.kind) return null;
 const parked = parkedScene(from);
 const lowering = travel(from, parked);
 const reach = travel(parked, to);
 const fadeStart = lowering < 35 ? .55 : .80;
 if (from.prop?.kind === 'cup' && to.prop?.kind === 'cake') {
  const setDown = COFFEE_POSE.cupToCakeSetDownSeconds + lowering / COFFEE_POSE.cupToCakePixelsPerSecond;
  const seconds = setDown + COFFEE_POSE.cupToCakePickUpSeconds;
  return {releaseAt:setDown / seconds, fadeStart, seconds};
 }
 const lastRelease = to.prop?.kind === 'cup' ? COFFEE_POSE.cakeToCupReleaseAt : .82;
 return {
  releaseAt:Math.max(.38, Math.min(lastRelease, lowering / (lowering + reach || 1))),
  fadeStart,
 };
}

export function showTransition(from, to, progress, plan = null) {
 if (progress <= 0) return from;
 if (progress >= 1) return to;
 const outgoing = carriesProp(from);
 const sameProp = outgoing && from.prop?.kind === to.prop?.kind;
 if (sameProp) {
  const amount = easeInOut(progress), scene = blendPose(from, to, amount);
  blendHeldProps(scene, from, to, amount);
  return blendCoffeeArmPose(scene,from,to,amount);
 }
 if (!outgoing) {
  const amount = easeInOut(progress), scene = blendPose(from, to, amount);
  fadeInProps(scene, to, amount);
  return blendCoffeeArmPose(scene,from,to,amount);
 }

 const parked = parkedScene(from);
 const {releaseAt, fadeStart} = plan || showReleasePlan(from, to);
 if (progress < releaseAt) {
  let releaseEase = carryEase;
  if (from.prop?.kind === 'cup') {
   const [start, end] = COFFEE_POSE.raisedReleaseBlend;
   releaseEase = mix(carryEase, COFFEE_POSE.raisedReleaseEaseOut, ease(((from.sip || 0) - start) / (end - start)));
  }
  const amount = easeInOut(progress / releaseAt, releaseEase);
  const scene = blendPose(from, parked, amount);
  blendHeldProps(scene, from, parked, amount);
  // Keep both grips attached as the object approaches the lap and is released.
  const visibility = clamp(1 - ease((amount - fadeStart) / (1 - fadeStart)));
  for (const key of pieces) if (scene[key]) scene[key].opacity *= visibility;
  return blendCoffeeArmPose(scene,from,parked,amount);
 }

 const amount = easeInOut((progress - releaseAt) / (1 - releaseAt));
 const scene = blendPose(parked, to, amount);
 fadeInProps(scene, to, amount);
 return blendCoffeeArmPose(scene,parked,to,amount);
}
