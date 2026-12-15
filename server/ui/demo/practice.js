import { icon } from './icons.js';
import { createUmpire } from './umpire.js';
import { tone, zonePlot, locationName, usesPlateEstimate } from './visualization.js';

const $ = (id) => document.getElementById(id);
for (const el of document.querySelectorAll('[data-icon]')) el.outerHTML = icon(el.dataset.icon);
const video = $('video'), replay = $('replay'), review = $('review');
const umpire = createUmpire(notify);
const labels = { strike: '스트라이크', ball: '볼', unknown: '판단 불가' };
let sources = [], seconds = 4.5, source = 0, cues = [], active = -1;
let ready = false, busy = false, audible = true, job = null, request = 0;
let toastTimer, lastPitch = -1, speed = 1;

function notify(text) {
  clearTimeout(toastTimer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => ($('toast').hidden = true), 3500);
}

function clock(value) {
  const n = Math.max(0, Math.floor(value || 0));
  return [Math.floor(n / 60), n % 60].map((v) => String(v).padStart(2, '0')).join(':');
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, {
      cache: 'no-store',
      signal: AbortSignal.timeout(body ? 30000 : 10000),
      ...(body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
    });
  } catch {
    throw new Error('판정 서버에 연결할 수 없어요. 잠시 후 다시 시도하세요.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new Error(data?.error || '서버 응답을 확인할 수 없어요.');
  return data;
}

function sound() {
  if (!audible) umpire.stop();
  $('sound').setAttribute('aria-pressed', String(audible));
  $('sound').title = audible ? '판정 음성 끄기' : '판정 음성 켜기';
  $('sound').innerHTML = icon(audible ? 'speaker' : 'muted') + (audible ? '판정 음성 켜짐' : '판정 음성 꺼짐');
}
$('sound').onclick = () => { audible = !audible; sound(); };

function update() {
  const locked = !ready || busy;
  const playing = ready && !video.paused && !video.ended;
  document.body.dataset.mode = busy ? 'busy' : playing ? 'playing' : 'paused';
  $('state').textContent = !ready ? '준비 중' : busy ? '판정 중' : playing ? '재생 중' : video.ended ? '재생 완료' : '일시 정지';
  $('source').disabled = !sources.length || busy;
  for (const id of ['action', 'play', 'seek', 'speed', 'retry']) $(id).disabled = locked;
  for (const button of $('cues').children) button.disabled = locked;
  $('prev').disabled = locked || active <= 0;
  $('next').disabled = locked || active >= cues.length - 1;
  const label = playing ? '판정 없이 일시 정지' : '영상 재생';
  $('play').title = label;
  $('play').setAttribute('aria-label', label);
  $('play').innerHTML = icon(playing ? 'pause' : 'play');
  const decide = playing || (video.ended && active !== lastPitch);
  const action = !ready ? '영상 준비 중' : busy ? '투구 분석 중' : decide ? '포구 직후 판정하기'
    : video.ended ? '처음부터 재생' : video.currentTime > (cues[active]?.start || 0) + 0.1 ? '계속 재생' : '영상 재생';
  $('actionText').innerHTML = icon(busy ? 'scan' : decide ? 'pitch' : 'play') + action;
}

function selectCue(index) {
  if (active === index) return;
  active = index;
  $('cueName').textContent = cues[index].label;
  for (const [i, button] of Array.from($('cues').children).entries()) {
    button.setAttribute('aria-current', String(i === index));
  }
  $('cues').children[index].scrollIntoView({ block: 'nearest', inline: 'nearest' });
  update();
}

function tick() {
  if (!ready) return;
  const time = video.currentTime;
  $('seek').value = time;
  $('time').textContent = clock(time);
  $('seek').setAttribute('aria-valuetext', clock(time));
  // Use the actual playback position even when the user scrubbed across several pitches.
  selectCue(Math.max(0, cues.findLastIndex((cue) => cue.start <= time + 0.001)));
}

function resetResult() {
  job = null;
  $('tag').textContent = '';
  $('elapsed').textContent = $('position').textContent = '—';
  $('verdict').textContent = '판정 대기';
  $('verdict').dataset.tone = '';
  $('zone').innerHTML = zonePlot([]);
  $('detail').textContent = `포구 직후 Space를 누르면 직전 ${seconds}초를 분석해요.`;
  $('original').disabled = $('analysis').disabled = true;
  $('analysisText').textContent = '분석 영상';
}

function loadError(message) {
  ready = false;
  $('load').hidden = $('reload').hidden = false;
  $('loadMessage').textContent = message;
  update();
}

function choose(index) {
  if (busy) return;
  request++;
  umpire.stop();
  ready = false;
  source = index;
  active = lastPitch = -1;
  video.pause();
  resetResult();
  $('load').hidden = false;
  $('reload').hidden = true;
  $('loadMessage').textContent = '연습 영상을 불러오고 있어요.';
  $('seek').value = 0;
  $('time').textContent = $('duration').textContent = '00:00';
  const data = sources[index];
  cues = data.cues?.length ? data.cues : [{ label: '시작', start: 0 }];
  $('cues').replaceChildren(...cues.map((cue, i) => {
    const button = document.createElement('button');
    const stamp = document.createElement('small');
    stamp.textContent = clock(cue.start);
    button.append(cue.label, stamp);
    button.title = `${cue.label}부터 재생`;
    button.onclick = () => jump(i);
    return button;
  }));
  selectCue(0);
  video.src = `/practice/${index}.mp4`;
}

async function boot() {
  try {
    const data = await api('/api/practice');
    if (!data.sources?.length) throw new Error('사용할 수 있는 연습 영상이 없어요.');
    sources = data.sources;
    seconds = data.seconds || seconds;
    $('source').replaceChildren(...sources.map((item, i) => new Option(item.label, i)));
    choose(0);
  } catch (error) {
    loadError(error.message);
  }
}
$('source').onchange = (event) => {
  choose(Number(event.target.value));
  event.target.blur();
};
$('reload').onclick = () => sources.length ? choose(source) : boot();
video.onerror = () => loadError('영상을 열 수 없어요. 다시 불러오거나 다른 영상을 선택하세요.');
video.onloadedmetadata = () => {
  const duration = video.duration;
  $('duration').textContent = clock(duration);
  $('seek').max = duration;
  video.playbackRate = speed;
  video.currentTime = cues[0].start;
};
video.oncanplay = () => {
  ready = true;
  $('load').hidden = true;
  tick();
  update();
};
video.ontimeupdate = tick;
video.onplaying = video.onpause = video.onended = video.onseeked = update;

async function play() {
  if (!ready || busy) return;
  try {
    await video.play();
  } catch (error) {
    if (error.name !== 'AbortError') notify('영상을 재생할 수 없어요. 다른 영상을 선택하세요.');
  }
  update();
}

function jump(index) {
  if (busy || !ready || !cues[index]) return;
  lastPitch = -1;
  umpire.stop();
  video.currentTime = cues[index].start;
  tick();
  play();
}
function toggle() {
  if (!ready || busy) return;
  if (video.ended) jump(0);
  else if (video.paused) play();
  else video.pause();
}
$('prev').onclick = () => jump(active - 1);
$('next').onclick = () => jump(active + 1);
$('retry').onclick = () => jump(active);
$('play').onclick = video.onclick = toggle;
$('seek').oninput = (event) => {
  video.pause();
  video.currentTime = Number(event.target.value);
  tick();
  update();
};
$('speed').onclick = () => {
  speed = speed === 1 ? 0.5 : 1;
  video.playbackRate = speed;
  $('speed').textContent = speed + '×';
};

function result(data, elapsed, clip) {
  const kind = tone(data);
  const search = data.ball_search;
  const scope = { recent: '최근 2.5초', expanded: '전체로 확장', full: '전체 구간' }[search?.mode];
  if (scope) $('tag').textContent = `${cues[active].label} · 공 검출 ${scope}`;
  $('verdict').textContent = labels[kind];
  $('verdict').dataset.tone = kind;
  $('elapsed').textContent = (elapsed / 1000).toFixed(2) + '초';
  $('position').textContent = locationName(data);
  if (usesPlateEstimate(data)) $('position').textContent += ' · 추정 존';
  $('zone').innerHTML = zonePlot([data]);
  $('detail').textContent = kind === 'unknown'
    ? (/[가-힣]/.test(data.reason) ? data.reason : '공의 궤적이나 존을 확인하기 어려워요.')
    : `분석 구간  ${clip.start.toFixed(2)}초 – ${clip.end.toFixed(2)}초`;
  $('original').disabled = false;
  if (audible) umpire.play(kind);
}

function replayState(data) {
  $('analysis').disabled = !data.replay_ready;
  $('analysisText').textContent = data.replay_ready ? '분석 영상' : data.replay_error ? '생성 실패' : '생성 중…';
  if (data.replay_error) notify('분석 영상을 만들지 못했어요. 원본은 볼 수 있어요.');
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function judge() {
  if (!ready || busy || review.open) return;
  if (video.paused && (!video.ended || active === lastPitch)) return toggle();
  tick();
  if (active === lastPitch) return notify('이미 판정한 투구예요. 다시 시도하거나 다음 투구로 이동하세요.');
  video.pause();
  const time = video.currentTime;
  const began = performance.now(), id = ++request;
  busy = true;
  umpire.stop();
  resetResult();
  update();
  $('tag').textContent = cues[active].label;
  $('verdict').textContent = '분석 중';
  $('detail').textContent = '직전 투구를 가져오고 있어요.';
  let done = false;
  try {
    const clip = await api('/api/practice', { source, time });
    if (!clip.job) throw new Error('판정 요청을 확인할 수 없어요.');
    job = clip.job;
    const path = '/api/jobs/' + encodeURIComponent(job);
    // Playback unlocks on the decision. Rendering its optional replay may take longer.
    while (request === id) {
      const data = await api(path);
      if (request !== id) return;
      const elapsed = performance.now() - began;
      if (data.status === 'error' || data.status === 'unknown') {
        throw new Error(data.message || '분석하지 못했어요. 같은 투구를 다시 시도하세요.');
      }
      if (data.status === 'done') {
        if (!done) {
          done = true;
          lastPitch = active;
          busy = false;
          result(data, elapsed, clip);
          update();
        }
        replayState(data);
        if (data.replay_ready || data.replay_error) return;
      } else {
        $('elapsed').textContent = (elapsed / 1000).toFixed(1) + '초';
        $('detail').textContent = data.message || '공의 궤적을 분석하고 있어요.';
      }
      await wait(150);
    }
  } catch (error) {
    if (request !== id) return;
    if (done) return replayState({ replay_error: true });
    busy = false;
    $('verdict').textContent = '판정 실패';
    $('detail').textContent = error.message;
    update();
  }
}

$('action').onclick = judge;
document.addEventListener('keydown', (event) => {
  if (review.open || event.metaKey || event.ctrlKey || event.altKey || event.target.tagName === 'SELECT') return;
  if (event.target === $('seek') && event.code.startsWith('Arrow')) return;
  const action = {
    Space: judge,
    ArrowLeft: () => jump(active - 1),
    ArrowRight: () => jump(active + 1),
    KeyR: () => jump(active),
  }[event.code];
  if (!action || event.isComposing) return;
  event.preventDefault();
  if (!event.repeat) action();
});

function showReplay(analysis) {
  if (busy || !job) return;
  video.pause();
  $('reviewTitle').textContent = $('tag').textContent + (analysis ? ' · 분석 영상' : ' · 원본 영상');
  replay.src = `/media/${encodeURIComponent(job)}/${analysis ? 'analysis' : 'upload'}.mp4`;
  review.showModal();
  replay.play().catch(() => {});
}
$('original').onclick = () => showReplay(false);
$('analysis').onclick = () => showReplay(true);
$('close').onclick = () => review.close();
replay.onerror = () => {
  if (review.open) {
    review.close();
    notify('영상을 열 수 없어요. 잠시 뒤 다시 시도하세요.');
  }
};
review.onclose = () => {
  replay.pause();
  replay.removeAttribute('src');
  replay.load();
};

sound();
resetResult();
boot();
