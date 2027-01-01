import test from 'node:test';
import assert from 'node:assert/strict';
import {applyAction, advance, createMotionRequests, createPetState} from '../renderer/state.mjs';
import {rememberPaintedScene, coastTime} from '../renderer/action-motion.mjs';
import {SHOW_PROFILE, showAttachment} from '../renderer/golden-show-motion.mjs';
import {faceJoints} from '../renderer/golden-face-bones.mjs';
import {sampleShowFrame} from '../renderer/golden-show-rig.mjs';
import {auditSeatedMotion, seatedFrameDelta, verifySeatedFrame, verifySeatedRelease} from '../scripts/audit-seated-motion.mjs';

const dt = 1 / 120;
const setting = {eyeTracking:false};
const seatedState = pose => ({...createPetState(), characterProfile:SHOW_PROFILE, pose});
const poseRequest = id => ({source:'manual', action:{type:'pose', id}});

test('the seated rig handles interruptions every 24 frames throughout every action', async () => {
  const result = await auditSeatedMotion({framesPerSecond:60, secondsAfterSwitch:3});
  assert.ok(result.sequences >= 210);
  assert.ok(result.maxSwitchDegrees < 1e-7, JSON.stringify(result));
  assert.ok(result.maxJointDegreesPerFrame < 13, JSON.stringify(result));
});

test('replacing an in-progress transition starts at the last painted skeleton and prop', () => {
  for (const pose of ['cake', 'tea']) for (const frame of [1, 13, 33, 52, 65]) {
    const state = seatedState(pose);
    for (let i = 0; i < 5.5 / dt; i++) advance(state, dt, setting);
    applyAction(state, {type:'pose', id:'idle'}, setting);
    for (let i = 0; i < frame; i++) advance(state, dt, setting);
    const painted = sampleShowFrame(state, setting);
    rememberPaintedScene(state, painted.scene);
    advance(state, dt, setting);
    applyAction(state, {type:'pose', id:pose}, setting);
    let previous = sampleShowFrame(state, setting);
    assert.deepEqual(previous.arms, painted.arms);
    for (const prop of ['prop', 'fork', 'bite']) assert.deepEqual(previous.scene[prop], painted.scene[prop]);

    let current;
    for (let i = 0; i < 180; i++) {
      if (i === 19) applyAction(state, {type:'pose', id:'idle'}, setting);
      advance(state, dt, setting);
      current = sampleShowFrame(state, setting);
      const label = pose + '/' + frame + '/' + i;
      assert.ok(seatedFrameDelta(previous, current).angleDegrees < 7, label);
      verifySeatedFrame(current, showAttachment, label);
      verifySeatedRelease(previous, current, label);
      rememberPaintedScene(state, current.scene);
      previous = current;
    }
    assert.equal(state.pose, 'idle');
    assert.equal(state.poseMotion, null);
    assert.equal(current.scene.prop, null);
  }
});

test('five requests in a second play only the latest action after the quiet interval', () => {
  const state = seatedState('idle');
  const played = [];
  const requests = createMotionRequests(state, {onChange:request => played.push(request?.action?.id)});
  const inputs = new Map([[0,'cake'],[24,'tea'],[48,'cake'],[72,'idle'],[96,'tea']]);
  let previous = sampleShowFrame(state);
  for (let frame = 0; frame < 240; frame++) {
    const now = frame * dt;
    if (inputs.has(frame)) requests.submit(poseRequest(inputs.get(frame)), now);
    requests.tick(now);
    advance(state, dt);
    const next = sampleShowFrame(state);
    assert.ok(seatedFrameDelta(previous, next).angleDegrees < 7);
    verifySeatedFrame(next, showAttachment, 'burst/' + frame);
    rememberPaintedScene(state, next.scene);
    previous = next;
  }
  assert.deepEqual(played, ['tea']);
  assert.equal(state.poseMotion, null);
  assert.equal(state.pose, 'tea');
  requests.submit(poseRequest('idle'), 2);
  for (let frame = 240; frame <= 360; frame++) {
    requests.tick(frame * dt);
    advance(state, dt);
  }
  assert.equal(state.pose, 'idle');
  assert.equal(sampleShowFrame(state).scene.prop, null);
});

