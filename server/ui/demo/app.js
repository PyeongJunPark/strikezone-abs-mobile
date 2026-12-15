import { icon } from './icons.js';
import { createPlayer } from './player.js';
import { createUmpire } from './umpire.js';
import {
  call,
  tone,
  evidence,
  locationName,
  zonePlot,
  samplePitch,
  sequence,
  usesPlateEstimate,
  zoneOf,
} from './visualization.js';

// The exported site has neither a judgment server nor its client modules.
const demoOnly = document.documentElement.hasAttribute('data-demo-only');
const desktop = !demoOnly && new URLSearchParams(location.search).get('desktop') === '1';
const filePhone = desktop && new URLSearchParams(location.search).get('videoPhone') === '1';
const api = demoOnly ? null : await import('./api.js');
const calibrationUI = demoOnly ? null : await import('./calibration.js');

const $ = (id) => document.getElementById(id);
const sourceVideo = filePhone ? $('phoneVideo') : null;
let sourceOpen = filePhone;
if (desktop) {
  $('autoHelp').textContent = '포구 후 Space를 한 번 누르면 영상 수신부터 판정까지 진행해요. 폰을 다시 연결해도 해상도가 같으면 마지막 홈플레이트를 사용해요.';
}
const all = (selector) => document.querySelectorAll(selector);
for (const el of all('[data-icon]')) el.outerHTML = icon(el.dataset.icon);
let timer,
  background = false,
  reviewing = false;
