import { frameUrl, suggestStart } from './api.js';
import { icon } from './icons.js';

const storageKey = 'strikezone.demo.camera.v1';
const tools = {
  plate: ['앞변 2점', '#46eed0', '홈플레이트 앞변의 왼쪽 끝과 오른쪽 끝을 차례로 찍으세요.'],
  corners: [
    '꼭짓점 5개',
    '#46eed0',
    '앞 왼쪽 → 앞 오른쪽 → 오른쪽 어깨 → 뒤 꼭짓점 → 왼쪽 어깨 순서로 찍으세요.',
  ],
  pitcher: ['투수 영역', '#76baff', '투수만 포함하는 사각형의 두 대각점을 찍으면 시작 후보를 찾을 수 있어요.'],
  batter: ['타자 영역', '#e6a5ff', '타자가 잘못 인식될 때 타자만 포함하는 사각형의 두 대각점을 찍으세요.'],
  height: ['존 높이', '#ffd477', '존 위와 아래를 찍으세요. 자세를 인식하지 못하면 이 높이를 사용해요.'],
};
const requiredPoints = (key) => (key === 'corners' ? 5 : 2);
const emptyMarks = () => ({ plate: [], corners: [], pitcher: [], batter: [], height: [] });
const isPhone = (meta) => meta?.source === 'phone' && Boolean(meta.connection_id);

function rectangle(points) {
  if (points.length !== 2) return null;
  const [[x, y], [a, b]] = points;
  return [Math.min(x, a), Math.min(y, b), Math.max(x, a), Math.max(y, b)];
}

// Only fixed-camera geometry may be persisted. Frame indices are clip-specific.
function geometry(marks, manual) {
  const { plate, corners, pitcher, batter, height } = marks;
  const levels = height.length === 2 ? height.map((p) => p[1]).sort((a, b) => a - b) : null;
  return {
    plate_points: plate.length === 2 ? plate : null,
    plate_corners: corners.length === 5 ? corners : null,
    pitcher_roi: rectangle(pitcher),
    batter_roi: rectangle(batter),
    manual_height: manual ? levels : null,
    fallback_height: levels,
  };
}

function geometryError(marks, manual) {
  for (const key of Object.keys(tools)) {
    if (marks[key].length && marks[key].length !== requiredPoints(key)) {
      return `${tools[key][0]} 표시를 마치거나 해당 항목을 지워 주세요.`;
    }
  }
  const edge = marks.corners.length ? marks.corners : marks.plate;
  if (!edge.length) return '영상에서 홈플레이트를 표시해 주세요.';
  if (Math.abs(edge[0][0] - edge[1][0]) < 5) return '홈플레이트 앞변의 폭이 너무 좁습니다.';
  if (marks.corners.length && edge[0][0] > edge[1][0]) return '앞변의 왼쪽 끝부터 다시 찍어 주세요.';
  for (const key of ['pitcher', 'batter']) {
    const box = rectangle(marks[key]);
    if (box && (box[0] === box[2] || box[1] === box[3])) return `${tools[key][0]}을 넓혀 주세요.`;
  }
  if (manual && !marks.height.length) return '수동으로 사용할 존의 위와 아래를 찍으세요.';
  if (marks.height.length && marks.height[0][1] === marks.height[1][1]) return '서로 다른 높이를 찍으세요.';
  return null;
}

function savedCamera() {
  try {
    const camera = JSON.parse(sessionStorage.getItem(storageKey));
    if (!camera?.connection_id || !(camera.width > 0 && camera.height > 0)) return null;
    for (const key of Object.keys(tools)) {
      if (
        !camera.marks[key].every(
          ([x, y]) =>
            Number.isFinite(x) &&
            Number.isFinite(y) &&
            x >= 0 &&
            x < camera.width &&
            y >= 0 &&
            y < camera.height
        )
      )
        return null;
    }
    return geometryError(camera.marks, camera.manual) ? null : camera;
  } catch {
    return null;
  }
}

function matchCamera(meta) {
  if (!isPhone(meta)) return null;
  const saved = savedCamera();
  return saved &&
    saved.connection_id === meta.connection_id &&
    saved.width === meta.width &&
    saved.height === meta.height
    ? saved
    : null;
}

