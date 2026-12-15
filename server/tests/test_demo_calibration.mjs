// node --test server/tests/test_demo_calibration.mjs
import assert from 'node:assert/strict';
import test from 'node:test';

const clip = {
  id: 'a'.repeat(32),
  source: 'phone',
  connection_id: 'A',
  width: 1280,
  height: 720,
  frames: 120,
  fps: 30,
};
const noop = () => {};

// Exercise the same handlers the demo uses, without media files or a phone.
async function mount(t, desktop = true, remembered = null) {
  const data = new Map();
  const storage = {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
    removeItem: (key) => data.delete(key),
  };
  const globals = {
    location: { search: desktop ? '?desktop=1' : '' },
    sessionStorage: storage,
    localStorage: storage,
    window: { devicePixelRatio: 1.25 },
    Image: class {
      async decode() {}
    },
    ResizeObserver: class {
      observe() {}
    },
  };
  for (const [key, value] of Object.entries(globals)) {
    const prev = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, value });
    t.after(() => (prev ? Object.defineProperty(globalThis, key, prev) : delete globalThis[key]));
  }
  const writes = [],
    requests = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/plate-memory');
    if (!options.method) return Response.json(remembered);
    writes.push(JSON.parse(options.body));
    return Response.json({ ok: true });
  });
  const nodes = {};
  const node = (id) =>
    (nodes[id] ??= {
      style: {},
      focus: noop,
      setPointerCapture: noop,
      addEventListener(name, cb) {
        this[name] = cb;
      },
      getContext: () =>
        new Proxy({}, { get: (_, key) => (key === 'measureText' ? () => ({ width: 50 }) : noop) }),
      getBoundingClientRect: () => ({ left: 20, top: 10, width: 640, height: 360 }),
    });
  const root = { querySelector: (selector) => node(selector.slice(5)), querySelectorAll: () => [] };
  const { setupCalibration } = await import(`../ui/demo/calibration.js?desktop=${desktop}`);
  const cal = setupCalibration(root, {
    notify: noop,
    onAnalyze: (config, accept) => requests.push({ config, accept }),
  });
  await cal.open(clip);
  const click = (x, y) => {
    const e = { isPrimary: true, pointerId: 1, button: 0, clientX: x + 20, clientY: y + 10 };
    node('view').onpointerdown(e);
    node('view').onpointerup(e);
  };
  return { cal, node, requests, writes, click };
}

test('Desktop uses the first frame after seeking and keeps only accepted phone points', async (t) => {
  const { cal, node, requests, writes, click } = await mount(t);
  await node('next').onclick();
  node('view').wheel({ deltaY: -100, clientX: 320, clientY: 310, preventDefault: noop });
  click(300, 300);
  click(350, 300);
  node('analyze').onclick();
  const { config, accept } = requests[0];
  assert.equal(config.trigger_frame, 0);
  assert.equal(config.trigger_source, 'first_frame');
  assert.equal(config.reference_frame, null);
  assert.equal(config.pitcher_roi, null);
  assert.deepEqual(config.plate_points, [
    [600, 600],
    [680, 600],
  ]);
  assert.equal(writes.length, 0);
  await accept();
  assert.deepEqual(writes, [
    { width: 1280, height: 720, plate_points: config.plate_points, plate_corners: null },
  ]);
  assert.equal(cal.hasCamera('A'), true);
  assert.deepEqual(cal.savedConfig(clip).plate_points, config.plate_points);
  await node('save').onclick();
  assert.equal(cal.hasCamera('A'), true);
  assert.equal(cal.hasCamera('B'), false);
  assert.deepEqual(cal.savedConfig(clip).plate_points, config.plate_points);
  const other = { ...clip, connection_id: 'B' };
  await cal.open(other);
  assert.deepEqual(cal.savedConfig(other).plate_points, config.plate_points);
  assert.equal(cal.savedConfig(other).pitcher_roi, null);
  assert.equal(cal.savedConfig(other).manual_height, null);
  assert.equal(cal.savedConfig({ ...clip, width: 720, height: 1280 }), null);
  assert.equal(cal.savedConfig({ ...clip, source: 'upload' }), null);
  assert.equal(node('plate-badge').hidden, false);
  node('analyze').onclick();
  const pending = requests[1];
  await cal.open({ ...clip, width: 720, height: 1280 });
  assert.equal(node('plate-badge').hidden, true);
  assert.equal(node('limit').hidden, true);
  await cal.open({ ...clip, source: 'upload', frames: 181 });
  assert.equal(node('limit').hidden, false);
  assert.equal(node('plate-badge').hidden, true);
  await cal.clearSaved();
  await pending.accept();
  assert.equal(cal.hasCamera('A'), false);
  assert.equal(cal.hasPlate(), false);
  assert.equal(writes.at(-1), null);
});

test('Desktop can analyze the next phone clip after restarting with only the plate file', async (t) => {
  const plate = { width: 1280, height: 720, plate_points: [[560, 600], [650, 600]], plate_corners: null };
  const { cal, writes } = await mount(t, true, plate);
  assert.equal(cal.hasSaved(), false);
  const next = { ...clip, connection_id: 'C' };
  assert.deepEqual(cal.savedConfig(next), {
    plate_points: plate.plate_points,
    plate_corners: null,
    pitcher_roi: null,
    batter_roi: null,
    manual_height: null,
    fallback_height: null,
  });
  assert.equal(writes.length, 0);
  await cal.clearSaved();
  assert.equal(cal.savedConfig(next), null);
});

test('Ordinary web still requires a manually selected or suggested start', async (t) => {
  const { cal, node, requests, click } = await mount(t, false);
  await cal.open({ ...clip, frames: 181 });
  assert.equal(node('limit').hidden, true);
  click(300, 300);
  click(350, 300);
  node('analyze').onclick();
  assert.equal(requests.length, 0);
  await node('next').onclick();
  node('start').onclick();
  node('analyze').onclick();
  assert.equal(requests[0].config.trigger_frame, 1);
  assert.equal(requests[0].config.trigger_source, 'manual');
});