function notify(text) {
  clearTimeout(timer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  timer = setTimeout(() => ($('toast').hidden = true), 4800);
}
const player = createPlayer(notify);
const calibration = calibrationUI?.setupCalibration($('analysis'), {
  notify, onUpload, onAnalyze, onSaved: updateSettings,
  onCancelPlate: () => go('live'), onConfirmPlate: confirmPlate,
});
const samples = Array.from({ length: 8 }, (_, i) => samplePitch(8 - i));
const selected = { sample: samples[0], real: null };
let mode = desktop ? 'real' : 'sample',
  page,
  filter = 'all',
  real = [],
  running = false,
  phone = {},
  online = false,
  refreshId = 0;
const savedAutomatic = sessionStorage.getItem('abs.auto');
let automatic = savedAutomatic === null ? desktop : savedAutomatic === 'true';
const umpire = createUmpire(notify);
const savedVoice = localStorage.getItem('abs.voice');
let voice = savedVoice === null ? desktop : savedVoice === 'true';

const current = () => selected[mode];
const list = () => (mode === 'sample' ? samples : real);
const pitchNumber = (r) => '#' + sequence(r.number);
const historyMessage = () =>
  online ? '완료된 분석이 없어요. 영상을 분석하면 여기에 표시됩니다.' : '판정 서버 연결을 기다리고 있어요.';
function pageForHash() {
  const name = location.hash.slice(1);
  if (demoOnly && name === 'analysis') return 'live';
  return ['live', 'analysis', 'records'].includes(name) ? name : 'live';
}
function navigate() {
  page = pageForHash();
  if (page !== 'analysis' && calibration?.isPlateSetup()) calibration.reset();
  if (page !== 'live') {
    player.pause();
    sourceVideo?.pause();
  }
  for (const a of all('[data-tab]')) {
    const active = a.dataset.tab === page;
    a.classList.toggle('active', active);
    if (active) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
    $(a.dataset.tab).hidden = !active;
  }
  if (page === 'records' && mode === 'real') refreshHistory();
  updateView();
  window.scrollTo(0, 0);
}
function go(name) {
  if (pageForHash() === name) navigate();
  else {
    history.pushState(null, '', '#' + name);
    navigate();
  }
}
window.addEventListener('hashchange', navigate);
function changeMode(next) {
  if (demoOnly || next === mode) return;
  sourceVideo?.pause();
  mode = next;
  filter = 'all';
  player.load(current());
  updateView();
  if (mode === 'real') refreshHistory(true);
}
for (const b of all('[data-mode]'))
  b.onclick = (e) => {
    changeMode(b.dataset.mode);
    // A pointer selection shouldn't consume the next Space shortcut.
    if (e.detail) b.blur();
  };

function updateView() {
  for (const b of all('[data-mode]')) b.setAttribute('aria-pressed', b.dataset.mode === mode);
  $('notice').textContent =
    page !== 'analysis' && mode === 'sample'
      ? '예시 모드 · 합성 이미지와 가상 투구 데이터를 이용한 시연입니다.'
      : '단일 카메라의 화면 좌표를 이용한 참고 판정입니다. 실제 홈플레이트 통과 여부는 확정할 수 없습니다.';
  if (page === 'records') renderHistory();
  if (page === 'live') {
    renderDecision(current());
    renderRecent();
    updateCapture();
  }
}
function renderDecision(r) {
  $('decision').className = 'card ' + tone(r);
  $('pitchNo').textContent = r ? 'PITCH ' + sequence(r.number) : 'STANDBY';
  $('verdict').textContent = r ? call(r) : '투구 대기';
  $('verdict').parentElement.classList.toggle('korean', tone(r) === 'unknown');
  $('location').textContent = r ? locationName(r) : '—';
  $('evidence').textContent = r ? evidence(r) : '—';
  $('estimatedZone').hidden = !usesPlateEstimate(r);
  $('zone').innerHTML = zonePlot(r ? [r] : []);
  $('details').disabled = !r;
  $('detailLabel').textContent = r?.sample ? '예시 판정 정보' : '참고 판정 정보';
}
function renderRecent() {
  $('latest').replaceChildren();
  for (const r of list().slice(0, 8)) {
    const button = document.createElement('button');
    button.className = 'pitch ' + tone(r);
    button.setAttribute('aria-pressed', current()?.id === r.id);
    button.innerHTML =
      zonePlot([r], true) + '<span><small>' + pitchNumber(r) + '</small><b>' + call(r) + '</b></span>';
    button.title = pitchNumber(r) + ' · ' + locationName(r);
    button.onclick = () => choose(r);
    $('latest').append(button);
  }
  if (!list().length) emptyLine($('latest'), historyMessage());
}
function emptyLine(el, message) {
  const line = document.createElement('p');
  line.className = 'empty-line';
  line.textContent = message;
  el.append(line);
}
function renderHistory() {
  const records = list();
  const count = (name) => records.filter((r) => tone(r) === name).length;
  const n = count('strike'),
    m = count('ball'),
    u = count('unknown');
  const stats = [
    ['전체 투구', records.length],
    ['스트라이크', n, 'strike'],
    ['볼', m, 'ball'],
    ['판단 불가', u, 'unknown'],
    ['스트라이크율', n + m ? Math.round((100 * n) / (n + m)) + '%' : '—'],
  ];
  $('stats').innerHTML = stats
    .map(
      ([key, value, cls]) =>
        '<div class="' + (cls || '') + '"><small>' + key + '</small><b>' + value + '</b></div>'
    )
    .join('');
  $('stats').title = '스트라이크율은 판단 불가를 제외한 투구 중 스트라이크 비율입니다.';
  $('scatter').innerHTML = zonePlot(records);
  $('logTitle').textContent = mode === 'sample' ? '예시 투구' : '최근 분석 · 최대 30건';
  $('refresh').hidden = mode !== 'real';
  $('rows').replaceChildren();
  $('filters').replaceChildren();
  for (const [key, label] of Object.entries({
    all: '전체',
    strike: '스트라이크',
    ball: '볼',
    unknown: '판단 불가',
  })) {
    const b = document.createElement('button');
    b.textContent = label;
    b.setAttribute('aria-pressed', key === filter);
    b.onclick = () => {
      filter = key;
      renderHistory();
    };
    $('filters').append(b);
  }
  const filtered = records.filter((r) => filter === 'all' || tone(r) === filter);
  for (const r of filtered) {
    const row = document.createElement('button');
    row.className = 'row-item ' + tone(r);
    row.innerHTML =
      '<span class="number">' +
      pitchNumber(r) +
      '</span>' +
      zonePlot([r], true) +
      '<span class="call-name ' +
      tone(r) +
      '">' +
      call(r) +
      '</span><span>' +
      locationName(r) +
      '</span><span class="muted source">' +
      evidence(r) +
      '</span>' +
      icon('chevronRight');
    row.onclick = () => choose(r);
    $('rows').append(row);
  }
  if (!filtered.length) emptyLine($('rows'), records.length ? '조건에 맞는 판정이 없어요.' : historyMessage());
}
// History selections and samples speak on opening. A newly analyzed pitch
// already spoke during analysis, before its replay became available.
function showResult(r, { animate = false, announce = true } = {}) {
  if (filePhone && !r.sample) {
    sourceVideo.pause();
    sourceOpen = false;
  }
  selected[mode] = r;
  player.load(r);
  go('live');
  if (announce && voice) umpire.play(tone(r));
  if (animate && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    if (r.sample) player.toggle();
    $('verdict').animate(
      [
        { opacity: 0, transform: 'scale(1.3)' },
        { opacity: 1, transform: 'scale(1)' },
      ],
      { duration: 340, easing: 'ease-out' }
    );
  }
}
async function choose(r) {
  if (r.sample) return showResult(r);
  if (!background)
    return task('결과를 여는 중', async () => showResult({ ...(await api.getResult(r.id)), number: r.number }));
  if (reviewing) return;
  reviewing = true;
  try {
    const item = await api.getResult(r.id);
    if (background && mode === 'real') showResult({ ...item, number: r.number });
  } catch (e) {
    notify(e.message);
  } finally {
    reviewing = false;
  }
}
function describe(r) {
  if (r.sample) return r.reason + '. 시연용 사진에 가상의 공 궤적을 그렸어요.';
  const reasons = {
    missing_stable_stance: desktop ? '준비 자세를 확인하지 못했어요. 타자 영역이나 대체 높이를 지정해 주세요.' : '준비 자세를 확인하지 못했어요. 준비 프레임이나 대체 높이를 직접 지정해 주세요.',
    no_ball_observations: desktop ? '공 궤적을 찾지 못했어요. 영상의 첫 6초 안에 투구가 보이는지 확인하세요.' : '판정에 사용할 공 궤적을 찾지 못했어요. 투구 시작 프레임과 투수 영역을 확인하세요.',
    tracking_discontinuity_prediction_unavailable: '공 추적이 끊겨 도착 위치를 추정할 수 없어요.',
    closest_observation_to_receiver: '포수 주변에 가장 가까운 관측 위치를 사용했어요.',
    trajectory_prediction_after_early_loss: '공을 놓친 뒤 궤적과 공의 크기로 도착 위치를 예측했어요.',
    offscreen_prediction: '공의 예상 위치가 화면 밖에 있어 볼로 추정했어요.',
    disappearance_near_receiver: '포수 부근에서 공이 사라지기 직전의 위치를 사용했어요.',
    slowdown_near_receiver: '포수 부근에서 공이 느려지기 직전의 위치를 사용했어요.',
  };
  return reasons[r.reason] || '공의 이동 경로와 비행이 끝난 것으로 추정되는 지점을 기준으로 비교했어요.';
}
$('details').onclick = () => {
  const r = current();
  if (!r) return;
  const body = $('detailBody');
  body.replaceChildren();
  const pairs = [
    ['판정', call(r) + (r.sample ? ' · 예시' : ' · 참고')],
    ['위치', locationName(r)],
    ['근거', evidence(r)],
  ];
  if (!r.sample) {
    const heights = {
      manual: '수동 높이',
      manual_fallback: '대체 높이',
      plate_estimate: '홈플레이트 너비로 추정',
      batter_pose: '타자 관절',
      pose_median: '관절 중앙값',
    };
    pairs.push(['존 높이', zoneOf(r) ? heights[r.zone_session?.height_source] || '미확인' : '미확인']);
    const search = r.ball_search;
    if (search?.mode === 'recent' || search?.mode === 'expanded') {
      const scope = search.mode === 'recent' ? '최근 2.5초' : '전체 구간으로 확장';
      pairs.push(['공 검출', `${scope} · ${search.detected_frames}프레임`]);
    }
    const stance = r.zone_session;
    if (desktop && stance?.lock_reason === 'sustained_pose_motion' && stance.stable_frame_range) {
      const [first, last] = stance.stable_frame_range;
      pairs.push(['고정한 자세', `F${first}–${last} · 움직임 직전`], ['움직임 감지', `F${stance.motion_start_frame}`]);
    }
    if (r.confidence)
      pairs.push(['판정 신뢰도', { low: '낮음', medium: '보통', high: '높음' }[r.confidence] || r.confidence]);
    if (r.boundary_hit) pairs.push(['경계 처리', '허용 범위 내 스트라이크']);
  }
  if (r.position)
    pairs.push(
      ['사용 프레임', Number(r.position.frame_index).toFixed(1)],
      ['공 중심 (px)', r.position.center_xy.map((v) => v.toFixed(1)).join(', ')]
    );
  if (r.metadata) pairs.push(['원본 해상도', r.metadata.width + ' × ' + r.metadata.height]);
  const dl = document.createElement('dl');
  for (const [name, value] of pairs) {
    const dt = document.createElement('dt'),
      dd = document.createElement('dd');
    dt.textContent = name;
    dd.textContent = value;
    dl.append(dt, dd);
  }
  const p = document.createElement('p');
  p.textContent = describe(r);
  if (usesPlateEstimate(r)) p.textContent += ' 타자 자세를 확인할 수 없어 홈플레이트 앞변 너비로 존 높이를 추정했어요.';
  body.append(dl, p);
  $('json').hidden = !!r.sample;
  if (!r.sample) $('json').href = '/media/' + r.id + '/result.json';
  $('detailDialog').showModal();
};

let statusPending = false, statusChecked = false;
async function updateInference() {
  const badge = $('compute'), info = $('computeInfo');
  try {
    const state = await api.inferenceStatus();
    const gpu = state.device.startsWith('GPU');
    const active = Object.keys(state.executed).length > 0;
    const preparing = state.warmup === 'running';
    badge.textContent = preparing ? (gpu ? 'GPU 준비 중' : 'CPU 준비 중')
      : gpu ? (active ? 'GPU 가속' : 'GPU 준비') : 'CPU';
    badge.classList.toggle('gpu', gpu);
    const note = preparing ? '공과 타자 자세 모델을 미리 준비하고 있어요.' :
      state.warmup === 'failed' ? '첫 분석에서 모델 준비를 다시 시도해요.' :
      state.fallback ? 'GPU 실행에 실패해 CPU로 전환했어요.' :
      state.ball_requests === 2 ? '공 검출 병렬 처리' :
      active ? '최근 모델 실행 장치' : '분석에 사용할 장치';
    badge.title = info.textContent = `${note} · ${state.name} · ${state.runtime}`;
    badge.hidden = info.hidden = false;
  } catch {
    badge.hidden = info.hidden = true;
  }
}
async function pollPhone() {
  if (demoOnly || statusPending) return;
  statusPending = true;
  if (desktop) updateInference();
  const wasOnline = online;
  try {
    phone = await api.phoneStatus();
    online = true;
  } catch {
    online = false;
    phone = {};
  } finally {
    statusPending = false;
    statusChecked = true;
  }
  $('connectionLabel').textContent = phone.connected
    ? '스마트폰 연결됨'
    : phone.enabled
      ? '스마트폰 대기'
      : '스마트폰 미연결';
  $('connection').classList.toggle('ready', !!phone.connected);
  updateCapture();
  if ($('settings').open) updateSettings();
  if (!wasOnline && online && mode === 'real') refreshHistory(true);
}
function desktopStatus() {
  if (!statusChecked) return ['서버 준비 중', '판정 서버와 스마트폰 수신기를 확인하고 있어요.'];
  if (!online) return ['서버 연결 대기', '판정 서버에 다시 연결하는 중이에요.'];
  if (filePhone) {
    const hint = !sourceOpen ? 'Space를 누르면 원본 영상을 이어서 재생해요.'
      : !calibration.hasPlate() ? '홈플레이트를 설정하거나, 영상을 재생한 뒤 포구 직후 Space를 누르세요.'
      : '포구 직후 Space를 누르면 직전 4.5초를 가져와요.';
    return ['영상 입력', hint];
  }
  if (!phone.enabled) return phone.error
    ? ['수신기 오류', phone.error]
    : ['영상 업로드 전용', '스마트폰 수신기가 꺼져 있어요. 저장한 영상은 분석할 수 있어요.'];
  if (phone.busy) return ['영상 수신 중', '스마트폰에서 직전 투구 영상을 가져오고 있어요.'];
  if (phone.connected) {
    const hint = !automatic
      ? '포구 직후 Space 키로 직전 약 4.5초를 가져오세요.'
      : calibration.hasPlate()
        ? '포구 후 Space 한 번으로 영상 수신부터 판정까지 진행해요.'
        : '홈플레이트 설정에서 첫 투구 전에 위치를 지정하세요.';
    return ['스마트폰 연결됨', hint];
  }
  return ['스마트폰 연결 대기', phone.error || '같은 Wi-Fi에서 스트존 앱에 노트북 IP를 입력하고 연결하세요.'];
}
function updateDesktopLink() {
  $('desktopLink').hidden = mode !== 'real';
  const [label, hint] = desktopStatus();
  $('connectionLabel').textContent = label;
  $('desktopAddress').hidden = !filePhone && (!phone.enabled || !phone.host);
  $('desktopIP').textContent = filePhone ? '전체 영상' : phone.host || '';
  if ($('desktopHint').textContent !== hint) $('desktopHint').textContent = hint;
  $('desktopHint').classList.toggle('warning', !!phone.error);
  const needsSetup = automatic && phone.connected && !calibration.hasPlate();
  const plateLabel = calibration.hasPlate() ? '홈플레이트 수정' : '홈플레이트 설정';
  $('plateSetupLabel').textContent = plateLabel;
  $('plateSetup').classList.toggle('first', !calibration.hasPlate());
  $('plateSetup').disabled = running || !!phone.busy;
  $('edit').textContent = plateLabel;
  $('edit').disabled = running || !phone.connected || !!phone.busy;
  $('desktopAuto').classList.toggle('enabled', automatic && !needsSetup);
  $('desktopAutoLabel').textContent = !automatic ? '자동 분석 꺼짐' : needsSetup ? '자동 분석 · 첫 보정' : '자동 분석 켜짐';
  if (mode !== 'real' || current()) return;
  $('emptyTitle').textContent = label;
  $('emptyText').textContent = phone.connected
    ? needsSetup
      ? '홈플레이트는 처음 한 번만 지정하면 돼요. 다음 투구부터는 자동으로 분석해요.'
      : '투구 영상이 도착하면 스트라이크존과 공의 궤적을 확인할 수 있어요.'
    : online
      ? '스마트폰 대신 노트북에 저장된 투구 영상으로도 분석할 수 있어요.'
      : '연결되면 스마트폰 영상과 저장한 파일을 분석할 수 있어요.';
}
function updateCapture() {
  const sample = mode === 'sample';
  if (filePhone) {
    const preview = !sample && sourceOpen;
    $('phonePreview').hidden = !preview;
    $('player').hidden = preview;
  }
  const oneKey = desktop && automatic && calibration.hasPlate();
  $('capture').disabled = running || (!sample && !!phone.busy);
  $('captureText').textContent = sample
    ? '다음 투구 시연'
    : phone.busy
      ? '수신 중'
      : !phone.connected
        ? '연결 정보 확인'
        : oneKey ? '가져와서 바로 판정' : '투구 영상 가져오기';
  $('capture').querySelector('kbd').hidden = !sample && !phone.connected;
  if (filePhone && !sample && phone.connected && !phone.busy) {
    $('captureText').textContent = !sourceOpen ? '원본 영상 이어보기'
      : sourceVideo.ended ? '처음부터 재생'
      : sourceVideo.paused ? '원본 영상 재생' : oneKey ? '지금 판정하기' : '직전 투구 가져오기';
  }
  if (desktop) updateDesktopLink();
  else if (!sample && !current()) {
    $('emptyTitle').textContent = phone.connected
      ? '스마트폰 연결 완료'
      : online
        ? '투구 영상을 기다리고 있어요'
        : '판정 서버 연결 대기';
    $('emptyText').textContent = phone.connected
      ? '포구 후 Space 키를 눌러 직전 약 4.5초의 영상을 가져오세요.'
      : online
        ? '스마트폰을 연결하거나 저장한 영상을 직접 올려 주세요.'
        : '노트북에서 판정 서버를 시작하면 실제 영상을 분석할 수 있어요.';
  }
}
async function refreshHistory(selectLatest = false, report = false) {
  const id = ++refreshId;
  try {
    const data = await api.history();
    if (id !== refreshId) return;
    real = data.map((r, i) => ({ ...r, number: data.length - i }));
    online = true;
    const match = real.find((r) => r.id === selected.real?.id);
    if (match) selected.real.number = match.number;
    if (selectLatest && real.length && !selected.real) {
      const r = await api.getResult(real[0].id);
      if (id !== refreshId) return;
      selected.real = { ...r, number: real[0].number };
      if (mode === 'real') player.load(selected.real);
    }
    if (mode === 'real') updateView();
    if (report) notify('판정 기록을 새로고침했어요.');
  } catch (e) {
    if (report) notify(e.message);
  }
}
$('refresh').onclick = () => refreshHistory(false, true);
function progress(message) {
  $('progress').textContent = message;
  const ratio = message.match(/(\d+)\s*\/\s*(\d+)$/);
  $('stageMeter').hidden = !ratio || +ratio[2] === 0;
  if (!$('stageMeter').hidden) $('meter').value = +ratio[1] / +ratio[2];
}
function busyScreen(visible) {
  $('busy').hidden = !visible;
  document.querySelector('main').inert = visible;
  document.querySelector('header').inert = visible;
  $('restoreWait').hidden = !background;
  updateCapture();
}
$('viewRecords').onclick = () => {
  background = true;
  busyScreen(false);
  go('records');
};
$('restoreWait').onclick = () => {
  player.pause();
  background = false;
  busyScreen(true);
};
async function task(message, work) {
  if (running) return notify('진행 중인 분석이 끝난 뒤 다시 시도해 주세요.');
  running = true;
  $('waitInfo').hidden = true;
  player.pause();
  busyScreen(true);
  $('busyHelp').textContent = '이 창을 열어 두세요.';
  progress(message);
  try {
    await work();
  } catch (e) {
    notify(e.message);
  } finally {
    running = false;
    background = false;
    busyScreen(false);
  }
}
async function openClip(meta, title, options) {
  mode = 'real';
  filter = 'all';
  player.load(current());
  go('analysis');
  await calibration.open(meta, title, options);
}

// One explicit capture for setup. Never run automatic analysis on this clip.
async function openPlate() {
  if (running || phone.busy) return;
  if (!phone.connected) return openSettings();
  if (filePhone && (sourceVideo.readyState < 2 || sourceVideo.seeking))
    return notify('원본 영상이 준비되면 다시 눌러 주세요.');
  $('settings').close();
  sourceVideo?.pause();
  await task('홈플레이트 설정 화면 준비 중', async () => {
    const meta = await api.capturePhone(sourceVideo?.currentTime ?? null, true);
    await openClip(meta, filePhone ? '원본 영상 · 현재 화면' : '스마트폰 촬영 영상', { plateOnly: true });
  });
}
async function confirmPlate() {
  if (running || !calibration.isPlateSetup()) return;
  await task('홈플레이트 저장 중', async () => {
    if (!(await calibration.savePlate())) return;
    if (filePhone) sourceOpen = true;
    go('live');
    notify('홈플레이트를 저장했어요. 다음 투구부터 적용돼요.');
  });
}
function onUpload(file) {
  return task('영상 업로드 중', async () => openClip(await api.upload(file, progress), file.name));
}
async function analyze(config, onAccepted) {
  $('busyHelp').textContent = '결과 영상이 생성되면 자동으로 열립니다.';
  progress('분석 대기 중');
  $('waitInfo').hidden = false;
  const began = performance.now();
  function tick() {
    const seconds = Math.round((performance.now() - began) / 1000);
    const stamp = Math.floor(seconds / 60) + ':' + sequence(seconds % 60);
    $('timer').textContent = '경과 시간  ' + stamp;
    $('restoreWait').querySelector('span').textContent = $('progress').textContent + ' · ' + stamp;
  }
  tick();
  const clock = setInterval(tick, 1000);
  let result;
  try {
    result = await api.submit(config, progress, onAccepted, (decision) => {
      if (voice) umpire.play(tone(decision));
      progress(call(decision));
      $('busyHelp').textContent = usesPlateEstimate(decision)
        ? '홈플레이트 너비로 존을 추정했어요. 결과 영상이 준비되면 자동으로 열려요.'
        : '판정이 끝났어요. 결과 영상이 준비되면 자동으로 열려요.';
      tick();
    });
  } finally {
    clearInterval(clock);
    if (desktop) updateInference();
  }
  background = false;
  document.querySelector('dialog[open]')?.close();
  mode = 'real';
  filter = 'all';
  await refreshHistory();
  const n = real.find((r) => r.id === result.id)?.number ?? real.length + 1;
  if (!real.some((r) => r.id === result.id)) real.unshift({ ...result, number: n });
  showResult({ ...result, number: n }, { animate: true, announce: false });
}
function onAnalyze(config, onAccepted) {
  return task('투구 분석 중', () => analyze(config, onAccepted));
}
async function capture() {
  if (running) return;
  if (mode === 'sample') {
    const next = samplePitch(samples[0].number + 1);
    samples.unshift(next);
    showResult(next, { animate: true });
    return;
  }
  if (!phone.connected) return openSettings();
  if (phone.busy) return;
  if (filePhone) {
    if (!sourceOpen || sourceVideo.paused) {
      player.pause();
      sourceOpen = true;
      if (sourceVideo.ended) sourceVideo.currentTime = 0;
      updateCapture();
      return sourceVideo.play().catch(() => notify('원본 영상을 재생할 수 없어요.'));
    }
    if (sourceVideo.seeking || sourceVideo.readyState < 2) return notify('영상 이동이 끝나면 다시 눌러 주세요.');
    sourceVideo.pause();
  }
  await task(filePhone ? '직전 투구 가져오는 중' : '스마트폰 영상 수신 중', async () => {
    if (filePhone && document.fullscreenElement === sourceVideo) await document.exitFullscreen();
    const meta = await api.capturePhone(sourceVideo?.currentTime ?? null);
    await openClip(meta, filePhone ? '원본 영상 · 직전 투구' : '스마트폰 촬영 영상');
    const saved = calibration.savedConfig(meta);
    if (!automatic || !saved) return;
    if (desktop) {
      await analyze({ ...saved, id: meta.id, trigger_frame: 0, trigger_source: 'first_frame', reference_frame: null });
      return;
    }
    if (!saved.pitcher_roi) return;
    progress('투구 시작 후보 확인 중');
    const start = await api.suggestStart(meta, saved);
    if (!Number.isInteger(start?.trigger_frame)) {
      notify(start?.reason || '시작점을 직접 지정하세요.');
      return;
    }
    await analyze({
      ...saved,
      id: meta.id,
      trigger_frame: start.trigger_frame,
      trigger_source: 'pitcher_motion',
      reference_frame: null,
    });
  });
}
$('capture').onclick = capture;
document.addEventListener('keydown', (e) => {
  if (
    e.code !== 'Space' ||
    e.metaKey ||
    e.altKey ||
    e.ctrlKey ||
    (page !== 'live' && !(desktop && page === 'analysis' && !$('cal-editor').hidden)) ||
    running ||
    document.querySelector('dialog[open]')
  )
    return;
  if (e.target.closest('input,textarea,select,[contenteditable]')) return;
  if (e.target.closest('button,a') && e.target.matches(':focus-visible') &&
      e.target !== $('capture') && e.target !== $('cal-analyze')) return;
  e.preventDefault();
  if (e.repeat) return;
  if (page === 'analysis') $(calibration.isPlateSetup() ? 'cal-plate-confirm' : 'cal-analyze').click();
  else if (document.fullscreenElement && document.fullscreenElement !== sourceVideo) player.toggle();
  else if (mode === 'sample' || phone.connected) capture();
});

function updateVoice() {
  $('voice').checked = voice;
  $('sound').setAttribute('aria-pressed', voice);
  $('sound').title = voice ? '음성 출력 끄기' : '음성 출력 켜기';
  $('sound').setAttribute('aria-label', $('sound').title);
  $('sound').innerHTML = icon(voice ? 'speaker' : 'muted');
}
function setVoice(value) {
  voice = !!value;
  localStorage.setItem('abs.voice', voice);
  updateVoice();
  if (!voice) umpire.stop();
}
$('sound').onclick = () => {
  setVoice(!voice);
  notify(voice ? '음성 안내를 켰어요.' : '음성 안내를 껐어요.');
};
$('voice').onchange = (e) => setVoice(e.target.checked);
for (const button of all('[data-call-preview]')) {
  button.onclick = () => umpire.play(button.dataset.callPreview);
}
$('auto').onchange = (e) => {
  automatic = e.target.checked;
  sessionStorage.setItem('abs.auto', automatic);
  if (desktop) updateDesktopLink();
};
function updateSettings() {
  if (desktop) updateDesktopLink();
  $('auto').checked = automatic;
  $('clearSaved').disabled = !calibration.hasSaved() && !calibration.hasPlate();
  $('savedInfo').textContent = calibration.hasSaved()
    ? '구도가 저장돼 있어요. 카메라를 옮겼다면 초기화하고 홈플레이트를 다시 지정하세요.'
    : calibration.hasPlate()
      ? '저장된 홈플레이트는 같은 해상도의 스마트폰 영상에 자동으로 표시돼요. 카메라를 옮겼다면 초기화하세요.'
      : '스마트폰 영상에서 분석을 시작하거나 구도를 저장하면 홈플레이트 위치를 기억해요.';
  if (desktop) {
    $('savedInfo').textContent = !phone.connected ? '스마트폰을 연결하면 홈플레이트를 설정할 수 있어요.'
      : '자동 분석을 끄지 않고도 홈플레이트 위치만 설정하거나 수정할 수 있어요.';
  }
  $('modeBtn').textContent = mode === 'sample' ? '실제 영상으로 전환' : '예시 모드로 전환';
  const status = document.createElement('p');
  status.textContent = phone.enabled
    ? (phone.connected ? '연결됨' : '연결 대기') +
      ' · 앱에 입력할 노트북 IP ' +
      phone.host +
      ' (TCP ' +
      phone.port +
      ')' +
      (phone.error ? ' · ' + phone.error : '')
    : online
      ? '업로드 전용 서버입니다. 폰 수신 기능을 켜려면 연결용 서버를 실행하세요.'
      : '판정 서버가 꺼져 있어요. 노트북에서 판정 서버를 실행하고 폰과 같은 Wi-Fi에 연결하세요.';
  if (desktop && !phone.enabled) status.textContent = desktopStatus()[1];
  if (filePhone) status.textContent = '스마트폰 대신 전체 영상을 사용해요. 이 창의 설정과 기록은 창을 닫으면 사라져요.';
  $('phoneInfo').replaceChildren(status);
}
function openSettings() {
  if (demoOnly) return;
  player.pause();
  sourceVideo?.pause();
  updateSettings();
  $('settings').showModal();
  pollPhone();
}
$('modeBtn').onclick = () => {
  $('settings').close();
  changeMode(mode === 'sample' ? 'real' : 'sample');
  go('live');
};
$('edit').onclick = () => {
  if (desktop) return openPlate();
  $('settings').close();
  go('analysis');
};
$('clearSaved').onclick = async () => {
  await calibration.clearSaved();
  updateSettings();
};
$('connection').onclick = $('settingsBtn').onclick = openSettings;
if (desktop) {
  $('desktopAuto').onclick = openSettings;
  $('plateSetup').onclick = openPlate;
}
if (filePhone) {
  $('desktopAddress').innerHTML = icon('video') + '영상 입력 <strong id="desktopIP">전체 영상</strong>';
  $('autoHelp').textContent = '홈플레이트를 지정한 뒤 영상 재생 중 Space를 누르면 해당 투구를 분석해요.';
  sourceVideo.onplay = sourceVideo.onpause = sourceVideo.onended = updateCapture;
  sourceVideo.onerror = () => notify('원본 영상을 불러올 수 없어요. 영상 파일을 확인하세요.');
  sourceVideo.src = '/video-phone.mp4';
}
$('guideBtn').onclick = () => {
  player.pause();
  $('guide').showModal();
};
for (const b of all('[data-close]')) b.onclick = () => b.closest('dialog').close();
updateVoice();
player.load(current());
navigate();
if (!demoOnly) {
  pollPhone();
  const pollWhenVisible = () => {
    if (!document.hidden) pollPhone();
  };
  setInterval(pollWhenVisible, 3500);
  document.addEventListener('visibilitychange', pollWhenVisible);
}
