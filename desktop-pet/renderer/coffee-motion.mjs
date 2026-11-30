import {anatomicalArm, angleDifference, solveLimb3D} from './arm-kinematics.mjs';
import {COFFEE_POSE} from './coffee-pose-config.mjs';

const scale=.65;
const wristLimit=25*Math.PI/180;
// The original control curves drive the cup. The longer bind lengths solve to
// the same two contacts, so changing the arm proportions does not move the cup.
const lengths=[97.5,71.5,29.25];
const roots=COFFEE_POSE.shoulders;
const seatedRoots=[[471,879],[657,879]];
export const SHOW_CUP_GRIP=Object.freeze([-38,-3]);
export const SHOW_CUP_RIM=Object.freeze([0,-23]);
export const SHOW_CUP_SUPPORT=Object.freeze([3,27]);
const lapCup={x:COFFEE_POSE.lapCup[0],y:COFFEE_POSE.lapCup[1],angle:0};
const mix=(a,b,t)=>a+(b-a)*t;
const point=(a,b,t)=>a.map((v,i)=>mix(v,b[i],t));
const add=(a,b)=>a.map((v,i)=>v+b[i]);
const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const mul=(a,k)=>a.map(v=>v*k);
const len=a=>Math.hypot(...a);
const unit=a=>mul(a,1/(len(a)||1));
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const clamp=x=>Math.max(-1,Math.min(1,x));
const angle=a=>Math.atan2(a[1],a[0]);
const turn=(a,b)=>Math.acos(clamp(dot(unit(a),unit(b))));
const contact=i=>i?SHOW_CUP_SUPPORT:SHOW_CUP_GRIP;

export function showAttachment(p,[x,y]){
  const c=Math.cos(p.angle||0),s=Math.sin(p.angle||0);
  return[p.x+c*x-s*y,p.y+s*x+c*y];
}

function scaledArm(root, target, i, depth, handAngle, pole=null, weight=1) {
  const a=anatomicalArm(root.map(v=>v/scale),target.map(v=>v/scale),i?'R':'L',depth/scale,handAngle,pole,weight);
  for (const key of ['root','elbow','wrist','grip','target']) a[key]=mul(a[key],scale);
  [a.upper,a.lower,a.handLength]=lengths;
  a.reachError*=scale;
  return a;
}
const low=roots.map((root,i)=>{
  const grip=showAttachment(lapCup,contact(i));
  return scaledArm(root,grip,i,60,angle(sub(grip,root)));
});

export function sampleSeatedArms(scene){
  if(scene.armPose)return scene.armPose;
  const weight=scene.forkWeight||0;
  return seatedRoots.map((root,i)=>{
    const target=i?scene.right:scene.left;
    const pole=i?[.80,.80,1]:[-.55,.80,1];
    const depth=(i?44:53)*weight+60*(1-weight);
    const neutral=angle(sub(target,root));
    const desired=i?neutral+angleDifference(Math.PI+.18,neutral)*weight:neutral;
    return scaledArm(root,target,i,depth,desired,weight?pole:null,weight);
  });
}

function slerp(a,b,t){
  const rho=turn(a,b), sin=Math.sin(rho);
  return sin<1e-8?unit(add(mul(a,1-t),mul(b,t))):add(mul(a,Math.sin((1-t)*rho)/sin),mul(b,Math.sin(t*rho)/sin));
}

function wristAngle(arm) {
  const fore=sub(arm.wrist,arm.elbow);
  const hand=sub(arm.grip,arm.wrist);
  return Math.sign(arm.wristFlex)*turn(fore,hand);
}

function segments(root,elbow,longDirection,beta,target=null,boneLengths=lengths) {
  const [upper,lower,handLength]=boneLengths;
  const horizontal=Math.hypot(...longDirection.slice(0,2));
  const tangent=horizontal<1e-6?[1,0,0]:[-longDirection[1]/horizontal,longDirection[0]/horizontal,0];
  const delta=Math.atan2(handLength*Math.sin(beta),lower+handLength*Math.cos(beta));
  const fore=add(mul(longDirection,Math.cos(delta)),mul(tangent,-Math.sin(delta)));
  const hand=add(mul(longDirection,Math.cos(beta-delta)),mul(tangent,Math.sin(beta-delta)));
  const wrist=add(elbow,mul(fore,lower)),grip=add(wrist,mul(hand,handLength));
  const handAngle=angle(hand),foreAngle=angle(fore);
  return {root,elbow,wrist,grip,upper,lower,handLength,
    wristFlex:angleDifference(handAngle,foreAngle),handAngle,foreAngle,
    target:target??grip,reachError:target?len(sub(grip,target)):0};
}