function markup() {
  const toolButton = (key) => `<button type="button" data-mark="${key}" style="--cal-color:${tools[key][1]}">
    <span>${tools[key][0]}</span><small></small></button>`;
  return `
  <input id="cal-file" type="file" accept="video/*" hidden>
  <div class="section-header cal-header">
    <h1 class="page-title">영상 분석</h1>
    <div class="cal-actions" id="cal-replace" hidden>
      <a id="cal-original" class="secondary" download="upload.mp4">${icon('download')} 원본 저장</a>
      <button class="secondary" id="cal-other">${icon('upload')} 다른 영상 선택</button>
    </div>
  </div>
  <div class="cal-grid" id="cal-intro">
    <div id="cal-drop" class="card">
      <div class="cal-target">${icon('upload')}</div>
      <h2>투구 영상을 끌어다 놓으세요</h2>
      <p>영상 파일 한 개 · 최대 1GB</p>
      <button class="primary" id="cal-browse">${icon('folder')} 파일 선택</button>
    </div>
    <aside class="card cal-guide">
      <h2>${icon('scan')} 분석 가이드</h2>
      <ol>
        <li><div><strong>투구 영상 선택</strong><p>투구 전 타자의 준비 자세가 2초 정도 담긴 고정 카메라 영상을 권장해요.</p></div></li>
        <li><div><strong>홈플레이트 표시</strong><p>앞변의 양 끝을 찍으면 타자의 어깨와 골반, 무릎을 기준으로 존 높이를 계산해요.</p></div></li>
        <li><div><strong>투구 시작 지정</strong><p>투수가 움직이기 시작하는 프레임을 정하면 공의 궤적과 참고 판정을 확인할 수 있어요.</p></div></li>
      </ol>
      <div class="cal-notice">${icon('info')} 업로드한 영상은 이 노트북에 저장됩니다.</div>
    </aside>
  </div>
  <div class="cal-grid" id="cal-editor" hidden>
    <div class="card cal-media">
      <div class="cal-filebar">
        <div><strong id="cal-file-name"></strong><small id="cal-meta"></small></div>
        <button id="cal-zoom" class="cal-flat" aria-label="영상 배율 변경" title="영상 배율 변경">${icon('scan')} <span>1×</span></button>
      </div>
      <div class="cal-viewport" id="cal-view">
        <canvas id="cal-canvas" aria-label="위치를 지정할 영상 프레임"></canvas>
        <span id="cal-loading" role="status"></span>
      </div>
      <div class="cal-seek">
        <button class="cal-flat" id="cal-prev" aria-label="이전 프레임" title="이전 프레임">${icon('back')}</button>
        <input type="range" id="cal-frame" min="0" value="0" aria-label="영상 프레임">
        <button class="cal-flat" id="cal-next" aria-label="다음 프레임" title="다음 프레임">${icon('next')}</button>
        <output id="cal-time" for="cal-frame"></output>
      </div>
      <div class="cal-instruction"><span id="cal-dot"></span><span id="cal-hint"></span></div>
    </div>
    <aside class="card cal-controls">
      <div class="cal-section">
        <div class="cal-row">
          <h2>홈플레이트</h2>
          <div class="cal-actions">
            <button class="cal-flat" id="cal-undo" title="한 점 되돌리기" aria-label="한 점 되돌리기">${icon('undo')}</button>
            <button class="cal-flat" id="cal-clear" title="선택 항목 지우기">${icon('reset')} 항목 지우기</button>
          </div>
        </div>
        <div class="cal-tools">${toolButton('plate')}${toolButton('corners')}</div>
        <div class="cal-tools">${toolButton('pitcher')}${toolButton('batter')}${toolButton('height')}</div>
        <label class="cal-toggle"><input type="checkbox" id="cal-manual">타자 없음 · 수동 존 높이 사용</label>
      </div>
      <div class="cal-section">
        <div class="cal-row"><h2>투구 시작</h2><span id="cal-start-label" role="status"></span></div>
        <div class="cal-pair">
          <button class="secondary" id="cal-start" aria-label="현재 프레임을 투구 시작으로 지정">${icon('target')} 현재로 지정</button>
          <button class="secondary" id="cal-suggest">${icon('bolt')} 시작점 찾기</button>
        </div>
        <p id="cal-suggest-hint">투수 영역을 표시하면 시작 후보를 찾을 수 있어요.</p>
        <div id="cal-reference-row" class="cal-row">
          <span>준비 자세 <b id="cal-ref-label"></b></span>
          <div class="cal-actions">
            <button class="cal-flat" id="cal-ref" aria-label="현재 프레임을 준비 자세로 지정">현재로 지정</button>
            <button class="cal-flat" id="cal-auto">자동</button>
          </div>
        </div>
      </div>
      <div class="cal-section" id="cal-camera" hidden>
        <div class="cal-row">
          <button class="cal-flat" id="cal-save">${icon('save')} 이 구도 저장</button>
          <button class="cal-flat" id="cal-forget">저장 구도 삭제</button>
        </div>
        <p id="cal-saved-label"></p>
      </div>
      <div class="cal-bottom">
        <button class="primary" id="cal-analyze">투구 분석하기 ${icon('arrowRight')}</button>
      </div>
    </aside>
  </div>`;
}

