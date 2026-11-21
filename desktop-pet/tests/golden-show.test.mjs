import test from 'node:test';
import assert from 'node:assert/strict';
import {SHOW_PROFILE,referenceSip,showSettled} from '../renderer/golden-show-motion.mjs';
import {sampleShowFrame} from '../renderer/golden-show-rig.mjs';
import {startAction,actionScene} from '../renderer/action-motion.mjs';
test('reference has first sip, lower pause, second sip and return to lap',()=>{
 assert.equal(referenceSip(0),0);assert.equal(referenceSip(4.3),1);assert.equal(referenceSip(7.8),.84);assert.equal(referenceSip(10),1);assert.equal(referenceSip(16),0);
 const s=showSettled('tea',3);assert.equal(s.leftKind,'cup');assert.equal(s.rightKind,'support');assert.ok(s.left[0]<s.prop.x);
 for(const t of [1,3,5,8,10.5,14]){const f=sampleShowFrame({pose:'tea',time:t});const p=f.scene.prop,c=Math.cos(p.angle),sn=Math.sin(p.angle);assert.ok(Math.hypot(f.arms[0].root[0]-471,f.arms[0].root[1]-879)<1e-7);assert.ok(Math.hypot(f.scene.right[0]-(p.x+3*c-27*sn),f.scene.right[1]-(p.y+3*sn+27*c))<1e-7);assert.equal(f.scene.sipBlink,t===5||t===10.5?1:0);}
});
test('seated limbs retain all three 3D bone lengths and wrist limit during all actions',()=>{
 for(const pose of ['idle','tea','cake'])for(const head of[{x:0,y:0},{x:-1,y:1},{x:1,y:-1}])for(let t=0;t<20;t+=1/60){
  const f=sampleShowFrame({pose,time:t,head});for(const a of f.arms){for(const[k,l,len]of[['root','elbow',a.upper],['elbow','wrist',a.lower],['wrist','grip',a.handLength]])assert.ok(Math.abs(Math.hypot(...a[k].map((v,i)=>v-a[l][i]))-len)<1e-7);assert.ok(a.reachError<1e-7);assert.ok(Math.abs(a.wristFlex)<=25*Math.PI/180+1e-6);}
  if(f.scene.sip===1){const p=f.scene.prop,c=Math.cos(p.angle),s=Math.sin(p.angle);assert.ok(Math.hypot(p.x+23*s-f.mouth[0],p.y-23*c-f.mouth[1])<1e-7);}
 }
});
test('every action switch preserves hands and cup on its first frame, including interrupted entry',()=>{
 for(const from of['idle','tea','cake'])for(const to of['idle','tea','cake'])if(from!==to)for(const t of[0,.3,1.5,3,5]){
  const state={pose:from,time:t,actionTime:t,characterProfile:SHOW_PROFILE},before=actionScene(state);assert.ok(startAction(state,to));const after=actionScene(state);
  for(const side of['left','right'])assert.deepEqual(after[side],before[side]);if(before.prop)for(const k of['x','y','angle','opacity'])assert.ok(Math.abs(after.prop[k]-before.prop[k])<1e-9);
  state.actionTime+=.25;const mid=actionScene(state);startAction(state,from);const interrupted=actionScene(state);for(const side of['left','right'])assert.deepEqual(interrupted[side],mid[side]);
 }
});

test('fork grip stays on the same side of the wrist throughout a bite',()=>{
 let previous,travel=0;
 for(let frame=0;frame<=1100;frame++){
  const {scene,arms}=sampleShowFrame({pose:'cake',time:frame/60});
  const hand=arms[1];
  assert.equal(scene.rightKind,'forkGrip');
  assert.ok(hand.grip[0]<hand.wrist[0]);
  if(previous!==undefined){
   const delta=hand.handAngle-previous;
   const turn=Math.atan2(Math.sin(delta),Math.cos(delta));
   assert.ok(Math.abs(turn)<.13);
   travel+=turn;
   assert.ok(Math.abs(travel)<Math.PI/2);
  }
  previous=hand.handAngle;
 }
});
