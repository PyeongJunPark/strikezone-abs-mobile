// node --test server/tests/test_demo_api.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import * as api from '../ui/demo/api.js';

const clip = { id: 'a'.repeat(32), width: 1080, height: 1920, fps: 30, frames: 136 };
const job = 'b'.repeat(32);

test('Capture sends one empty JSON POST and preserves the phone session', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/api/phone/capture');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['Content-Type'], 'application/json');
    assert.equal(options.body, undefined);
    return Response.json({ ...clip, source: 'phone', connection_id: 'session' });
  });
  const meta = await api.capturePhone();
  assert.equal(meta.connection_id, 'session');
  assert.equal(api.frameUrl(meta.id, 0), `/api/frame?id=${clip.id}&frame=0`);
  assert.equal(fetch.mock.callCount(), 1);
});

test('An upload-only server differs from a temporarily disconnected server', async (t) => {
  let status = 404;
  t.mock.method(globalThis, 'fetch', async () => Response.json({ error: '찾을 수 없음' }, { status }));
  assert.equal((await api.phoneStatus()).enabled, false);
  assert.equal(await api.suggestStart(clip, {}), null);
  status = 503;
  await assert.rejects(api.phoneStatus(), { status: 503 });
});

test('Missing motion stays unconfirmed, even with a pitch start saved from a prior clip', async (t) => {
  const pitcher_roi = [0, 35, 50, 166];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/api/pitch-start');
    assert.deepEqual(JSON.parse(options.body), { id: clip.id, pitcher_roi });
    return Response.json({ trigger_frame: null, reason: '직접 지정하세요.' });
  });
  const suggestion = await api.suggestStart(clip, { id: job, pitcher_roi, trigger_frame: 27 });
  assert.equal(suggestion.trigger_frame, null);
});

test('The result comes from the job directory, not the input clip', async (t) => {
  const config = { id: clip.id, trigger_frame: 52 };
  const paths = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    paths.push(path);
    if (path === '/api/analyze') {
      assert.deepEqual(JSON.parse(options.body), config);
      return Response.json({ job }, { status: 202 });
    }
    if (path === `/api/jobs/${job}`) return Response.json({ status: 'done' });
    return Response.json({ preview: 'BALL_ESTIMATE', track: [1] });
  });
  const decisions = [];
  const result = await api.submit(config, null, null, (r) => decisions.push(r));
  assert.deepEqual(decisions, [{ id: job, preview: 'BALL_ESTIMATE' }]);
  assert.deepEqual(paths, ['/api/analyze', `/api/jobs/${job}`, `/media/${job}/result.json`]);
  assert.equal(result.id, job);
  assert.deepEqual(result.track, [1]);
});

test('The call arrives exactly once before encoding ends and the final replay opens', async (t) => {
  const preview = 'STRIKE_ESTIMATE';
  const zone_session = { height_source: 'plate_estimate', zone: [80, 17.5, 105, 55] };
  const path = `/api/jobs/${job}`;
  const decisions = [], progress = [];
  const steps = [
    ['/api/analyze', { job }],
    [path, { status: 'running', revision: 2, message: '공 검출' }],
    [path + '?after=2', { status: 'running', revision: 3, message: '결과 영상 생성 중', preview, zone_session }],
    [path + '?after=3', { status: 'running', revision: 4, message: '결과 영상 인코딩', preview }],
    [path + '?after=4', { status: 'done', revision: 5, preview }],
    [`/media/${job}/result.json`, { preview, track: [2] }],
  ];
  t.mock.method(globalThis, 'fetch', async (url) => {
    const [expected, data] = steps.shift();
    assert.equal(url, expected);
    if (url === path + '?after=3') assert.deepEqual(decisions, [{ id: job, preview, zone_session }]);
    return Response.json(data);
  });
  const result = await api.submit(clip, (s) => progress.push(s), null, (d) => decisions.push(d));
  assert.deepEqual(decisions, [{ id: job, preview, zone_session }]);
  assert.deepEqual(progress, ['공 검출']);
  assert.deepEqual(result.track, [2]);
  assert.equal(steps.length, 0);
});

test('A replay failure after inference still delivers the call without loading a broken video', async (t) => {
  const decisions = [];
  const fetch = t.mock.method(globalThis, 'fetch', async (path) =>
    Response.json(path === '/api/analyze' ? { job } :
      { status: 'error', preview: 'UNJUDGEABLE', message: '결과 영상 생성 실패' })
  );
  await assert.rejects(api.submit(clip, null, null, (r) => decisions.push(r)), /결과 영상 생성 실패/);
  assert.deepEqual(decisions, [{ id: job, preview: 'UNJUDGEABLE' }]);
  assert.equal(fetch.mock.callCount(), 2);
});

test('An unknown job after server restart stops polling', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (path) =>
    Response.json(path === '/api/analyze' ? { job } : { status: 'unknown' })
  );
  await assert.rejects(api.submit({ id: clip.id }), /판정 기록/);
  assert.equal(fetch.mock.callCount(), 2);
});
