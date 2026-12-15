'use strict';

const $ = id => document.getElementById(id);
const canvas = $('canvas'), ctx = canvas.getContext('2d');
const labels = {STRIKE_ESTIMATE:'스트라이크 추정', BALL_ESTIMATE:'볼 추정', UNJUDGEABLE:'판단 불가'};
const reasons = {
  missing_stable_stance:'타자의 준비 자세를 찾지 못했습니다. 기준 프레임이나 대체 높이를 지정하세요.',
  no_ball_observations:'공의 궤적을 찾지 못했습니다. 투수 영역과 투구 시작을 확인하세요.',
  tracking_discontinuity_prediction_unavailable:'공 추적이 끊겨 도달 위치를 추정할 수 없습니다.'
};
const heights = {manual:'수동', manual_fallback:'대체 높이', batter_pose:'타자 자세', pose_median:'관절 중앙값'};
const colors = {plate:'#24d4ff', corners:'#ff9b42', pitcher:'#9cd374', batter:'#ee80ff', height:'#ffdf47'};
const help = {
  plate:'홈플레이트 앞변의 왼쪽과 오른쪽 끝을 클릭하세요.',
  corners:'앞왼쪽 → 앞오른쪽 → 오른쪽 어깨 → 뒤 꼭짓점 → 왼쪽 어깨 순서로 표시하세요.',
  pitcher:'투수와 공을 놓는 위치가 들어가는 사각형의 대각선 두 점을 클릭하세요.',
  batter:'타자만 들어가는 사각형의 대각선 두 점을 클릭하세요.',
  height:'존의 위와 아래를 클릭하세요. 자동 높이를 못 구하면 이 높이를 사용합니다.'
};
const emptyMarks = () => ({plate:[], corners:[], pitcher:[], batter:[], height:[]});
let phone = {}, meta = null, busy = false, marks = emptyMarks();
let trigger = null, triggerSource = 'manual', reference = null, image = null, requestIndex = 0;

async function api(url, options) {
  const response = await fetch(url, options);
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '요청 실패');
  return value;
}

