import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { COFFEE_POSE } from '../renderer/coffee-pose-config.mjs';

const loops = {idle:7, cake:10 / .55, tea:17};
const armPoints = ['root', 'elbow', 'wrist', 'grip'];
const sides = ['left', 'right'];
const degrees = 180 / Math.PI;
const subtract = (a, b) => a.map((v, i) => v - b[i]);
const length = a => Math.hypot(...a);
function angle(a, b) {
  const cross = [a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]];
  return Math.atan2(length(cross), a.reduce((sum, v, i) => sum + v*b[i], 0)) * degrees;
}
function orientation(matrix) {
  return [matrix[0], matrix[1], 0];
}

export function seatedFrameDelta(a, b) {
  let angleDegrees = 0, movement = 0, joint = null;
  const record = (delta, name) => {
    if (delta > angleDegrees) { angleDegrees = delta; joint = name; }
  };
  for (const name of ['headMatrix', 'neckMatrix']) record(angle(orientation(a[name]), orientation(b[name])), name);
  record(angle([a.legs.m[2], a.legs.m[3], 0], [b.legs.m[2], b.legs.m[3], 0]), 'legs');
  for (let i = 0; i < a.arms.length; i++) {
    const before = [], after = [];
    for (let j = 1; j < armPoints.length; j++) {
      const name = armPoints[j], parent = armPoints[j - 1];
      before.push(subtract(a.arms[i][name], a.arms[i][parent]));
      after.push(subtract(b.arms[i][name], b.arms[i][parent]));
      record(angle(before.at(-1), after.at(-1)), sides[i] + ':' + name);
      movement = Math.max(movement, length(subtract(a.arms[i][name], b.arms[i][name])));
    }
    record(Math.abs(angle(before[0], before[1]) - angle(after[0], after[1])), sides[i] + ':elbowFlex');
    record(Math.abs(angle(before[1], before[2]) - angle(after[1], after[2])), sides[i] + ':wristFlex');
  }
  return {angleDegrees, movement, joint};
}

export function verifySeatedFrame(frame, showAttachment, label) {
  for (const arm of frame.arms) {
    const expected = [arm.upper, arm.lower, arm.handLength];
    for (let j = 1; j < armPoints.length; j++) {
      const lengthError = Math.abs(length(subtract(arm[armPoints[j]], arm[armPoints[j - 1]])) - expected[j - 1]);
      assert.ok(lengthError < 1e-7, label + ': bone length');
    }
    const wristFlex = angle(subtract(arm.wrist, arm.elbow), subtract(arm.grip, arm.wrist));
    assert.ok(wristFlex <= 25.00001 && Math.abs(arm.wristFlex * degrees) <= 25.00001, label + ': wrist angle');
    assert.ok(arm.reachError < 1e-7, label + ': unreachable grip');
  }
  const {prop, fork, bite} = frame.scene;
  for (const item of [prop, fork, bite]) if (item) {
    assert.ok([item.x, item.y, item.angle, item.opacity].every(Number.isFinite), label + ': prop values');
    assert.ok(item.opacity >= 0 && item.opacity <= 1, label + ': prop opacity');
  }
  const checkGrip = (side, point) => {
    const grip = frame.arms[sides.indexOf(side)].grip.slice(0, 2);
    assert.ok(length(subtract(grip, point)) < 1e-6, label + ': ' + side + ' grip detached');
  };
  if (prop?.opacity > .001) {
    if (prop.kind === 'cup') {
      checkGrip('left', showAttachment(prop, [-38, -3]));
      checkGrip('right', showAttachment(prop, [3, 27]));
    } else {
      assert.equal(prop.kind, 'cake', label);
      checkGrip('left', showAttachment(prop, [-21, 21]));
    }
  }
  if (fork?.opacity > .001) checkGrip('right', showAttachment(fork, [0, 65]));
  if (bite?.opacity > .001) {
    assert.ok(fork?.opacity > .001 && length(subtract([bite.x, bite.y], [fork.x, fork.y])) < 1e-6, label + ': bite detached');
  }
}

export function verifySeatedRelease(before, after, label) {
  const prop = before.scene.prop;
  if (prop?.opacity > .001 && (!(after.scene.prop?.opacity > .001) || after.scene.prop.kind !== prop.kind)) {
    const minimumY=prop.kind==='cup'?COFFEE_POSE.lapCup[1]-16:946;
    assert.ok(prop.y >= minimumY, label + ': prop released above the lap');
    assert.ok(prop.opacity < .15, label + ': prop disappeared in one frame');
  }
}

export async function auditSeatedMotion({rendererDir, verify = true, framesPerSecond = 120, secondsAfterSwitch = 4} = {}) {
  const modulePath = name => rendererDir ? pathToFileURL(resolve(rendererDir, name)).href : new URL('../renderer/' + name, import.meta.url);
  const {createPetState, applyAction, advance} = await import(modulePath('state.mjs'));
  const {sampleShowFrame} = await import(modulePath('golden-show-rig.mjs'));
  const {SHOW_PROFILE, showAttachment} = await import(modulePath('golden-show-motion.mjs'));
  const timestep = 1 / framesPerSecond, step = Math.round(framesPerSecond * .40);
  const report = {framesPerSecond, sequences:0, maxJointDegreesPerFrame:0, maxJointPixelsPerFrame:0, maxSwitchDegrees:0, worst:null};
  for (const [from, end] of Object.entries(loops)) for (const to of Object.keys(loops)) {
    if (from === to) continue;
    for (let i = 0; i * timestep <= end; i += step) {
      const time = i * timestep;
      const state = {...createPetState(), characterProfile:SHOW_PROFILE, pose:from, time, actionTime:time,
        head:{x:.75, y:.5}, target:{x:.75, y:.5}};
      const label = from + '@' + time.toFixed(2) + '→' + to;
      let previous = sampleShowFrame(state);
      let frame;
      let age = 0;
      const sample = () => {
        const next = sampleShowFrame(state);
        const {angleDegrees, movement, joint} = seatedFrameDelta(previous, next);
        if (angleDegrees > report.maxJointDegreesPerFrame) {
          report.maxJointDegreesPerFrame = angleDegrees;
          report.worst = {sequence:label, secondsAfterSwitch:age, joint};
        }
        if (age === 0) report.maxSwitchDegrees = Math.max(report.maxSwitchDegrees, angleDegrees);
        report.maxJointPixelsPerFrame = Math.max(report.maxJointPixelsPerFrame, movement);
        if (verify) {
          verifySeatedFrame(next, showAttachment, label + '/' + age.toFixed(3));
          verifySeatedRelease(previous, next, label + '/' + age.toFixed(3));
        }
        previous = next;
        return next;
      };
      for (const dest of (to === 'idle' ? [to] : [to, 'idle'])) {
        age = 0;
        applyAction(state, {type:'pose', id:dest});
        frame = sample();
        for (let f = 1; f <= framesPerSecond * secondsAfterSwitch; f++) {
          advance(state, timestep);
          age = f * timestep;
          frame = sample();
        }
        if (verify) {
          assert.equal(state.poseMotion, null, label + ': transition did not finish');
          assert.equal(frame.scene.prop?.kind ?? null, {cake:'cake', tea:'cup', idle:null}[dest], label + ': final prop');
        }
      }
      report.sequences++;
    }
  }
  return report;
}
