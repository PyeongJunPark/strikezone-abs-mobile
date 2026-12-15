import assert from 'node:assert/strict';
import test from 'node:test';
import {
  call,
  evidence,
  locationName,
  relativePoint,
  samplePitch,
  usesPlateEstimate,
  zonePlot,
} from '../ui/demo/visualization.js';

const record = {
  preview: 'STRIKE_ESTIMATE',
  zone_session: { zone: [100, 200, 200, 400] },
  position: { source: 'observed', center_xy: [150, 300] },
};

test('Plate estimates are marked on new results and reopened records only when a zone exists', () => {
  const zone = record.zone_session.zone;
  const session = { height_source: 'plate_estimate' };
  assert.equal(usesPlateEstimate({ zone, zone_session: session }), true);
  assert.equal(usesPlateEstimate({ zone_session: { ...session, zone } }), true);
  for (const height_source of ['batter_pose', 'pose_median', 'manual', 'manual_fallback', undefined])
    assert.equal(usesPlateEstimate({ zone, zone_session: { height_source } }), false);
  assert.equal(usesPlateEstimate({ zone_session: session }), false);
  assert.equal(usesPlateEstimate(null), false);
});

test('History and full results share a normalized position for any frame size', () => {
  assert.deepEqual(relativePoint(record), [0.5, 0.5]);
  const other = { zone: [20, 30, 40, 70], position: { center_xy: [30, 50] } };
  assert.deepEqual(relativePoint(other), relativePoint(record));
  assert.equal(locationName(record), '정중앙');
  assert.equal(evidence(record), '관측 위치');
  assert.match(zonePlot([record]), /cx="180" cy="127" r="10"/);
});

test('Geometry never overrides the server verdict or clamps an offscreen ball', () => {
  const edge = { ...record, position: { source: 'predicted', center_xy: [204, 300] } };
  assert.equal(call(edge), 'STRIKE');
  assert.equal(evidence(edge), '예측 위치');
  assert.equal(locationName(edge), '오른쪽 벗어남');
  assert.ok(relativePoint(edge)[0] > 1);
  const far = { ...edge, preview: 'BALL_ESTIMATE', position: { center_xy: [800, -90] } };
  assert.match(zonePlot([far]), /범위 밖 1개/);
  assert.doesNotMatch(zonePlot([far]), /r="10"/);
});

test('Missing information does not produce a marker or an invented result', () => {
  for (const row of [
    {},
    { position: null },
    { ...record, zone: [1, 2, 1, 10] },
    { ...record, position: { center_xy: [NaN, 5] } },
  ]) {
    assert.equal(relativePoint(row), null);
    assert.doesNotMatch(zonePlot([row]), /NaN|Infinity|r="10"/);
  }
  assert.equal(call({ preview: 'UNJUDGEABLE' }), '판단 불가');
  assert.equal(evidence({}), '근거 부족');
});

test('Examples remain separate from real clip IDs and cover all three outcomes', () => {
  const samples = Array.from({ length: 14 }, (_, i) => samplePitch(i + 1));
  assert.ok(samples.every((r) => r.sample && r.id.startsWith('sample-')));
  assert.deepEqual(new Set(samples.map(call)), new Set(['STRIKE', 'BALL', '판단 불가']));
});