function directedArm(i,target,y,beta,boneLengths=lengths) {
  const root=[...roots[i],0];
  const [upper,lower,handLength]=boneLengths;
  const x=target[0]-root[0], z=target[2], d=Math.hypot(x,z);
  const e=y-root[1], dy=y-target[1];
  const upperRadius2=upper**2-e*e;
  const reachRadius2=lower**2+handLength**2+2*lower*handLength*Math.cos(beta)-dy*dy;
  const along=(upperRadius2-reachRadius2+d*d)/(2*d);
  const h2=upperRadius2-along*along;
  const h=Math.sqrt(Math.max(0,h2));
  const elbow=[root[0]+(along*x-h*z*(i?-1:1))/d,y,(along*z+h*x*(i?-1:1))/d];
  return segments(root,elbow,unit(sub(target,elbow)),beta,target,boneLengths);
}

const rimOffset=showAttachment({x:0,y:0,angle:COFFEE_POSE.cupTiltRadians},SHOW_CUP_RIM);
const [cupX,cupY]=sub(COFFEE_POSE.lipTarget,rimOffset);
const liftedCup={x:cupX,y:cupY,angle:COFFEE_POSE.cupTiltRadians};
const hiMain=directedArm(0,[...showAttachment(liftedCup,contact(0)),COFFEE_POSE.raisedGripDepth[0]],COFFEE_POSE.raisedElbowsY[0],COFFEE_POSE.raisedWrist[0]);
const endpoint=arm=>({upper:unit(sub(arm.elbow,arm.root)),distal:unit(sub(arm.grip,arm.elbow)),beta:wristAngle(arm)});
const start=endpoint(low[0]),end=endpoint(hiMain);
const supportStartWrist=wristAngle(low[1]);

export function sampleCoffeeMotion(t) {
  const root=low[0].root;
  const up=slerp(start.upper,end.upper,t);
  const elbow=add(root,mul(up,lengths[0]));
  const forearmProgress=1-(1-t)**2;
  const primary=segments(root,elbow,slerp(start.distal,end.distal,forearmProgress),mix(start.beta,end.beta,t));
  const angle=mix(0,COFFEE_POSE.cupTiltRadians,t);
  const offset=showAttachment({x:0,y:0,angle},contact(0));
  const x=primary.grip[0]-offset[0],y=primary.grip[1]-offset[1];
  const prop={kind:'cup',x,y,angle,opacity:1,scale:1};
  const left=primary.grip.slice(0,2),right=showAttachment(prop,contact(1));
  const auxDepth=mix(low[1].grip[2],COFFEE_POSE.raisedGripDepth[1],t);
  const support=directedArm(1,[...right,auxDepth],mix(low[1].elbow[1],COFFEE_POSE.raisedElbowsY[1],t),
    mix(supportStartWrist,COFFEE_POSE.raisedWrist[1],t));
  const drop=mix(...COFFEE_POSE.elbowDrop,t);
  const armPose=[primary,support].map((arm,i)=>
    directedArm(i,arm.grip,arm.elbow[1]+drop,wristAngle(arm),COFFEE_POSE.boneLengths));
  return {prop,left,right,armPose,coffeeWeight:1};
}

function blendArm(from,to,target2,amount){
  const root=point(from.root,to.root,amount);
  const target=[...target2,mix(from.grip[2],to.grip[2],amount)];
  const lengths=['upper','lower','handLength'].map(key=>mix(from[key],to[key],amount));
  const [upper,lower,hand]=lengths;
  const pole=sub(point(from.elbow,to.elbow,amount),root);
  const beta=mix(wristAngle(from),wristAngle(to),amount);
  const solve=angle=>{
    const distal=Math.sqrt(lower**2+hand**2+2*lower*hand*Math.cos(angle));
    const joint=solveLimb3D(root,target,pole,upper,distal);
    return segments(root,joint.elbow,unit(sub(joint.wrist,joint.elbow)),angle,target,lengths);
  };
  const bent=solve(beta);
  if(Math.abs(bent.wristFlex)<=wristLimit)return bent;
  let lo=0,hi=1,best=solve(0);
  for(let i=0;i<12;i++){
    const u=(lo+hi)/2,candidate=solve(beta*u);
    if(Math.abs(candidate.wristFlex)<=wristLimit){lo=u;best=candidate;}
    else hi=u;
  }
  return best;
}

export function blendCoffeeArmPose(scene,from,to,amount){
  if(!from.coffeeWeight&&!to.coffeeWeight)return scene;
  const a=sampleSeatedArms(from),b=sampleSeatedArms(to);
  scene.coffeeWeight=mix(from.coffeeWeight||0,to.coffeeWeight||0,amount);
  scene.armPose=['left','right'].map((side,i)=>blendArm(a[i],b[i],scene[side],amount));
  return scene;
}
