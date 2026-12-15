// Exercise the phone controls with the same lightweight DOM approach as test_fixed_zone_page.js.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ui = name => fs.readFileSync(path.join(__dirname, '../ui', name), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));

async function page() {
  const elements = {}, events = {}, calls = [];
  function element() {
    return {checked:false, classList:{toggle(){}}, querySelectorAll:() => [],
      scrollIntoView(){}, replaceChildren(){}, append(){}, pause(){}, blur(){}};
  }
  for (const [,id] of ui('judgment.html').matchAll(/id="(\w+)"/g)) elements[id] = element();
  elements.canvas.getContext = () => new Proxy({}, {get:() => () => {}});
  elements.canvas.getBoundingClientRect = () => ({left:0, top:0, width:640, height:360});
  const clip = {source:'phone', width:640, height:360, frames:135, fps:30, connection_id:'A'};
  const suggestion = {trigger_frame:63, reason:'동작 감지'};
  const responses = {
    '/api/phone/status':{enabled:true, connected:true, host:'127.0.0.1'},
    '/api/history':[], '/api/pitch-start':suggestion,
    '/api/analyze':{job:'test'},
    '/api/jobs/test':{status:'done', preview:'UNJUDGEABLE', zone_session:{height_source:'manual'}}
  };
  const ctx = vm.createContext({
    document:{
      getElementById:id => elements[id], createElement:element,
      addEventListener:(key, fn) => { events[key] = fn; }
    },
    Image:class { async decode() {} }, setTimeout(){},
    async fetch(url, opts) {
      calls.push({url, data:opts?.body && JSON.parse(opts.body)});
      const data = url === '/api/phone/capture' ? {...clip, id:String(calls.length)} : responses[url];
      if (!data) throw Error(url);
      return {ok:true, json:async () => data};
    }
  });
  vm.runInContext(ui('judgment.js'), ctx);
  await tick();
  const capture = async () => { elements.capture.onclick(); await tick(); };
  function space(focused = false, repeat = false) {
    events.keydown({code:'Space', target:{closest:() => focused}, repeat, preventDefault(){}});
  }
  async function calibrate() {
    await capture();
    elements.setStart.onclick();
    elements.setReference.onclick();
    for (const mode of ['plate','pitcher']) {
      elements.mode.value = mode;
      elements.canvas.onclick({clientX:40,clientY:50});
      elements.canvas.onclick({clientX:100,clientY:160});
    }
    elements.reuse.checked = true;
    elements.reuse.onchange();
    assert.equal(elements.auto.disabled, false);
    elements.auto.checked = true;
  }
  return {elements, space, capture, calibrate, clip, suggestion,
          requests:url => calls.filter(c => c.url === url)};
}

test('Space ignores held keys, focused controls and a second in-flight request', async () => {
  const p = await page();
  p.space(true); p.space(false,true);
  assert.equal(p.requests('/api/phone/capture').length, 0);
  p.space(); p.space();
  await tick();
  assert.equal(p.requests('/api/phone/capture').length, 1);
  assert.equal(p.elements.setup.hidden, false);
});

test('reuse preserves geometry but never reuses a frame from the previous pitch', async () => {
  const p = await page();
  await p.calibrate();
  await p.capture();
  const {data} = p.requests('/api/analyze')[0];
  assert.deepEqual(data.plate_points, [[40,50],[100,160]]);
  assert.equal(data.trigger_frame, 63);
  assert.equal(data.trigger_source, 'pitcher_motion');
  assert.equal(data.reference_frame, null);
  assert.equal(p.elements.result.hidden, false);
});

test('failed motion detection requires manual correction and never submits a stale frame', async () => {
  const p = await page();
  await p.calibrate();
  p.suggestion.trigger_frame = null;
  await p.capture();
  await p.elements.analyze.onclick();
  assert.equal(p.requests('/api/analyze').length, 0);
  assert.equal(p.elements.result.hidden, true);
  p.elements.setStart.onclick();
  await p.elements.analyze.onclick();
  assert.equal(p.requests('/api/analyze')[0].data.trigger_source, 'manual');
});

test('a new connection or image size invalidates saved calibration', async () => {
  for (const change of [{connection_id:'B'}, {height:640,width:360}]) {
    const p = await page();
    await p.calibrate();
    Object.assign(p.clip, change);
    await p.capture();
    assert.equal(p.elements.reuse.checked, false);
    assert.equal(p.elements.auto.checked, false);
    assert.equal(p.elements.reuse.disabled, true);
    assert.equal(p.requests('/api/pitch-start').length, 0);
    assert.equal(p.requests('/api/analyze').length, 0);
  }
});