export function setupCalibration(root, callbacks) {
  root.innerHTML = markup();
  const el = (key) => root.querySelector('#cal-' + key);
  const { notify } = callbacks;
  const canvas = el('canvas'),
    ctx = canvas.getContext('2d');
  const slider = el('frame'),
    manual = el('manual'),
    view = el('view');
  const toolButtons = root.querySelectorAll('[data-mark]');
  let meta, image, marks, mode, trigger, reference, suggested, zoom;
  let requestId = 0,
    pendingSuggestion = null,
    debounce;

  function redraw() {
    if (!image) return;
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    const unit = canvas.width / (canvas.clientWidth || 720);
    ctx.lineWidth = 2 * unit;
    ctx.lineJoin = 'round';
    ctx.font = `bold ${13 * unit}px system-ui`;
    ctx.shadowColor = '#000c';
    ctx.shadowBlur = 3 * unit;
    for (const [key, points] of Object.entries(marks)) {
      if (!points.length) continue;
      ctx.strokeStyle = ctx.fillStyle = tools[key][1];
      if (key === 'batter' || key === 'pitcher') {
        if (points.length === 2) {
          const [x, y, r, b] = rectangle(points);
          ctx.strokeRect(x, y, r - x, b - y);
          ctx.fillStyle = tools[key][1] + '20';
          ctx.fillRect(x, y, r - x, b - y);
        }
      } else if (key === 'height') {
        ctx.setLineDash([6 * unit, 4 * unit]);
        for (const [, y] of points) {
          ctx.beginPath();
          ctx.moveTo(0, y);
          ctx.lineTo(canvas.width, y);
          ctx.stroke();
        }
        ctx.setLineDash([]);
      } else {
        ctx.beginPath();
        for (const point of points) ctx.lineTo(...point);
        if (points.length === 5) ctx.closePath();
        ctx.stroke();
      }
      points.forEach(([x, y], i) => {
        ctx.fillStyle = tools[key][1];
        ctx.beginPath();
        ctx.arc(x, y, 4 * unit, 0, 2 * Math.PI);
        ctx.fill();
        if (key === 'corners') ctx.fillText(i + 1, x + 6 * unit, y - 4 * unit);
      });
    }
    ctx.shadowBlur = 0;
  }

  function resize() {
    if (!meta || !view.clientWidth) return;
    const scale = Math.min(view.clientWidth / meta.width, view.clientHeight / meta.height) * zoom;
    canvas.style.width = Math.floor(meta.width * scale) + 'px';
    canvas.style.height = Math.floor(meta.height * scale) + 'px';
    redraw();
  }
  new ResizeObserver(resize).observe(view);

  function render() {
    if (!meta) return;
    const hint = tools[mode];
    el('dot').style.background = hint[1];
    el('hint').textContent =
      mode === 'height' && manual.checked
        ? '존 위와 아래를 찍으세요. 타자 자세 대신 이 높이로 판정해요.'
        : hint[2];
    for (const button of toolButtons) {
      const key = button.dataset.mark;
      button.setAttribute('aria-pressed', String(key === mode));
      const count = marks[key].length,
        needed = requiredPoints(key);
      button.querySelector('small').textContent = count === needed ? '✓' : `${count}/${needed}`;
    }
    el('undo').disabled = el('clear').disabled = !marks[mode].length;
    el('start-label').textContent = trigger === null ? '미지정' : `${suggested ? '후보 ' : ''}F${trigger}`;
    el('ref-label').textContent = reference === null ? '자동' : 'F' + reference;
    el('reference-row').hidden = manual.checked;
    el('auto').disabled = reference === null;
    el('ref').disabled = el('start').disabled = !image;
    el('analyze').disabled = !image || !!pendingSuggestion;
    el('suggest').disabled = !image || !!pendingSuggestion || marks.pitcher.length !== 2;
    el('suggest-hint').textContent = pendingSuggestion
      ? '투수 움직임을 확인하는 중…'
      : marks.pitcher.length !== 2
        ? '투수 영역을 표시하면 시작 후보를 찾을 수 있어요.'
        : '투수 움직임을 기준으로 찾은 후보는 직접 확인해 주세요.';
    el('camera').hidden = !isPhone(meta);
    if (isPhone(meta)) {
      const saved = matchCamera(meta);
      const same =
        saved && JSON.stringify(saved.marks) === JSON.stringify(marks) && saved.manual === manual.checked;
      el('forget').hidden = !saved;
      el('saved-label').textContent = same
        ? '저장한 구도 적용 중 · 카메라를 옮기면 삭제해 주세요.'
        : saved
          ? '변경한 구도를 다음 투구에도 쓰려면 다시 저장하세요.'
          : '동일한 스마트폰 연결과 해상도에서만 영역과 높이를 다시 써요.';
    }
    redraw();
  }

  function seek(index) {
    const value = Math.max(0, Math.min(index, meta.frames - 1));
    slider.value = value;
    el('time').textContent = `F${value} · ${(value / meta.fps).toFixed(2)}초`;
    el('prev').disabled = value === 0;
    el('next').disabled = value === meta.frames - 1;
    el('loading').hidden = false;
    el('loading').textContent = '프레임 불러오는 중…';
    image = null;
    ++requestId;
    clearTimeout(debounce);
    render();
  }

  async function showFrame(index) {
    seek(index);
    const id = requestId;
    const next = new Image();
    try {
      next.src = frameUrl(meta.id, Number(slider.value));
      await next.decode();
    } catch {
      if (id === requestId) el('loading').textContent = '영상을 읽지 못했어요. 다른 프레임을 선택하세요.';
      return;
    }
    if (id !== requestId) return;
    image = next;
    el('loading').hidden = true;
    render();
  }

  function reset() {
    clearTimeout(debounce);
    ++requestId;
    pendingSuggestion = null;
    meta = image = trigger = reference = null;
    marks = emptyMarks();
    mode = 'plate';
    manual.checked = suggested = false;
    zoom = 1;
    el('zoom').querySelector('span').textContent = '1×';
    el('editor').hidden = el('replace').hidden = true;
    el('intro').hidden = false;
    canvas.width = canvas.height = 1;
  }

  async function open(next, title) {
    reset();
    meta = next;
    const saved = matchCamera(meta);
    if (saved) {
      marks = saved.marks;
      manual.checked = saved.manual;
      if (marks.corners.length) mode = 'corners';
    }
    el('intro').hidden = true;
    el('editor').hidden = el('replace').hidden = false;
    el('file-name').textContent = title || (isPhone(meta) ? '스마트폰 수신 영상' : '업로드 영상');
    el('meta').textContent =
      `${meta.width} × ${meta.height}  ·  ${+meta.fps.toFixed(2)} fps  ·  ${(meta.frames / meta.fps).toFixed(2)}초`;
    el('original').href = `/media/${encodeURIComponent(meta.id)}/upload.mp4`;
    canvas.width = meta.width;
    canvas.height = meta.height;
    slider.max = meta.frames - 1;
    resize();
    await showFrame(0);
  }

  function clearSaved() {
    try {
      sessionStorage.removeItem(storageKey);
    } catch {
      return notify('브라우저 저장 공간을 사용할 수 없습니다.');
    }
    render();
    callbacks.onSaved?.();
  }

  function save() {
    const error = geometryError(marks, manual.checked);
    if (error) return notify(error);
    const { width, height, connection_id } = meta;
    try {
      sessionStorage.setItem(
        storageKey,
        JSON.stringify({ width, height, connection_id, marks, manual: manual.checked })
      );
    } catch {
      return notify('브라우저 저장 공간을 사용할 수 없습니다.');
    }
    render();
    callbacks.onSaved?.();
    notify('다음 투구에 사용할 구도를 저장했어요.');
  }

  function mark(points) {
    marks[mode] = points;
    if (mode === 'plate') marks.corners = [];
    if (mode === 'corners') marks.plate = [];
    if (mode === 'pitcher' || mode === 'batter') {
      pendingSuggestion = null;
      if (suggested) trigger = null;
      suggested = false;
    }
    render();
  }

  canvas.onclick = (event) => {
    if (!image) return;
    const rect = canvas.getBoundingClientRect();
    const x = Math.floor(((event.clientX - rect.left) * meta.width) / rect.width);
    const y = Math.floor(((event.clientY - rect.top) * meta.height) / rect.height);
    if (x < 0 || y < 0 || x >= meta.width || y >= meta.height) return;
    const points = marks[mode].length === requiredPoints(mode) ? [] : marks[mode];
    mark([...points, [x, y]]);
  };
  for (const button of toolButtons)
    button.onclick = () => {
      mode = button.dataset.mark;
      render();
    };
  el('undo').onclick = () => mark(marks[mode].slice(0, -1));
  el('clear').onclick = () => mark([]);
  manual.onchange = () => {
    if (manual.checked) {
      mode = 'height';
      reference = null;
    }
    render();
  };
  el('zoom').onclick = () => {
    zoom = zoom === 1 ? 2 : zoom === 2 ? 4 : 1;
    el('zoom').querySelector('span').textContent = zoom + '×';
    resize();
    view.scrollLeft = (view.scrollWidth - view.clientWidth) / 2;
    view.scrollTop = (view.scrollHeight - view.clientHeight) / 2;
  };
  slider.oninput = () => {
    seek(Number(slider.value));
    debounce = setTimeout(() => showFrame(Number(slider.value)), 130);
  };
  el('prev').onclick = () => showFrame(Number(slider.value) - 1);
  el('next').onclick = () => showFrame(Number(slider.value) + 1);
  el('start').onclick = () => {
    const index = Number(slider.value);
    if (index < 1 || index >= meta.frames - 2)
      return notify('첫 프레임과 마지막 두 프레임은 투구 시작으로 쓸 수 없어요.');
    pendingSuggestion = null;
    trigger = index;
    suggested = false;
    render();
  };
  el('ref').onclick = () => {
    reference = Number(slider.value);
    render();
  };
  el('auto').onclick = () => {
    reference = null;
    render();
  };
  el('suggest').onclick = async () => {
    const request = suggestStart(meta, geometry(marks, manual.checked));
    pendingSuggestion = request;
    render();
    try {
      const answer = await request;
      if (request !== pendingSuggestion) return;
      if (!answer) return notify('이 서버에서는 투구 시작을 직접 지정하세요.');
      if (answer.trigger_frame === null) return notify(answer.reason);
      trigger = answer.trigger_frame;
      suggested = true;
      await showFrame(trigger);
    } catch (error) {
      if (request === pendingSuggestion) notify(error.message);
    } finally {
      if (request === pendingSuggestion) {
        pendingSuggestion = null;
        render();
      }
    }
  };

  el('analyze').onclick = () => {
    const error = geometryError(marks, manual.checked);
    if (error) return notify(error);
    if (trigger === null) return notify('투구 시작 프레임을 지정하세요.');
    if (reference !== null && (reference >= trigger || trigger - reference > Math.round(5 * meta.fps))) {
      return notify('준비 자세는 투구 시작 전 5초 이내 프레임으로 선택하세요.');
    }
    callbacks.onAnalyze({
      id: meta.id,
      trigger_frame: trigger,
      trigger_source: suggested ? 'pitcher_motion' : 'manual',
      reference_frame: reference,
      ...geometry(marks, manual.checked),
    });
  };
  el('save').onclick = save;
  el('forget').onclick = clearSaved;

  function choose(files) {
    if (files.length !== 1) return notify('영상 한 개를 선택하세요.');
    if (!files[0].size || files[0].size > 1024 ** 3) return notify('1GB 이하의 영상을 선택하세요.');
    callbacks.onUpload(files[0]);
  }
  el('browse').onclick = el('other').onclick = () => el('file').click();
  el('file').onchange = (event) => {
    choose(event.target.files);
    event.target.value = '';
  };
  root.ondragover = (event) => {
    event.preventDefault();
    el('drop').classList.add('cal-over');
  };
  root.ondragleave = (event) => {
    if (!root.contains(event.relatedTarget)) el('drop').classList.remove('cal-over');
  };
  root.ondrop = (event) => {
    event.preventDefault();
    el('drop').classList.remove('cal-over');
    choose(event.dataTransfer.files);
  };

  reset();
  return {
    open,
    reset,
    clearSaved,
    hasSaved: () => Boolean(savedCamera()),
    hasPitcher(connectionId) {
      const saved = savedCamera();
      return !!saved && saved.connection_id === connectionId && saved.marks.pitcher.length === 2;
    },
    savedConfig(next) {
      const saved = matchCamera(next);
      return saved ? geometry(saved.marks, saved.manual) : null;
    },
  };
}