test('drag blocks click, click blocks manual, manual blocks speech and emotion, and stale speech expires', () => {
  const state = seatedState('cake');
  const events = [];
  const requests = createMotionRequests(state, {onChange:request => { if (request) events.push(request.source); }});
  const speech = {source:'speech', token:'first', expression:'smile', duration:Infinity};
  requests.submit(speech, 0);
  requests.submit({source:'emotion', expression:'dizzy'}, .1);
  requests.tick(.2);
  assert.equal(state.expression, 'dizzy');
  requests.submit({source:'click', expression:'surprise', duration:1}, .3);
  requests.submit(poseRequest('cake'), .4);
  requests.tick(1);
  assert.deepEqual(requests.snapshot(), {active:'click', pending:'manual'});
  requests.submit({source:'drag', duration:Infinity}, 1.1);
  requests.submit({source:'click', expression:'angry', duration:1}, 1.2);
  requests.submit(poseRequest('tea'), 1.3);
  requests.tick(2);
  assert.deepEqual(requests.snapshot(), {active:'drag', pending:'manual'});
  assert.equal(state.pose, 'idle');

  requests.end('drag', 2);
  assert.equal(state.pose, 'tea');
  requests.submit({...speech, token:'late'}, 2.05);
  requests.end('speech', 2.1, 'first');
  assert.deepEqual(requests.snapshot(), {active:'manual', pending:'speech'});
  requests.end('speech', 2.3, 'late');
  assert.deepEqual(requests.snapshot(), {active:'manual', pending:null});
  requests.submit({source:'emotion', expression:'heart'}, 2.31);
  requests.tick(2.45);
  assert.deepEqual(requests.snapshot(), {active:'manual', pending:'emotion'});
  for (let i = 0; i < 90; i++) {
    advance(state, dt);
    requests.tick(2.45 + i * dt);
  }
  assert.equal(state.expression, 'heart');
  assert.equal(state.pose, 'idle');
  assert.deepEqual(events, ['speech','emotion','click','drag','manual','emotion']);
});

test('initiation and interruption of face transitions preserve the displayed expression parameters', () => {
  const state = seatedState('idle');
  const apply = id => applyAction(state, {type:'expression', id});
  apply('sleep');
  for (let i = 0; i < 13; i++) advance(state, dt, setting);
  const before = faceJoints(state, setting), weights = [...state.faceWeights];
  apply('surprise');
  assert.deepEqual(faceJoints(state, setting), before);
  advance(state, 0, setting);
  assert.deepEqual(faceJoints(state, setting), before);
  assert.deepEqual(state.faceWeights, weights);
  for (let i = 0; i < 24; i++) advance(state, dt, setting);
  assert.deepEqual(state.faceWeights, [0,0,0]);
  assert.ok(state.faceBones[0] > 1);
  assert.equal(state.faceMotion, null);
});

test('wall-clock transition duration stays in range when usage speed changes', () => {
  for (const reduced of [false, true]) for (const from of ['idle','cake']) {
    const state = seatedState(from);
    const settings = {actionSpeed:.6, poseTransition:!reduced};
    applyAction(state, {type:'pose', id:'tea'}, settings);
    const expected = state.poseMotion.duration;
    if (reduced) assert.equal(expected, .55);
    else assert.ok(expected >= .6 && expected <= 1.15, from + ': ' + expected);
    for (let i = 0; i < Math.round(expected / dt) + 1; i++) {
      advance(state, dt, {...settings, actionSpeed:i % 2 ? .6 : 1.6});
    }
    assert.equal(state.poseMotion, null);
    assert.equal(sampleShowFrame(state).scene.prop.kind, 'cup');
  }
});