function post(url, data) {
  return api(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
}

function notify(text, warn = false) {
  $('message').textContent = text;
  $('message').classList.toggle('warn', warn);
}

function roi(points) {
  if (points.length !== 2) return null;
  const [[x, y], [a, b]] = points;
  return [Math.min(x,a), Math.min(y,b), Math.max(x,a), Math.max(y,b)];
}

function hasPlate() {
  return marks.plate.length === 2 || marks.corners.length === 5;
}

function updateControls() {
  $('capture').disabled = busy || !phone.connected || phone.busy;
  $('upload').disabled = $('file').disabled = busy;
  for (const el of $('setup').querySelectorAll('button,select,input')) el.disabled = busy;
  for (const el of $('history').querySelectorAll('button')) el.disabled = busy;
  $('phoneSettings').hidden = meta?.source !== 'phone';
  $('reuse').disabled = busy || !hasPlate();
  if (!hasPlate()) $('reuse').checked = false;
  const canAuto = $('reuse').checked && marks.pitcher.length === 2;
  if (!canAuto) $('auto').checked = false;
  $('auto').disabled = busy || !canAuto;
  $('reuseHint').textContent = !hasPlate() ? '홈플레이트를 먼저 표시하세요.' :
    !canAuto ? '자동 분석을 켜려면 구도 사용을 체크하고 영상에 투수 위치를 표시하세요.' :
    '같은 연결과 해상도에서 표시한 영역만 유지합니다. 카메라가 움직이면 구도 사용을 해제하세요.';
}

async function run(action) {
  if (busy) return;
  busy = true;
  updateControls();
  try {
    await action();
  } catch (err) {
    notify(err.message, true);
    $('message').scrollIntoView({block:'nearest'});
  } finally {
    busy = false;
    updateControls();
  }
}

async function pollPhone() {
  try {
    const next = await api('/api/phone/status');
    if (next.enabled && !phone.enabled && !meta) {
      $('files').open = false;
      notify('스마트폰에서 영상을 가져오거나 파일을 업로드하세요.');
    }
    phone = next;
    $('phone').hidden = !phone.enabled;
    if (!phone.enabled) return;
    $('address').textContent = phone.host;
    $('connection').textContent = phone.busy ? '수신 중' :
      phone.connected ? '연결됨 · ' + phone.peer : '연결 대기 중';
    $('connection').classList.toggle('online', phone.connected);
    $('phoneHint').textContent = phone.connected ?
      '포구 후 버튼이나 스페이스바를 누르세요. 폰에서 스트존 앱을 켜 둬야 합니다.' :
      (phone.error || '같은 Wi-Fi에서 스트존 앱에 위 주소를 입력하고 연결하세요. TCP ' + phone.port);
  } catch {
    phone = {enabled:true, connected:false};
    $('phone').hidden = false;
    $('connection').textContent = '서버에 연결할 수 없음';
    $('connection').classList.remove('online');
    $('phoneHint').textContent = '노트북 수신 서버를 확인하세요.';
  }
  updateControls();
  setTimeout(pollPhone, 1500);
}

function draw() {
  if (!image) return;
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  const size = Math.max(4, Math.max(canvas.width,canvas.height)/210);
  ctx.lineWidth = Math.max(2, size/2);
  for (const [key,points] of Object.entries(marks)) {
    ctx.fillStyle = ctx.strokeStyle = colors[key];
    points.forEach(([x,y], i) => {
      ctx.beginPath(); ctx.arc(x,y,size,0,Math.PI*2); ctx.fill();
      if (key === 'corners') {
        ctx.font = 'bold ' + size*3 + 'px system-ui';
        ctx.fillText(String(i+1), x+size, y-size);
      }
    });
    if (points.length < 2) continue;
    if (key === 'batter' || key === 'pitcher') {
      const [x,y,r,b] = roi(points);
      ctx.strokeRect(x,y,r-x,b-y);
    } else {
      ctx.beginPath(); ctx.moveTo(...points[0]);
      for (const p of points.slice(1)) ctx.lineTo(...p);
      if (points.length === 5) ctx.closePath();
      ctx.stroke();
    }
  }
  $('coordinates').textContent = '홈플레이트 ' + (marks.corners.length ? marks.corners.length+'/5' : marks.plate.length+'/2') +
    ' · 투수 ' + marks.pitcher.length + '/2 · 타자 ' + marks.batter.length + '/2 · 높이 ' + marks.height.length + '/2';
}

async function showFrame(index) {
  const seq = ++requestIndex;
  image = null;
  $('frame').value = index;
  $('time').textContent = index + 'f · ' + (index/meta.fps).toFixed(2) + '초';
  const next = new Image();
  next.src = '/api/frame?id=' + meta.id + '&frame=' + index;
  try {
    await next.decode();
  } catch {
    if (seq === requestIndex) throw Error('프레임을 읽을 수 없습니다. 다른 프레임을 선택하세요.');
    return;
  }
  if (seq !== requestIndex) return;
  image = next;
  draw();
}

function setStart(index, source = 'manual') {
  trigger = index;
  triggerSource = source;
  $('startLabel').textContent = index === null ? '시작 시점 미지정' :
    (source === 'manual' ? '투구 시작 ' : '움직임 후보 ') + 'f' + index;
}

function setReference(index) {
  reference = index;
  $('referenceLabel').textContent = index === null ? '준비 자세 자동 선택' : '준비 자세 기준 f' + index;
}

function editMarks(point) {
  const key = $('mode').value;
  if (!point || marks[key].length === (key === 'corners' ? 5 : 2)) marks[key] = [];
  if (point) {
    if (key === 'corners') marks.plate = [];
    if (key === 'plate') marks.corners = [];
    marks[key].push(point);
  }
  if ((key === 'batter' || key === 'pitcher') && triggerSource !== 'manual') setStart(null);
  draw();
  updateControls();
}

async function openClip(next) {
  const reuse = next.source === 'phone' && meta?.source === 'phone' && $('reuse').checked &&
    next.connection_id === meta.connection_id && meta.width === next.width && meta.height === next.height;
  if (!reuse) {
    marks = emptyMarks();
    $('manual').checked = $('reuse').checked = $('auto').checked = false;
    $('mode').value = 'plate';
    $('markHelp').textContent = help.plate;
  }
  // A DUMP is requested after the catch. Previous frame numbers never carry over.
  meta = next;
  setStart(null);
  setReference(null);
  $('setup').hidden = false;
  $('result').hidden = true;
  $('video').pause();
  $('original').href = '/media/' + meta.id + '/upload.mp4';
  $('uploadStatus').textContent = (meta.source === 'phone' ? '스마트폰 수신' : '파일 업로드') +
    ' · ' + meta.width + ' × ' + meta.height + ' · ' + meta.fps.toFixed(2) + ' fps · ' +
    (meta.frames/meta.fps).toFixed(2) + '초';
  canvas.width = meta.width;
  canvas.height = meta.height;
  $('frame').max = meta.frames-1;
  updateControls();
  await showFrame(Math.min(meta.frames-1,Math.round(meta.fps)));
  if (reuse && $('auto').checked) {
    if (await suggestStart()) await analyze();
  } else {
    notify(reuse ? '구도를 유지했어요. 이번 투구의 시작을 지정하세요.' :
      '홈플레이트와 투구 시작을 지정하세요. 투수 영역을 표시하면 움직임으로 시작을 찾을 수 있습니다.');
  }
}

function capture() {
  if ($('capture').disabled) return;
  run(async () => {
    notify('스마트폰에서 직전 영상을 가져오는 중…');
    await openClip(await post('/api/phone/capture'));
  });
}

async function suggestStart() {
  if (marks.pitcher.length !== 2) throw Error('먼저 투수 위치를 선택하고 사각형을 표시하세요.');
  setStart(null);
  notify('투수 움직임을 확인하는 중…');
  const result = await post('/api/pitch-start', {
    id:meta.id, pitcher_roi:roi(marks.pitcher), batter_roi:roi(marks.batter)
  });
  if (result.trigger_frame === null) {
    notify(result.reason, true);
    return false;
  }
  await showFrame(result.trigger_frame);
  setStart(result.trigger_frame, 'pitcher_motion');
  notify(result.reason);
  return true;
}

function showResult(id, result) {
  $('verdict').textContent = labels[result.preview] || result.preview;
  const height = result.zone_session.height_source;
  $('reason').textContent = reasons[result.reason] || (result.reason + ' · 사용 프레임 ' +
    (result.position?.frame_index ?? '없음') + ' · 존 높이 ' + (heights[height] || height));
  $('video').src = '/media/' + id + '/analysis.mp4';
  $('video').poster = '/media/' + id + '/poster.jpg';
  $('links').replaceChildren();
  for (const [name,title] of [['analysis.mp4','영상 저장'],['result.json','근거 JSON']]) {
    const link = document.createElement('a');
    link.href = '/media/' + id + '/' + name;
    link.textContent = title;
    if (name.endsWith('.mp4')) link.download = name;
    else link.target = '_blank';
    $('links').append(link);
  }
  $('result').hidden = false;
  $('result').scrollIntoView({behavior:'smooth',block:'start'});
}

async function analyze() {
  if (trigger === null) throw Error('투구 시작 프레임을 지정하세요.');
  if (!hasPlate()) throw Error('홈플레이트 두 점이나 꼭짓점 5개를 지정하세요.');
  const height = marks.height.length === 2 ? marks.height.map(p => p[1]).sort((a,b) => a-b) : null;
  if ($('manual').checked && !height) throw Error('수동 존 위·아래를 지정하세요.');
  $('result').hidden = true;
  notify('분석을 요청하는 중…');
  $('message').scrollIntoView({block:'nearest'});
  const {job} = await post('/api/analyze', {
    id:meta.id, plate_points:marks.plate.length === 2 ? marks.plate : null,
    plate_corners:marks.corners.length === 5 ? marks.corners : null,
    trigger_frame:trigger, trigger_source:triggerSource, reference_frame:reference,
    batter_roi:roi(marks.batter), pitcher_roi:roi(marks.pitcher),
    fallback_height:height, manual_height:$('manual').checked ? height : null
  });
  for (;;) {
    const status = await api('/api/jobs/' + job);
    if (status.status === 'unknown') throw Error('분석 요청을 찾을 수 없습니다. 다시 분석하세요.');
    if (status.status === 'error') throw Error(status.message);
    if (status.status === 'done') {
      notify('분석 완료 · ' + labels[status.preview]);
      showResult(job, status);
      await refreshHistory();
      return;
    }
    notify(status.message || status.status);
    await new Promise(resolve => setTimeout(resolve, 1200));
  }
}

async function refreshHistory() {
  try {
    const rows = await api('/api/history');
    $('history').replaceChildren();
    if (!rows.length) $('history').textContent = '아직 완료된 분석이 없습니다.';
    for (const row of rows) {
      const button = document.createElement('button');
      const frame = row.position?.frame_index;
      button.textContent = (labels[row.preview] || row.preview) +
        (frame == null ? '' : ' · f' + frame) + ' · ' + row.id.slice(0,8);
      button.onclick = () => showResult(row.id,row);
      button.disabled = busy;
      $('history').append(button);
    }
  } catch (err) {
    $('history').textContent = err.message;
  }
}

$('capture').onclick = () => { $('capture').blur(); capture(); };
document.addEventListener('keydown', event => {
  if (event.code !== 'Space' || event.repeat || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.closest('input,select,button,textarea,video,a,summary,[contenteditable]') ||
      $('capture').disabled) return;
  event.preventDefault();
  capture();
});
$('upload').onclick = () => run(async () => {
  const file = $('file').files[0];
  if (!file) throw Error('파일을 선택하세요.');
  notify('업로드 중…');
  const next = await api('/api/upload', {method:'POST', headers:{'Content-Type':'application/octet-stream'}, body:file});
  await openClip(next);
});
$('frame').onchange = () => showFrame(Number($('frame').value)).catch(err => notify(err.message,true));
$('setStart').onclick = () => { if (image) setStart(Number($('frame').value)); };
$('setReference').onclick = () => { if (image) setReference(Number($('frame').value)); };
$('clearReference').onclick = () => setReference(null);
$('suggest').onclick = () => run(suggestStart);
$('reuse').onchange = updateControls;
$('mode').onchange = () => { $('markHelp').textContent = help[$('mode').value]; };
$('clear').onclick = () => editMarks(null);
canvas.onclick = event => {
  if (busy || !image) return;
  const box = canvas.getBoundingClientRect();
  editMarks([(event.clientX-box.left)*canvas.width/box.width, (event.clientY-box.top)*canvas.height/box.height]);
};
$('analyze').onclick = () => run(analyze);
$('slow').onclick = () => { $('video').playbackRate = .25; };
$('normal').onclick = () => { $('video').playbackRate = 1; };
$('refreshHistory').onclick = refreshHistory;
$('markHelp').textContent = help.plate;
refreshHistory();
pollPhone();
