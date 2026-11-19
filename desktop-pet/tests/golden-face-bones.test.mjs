import test from 'node:test';
import assert from 'node:assert/strict';
import {faceJoints,facePose,advanceFace} from '../renderer/golden-face-bones.mjs';
test('cursor moves iris joints without moving sockets or eyelid geometry',()=>{
 const a=faceJoints({gaze:{x:-1,y:-1}}),b=faceJoints({gaze:{x:1,y:1}});
 for(let i=0;i<2;i++){assert.deepEqual(a.eyes[i].socket,b.eyes[i].socket);assert.equal(a.eyes[i].openness,b.eyes[i].openness);assert.notDeepEqual(a.eyes[i].iris.matrix,b.eyes[i].iris.matrix);}
});
test('blink closes continuously rather than stepping at a threshold',()=>{
 const values=[0,.25,.5,.75,1].map(blink=>faceJoints({blink}).eyes[0].openness);assert.deepEqual(values,[1,.75,.5,.25,0]);
});
test('all expression targets differ from neutral and interpolate after interruption',()=>{
 for(const expression of['angry','sleep','surprise','dizzy','wink','cry','heart','smile','awkward']){
  const s={expression,faceBones:facePose(null)},before=s.faceBones.slice();advanceFace(s,1/60);assert.notDeepEqual(s.faceBones,before);assert.notDeepEqual(s.faceBones,facePose(expression));
  const midway=s.faceBones.slice();s.expression='surprise';advanceFace(s,1/60);assert.ok(Math.max(...s.faceBones.map((v,i)=>Math.abs(v-midway[i])))<1.1);
 }
});
test('cake attention steers both iris joints down during pickup',()=>{
 const a=faceJoints({gaze:{x:0,y:-1}},{},{cakeAttention:1});assert.ok(a.eyes.every(e=>e.iris.matrix[5]>0));
});