test('a longer carry takes longer, and the short setting keeps one brisk length', () => {
  const duration = (pose, seconds, to, settings = setting) => {
    const state = seatedState(pose);
    for (let i = 0; i < seconds / dt; i++) advance(state, dt, setting);
    applyAction(state, {type:'pose', id:to}, settings);
    return state.poseMotion.duration;
  };
  assert.ok(duration('tea', 5, 'idle') > duration('tea', .5, 'idle') + .3);
  assert.ok(duration('tea', 5, 'cake') > duration('idle', 1, 'cake') + .3);
  for (const [seconds, least, most] of [[.3, 1.25, 1.4], [5, 2.5, 2.9]]) {
    const value = duration('tea', seconds, 'cake');
    assert.ok(value >= least && value <= most, 'coffee to cake is unhurried: ' + value);
  }
  assert.equal(duration('tea', 5, 'idle', {...setting, poseTransition:false}), .55);
});

test('an interrupted hand keeps its speed and direction, then settles without drifting', () => {
  assert.equal(coastTime(0), 0);
  assert.ok(Math.abs(coastTime(.001) - .001) < 1e-6);
  assert.equal(coastTime(5), coastTime(.24));
  // [start pose, seconds, interruptions as [frames until the next one, pose]]
  const cases = [['tea',2.6,[[360,'idle']]], ['tea',13.6,[[360,'cake']]], ['cake',5,[[360,'idle']]],
    ...[24, 36, 48].map(wait => ['tea',5,[[wait,'idle'],[360,'tea']]]),
    ...[27, 45].map(wait => ['tea',5,[[wait,'idle'],[wait,'tea'],[360,'cake']]])];
  for (const [pose, seconds, changes] of cases) {
    const state = seatedState(pose);
    const paint = () => {
      const frame = sampleShowFrame(state, setting);
      rememberPaintedScene(state, frame.scene);
      return frame.arms.map(arm => arm.grip.slice(0, 2));
    };
    for (let i = 0; i < seconds / dt; i++) advance(state, dt, setting);
    let grips = paint(), velocity = null, largest = 0;
    const step = () => {
      advance(state, dt, setting);
      const next = paint();
      const now = next.map((point, i) => point.map((v, k) => (v - grips[i][k]) / dt));
      const change = velocity ? Math.max(...now.map((v, i) => Math.hypot(v[0] - velocity[i][0], v[1] - velocity[i][1]))) : 0;
      grips = next; velocity = now;
      return change;
    };
    step(); step();
    for (const [frames, id] of changes) {
      applyAction(state, {type:'pose', id}, setting);
      largest = Math.max(largest, step());
      for (let i = 1; i < frames; i++) step();
    }
    assert.ok(largest < 40, JSON.stringify([pose, seconds, changes, largest]));
    assert.equal(state.poseMotion, null);
  }
});

test('a delayed paint advances through the carry in bounded steps and still reaches idle', () => {
  const state = seatedState('tea');
  for (let i = 0; i < 600; i++) advance(state, dt, setting);
  applyAction(state, {type:'pose', id:'idle'}, setting);
  for (let i = 0; i < 15; i++) advance(state, dt, setting);
  const normal = structuredClone(state);
  advance(normal, 1 / 30, setting);
  advance(state, .20, setting);
  const stalled = sampleShowFrame(state, setting);
  const uninterrupted = sampleShowFrame(normal, setting);
  for (const side of ['left', 'right']) {
    assert.ok(stalled.scene[side].every((v,i) => Math.abs(v - uninterrupted.scene[side][i]) < 1e-8));
  }
  for (let i = 0; i < 120; i++) advance(state, dt, setting);
  assert.equal(state.poseMotion, null);
  assert.equal(sampleShowFrame(state, setting).scene.prop, null);
});
