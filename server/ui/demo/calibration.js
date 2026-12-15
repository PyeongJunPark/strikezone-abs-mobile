import { frameUrl, suggestStart } from './api.js';
import { icon } from './icons.js';

const storageKey = 'strikezone.demo.camera.v1';
const plateKey = 'strikezone.demo.phone-plate.v1';
const desktop = new URLSearchParams(location.search).get('desktop') === '1';
const tools = {
  plate: ['앞변 2점', '#46eed0', '홈플레이트 앞변의 왼쪽 끝과 오른쪽 끝을 차례로 찍으세요.'],
  corners: [
    '꼭짓점 5개',
    '#46eed0',
    '앞 왼쪽 → 앞 오른쪽 → 오른쪽 어깨 → 뒤 꼭짓점 → 왼쪽 어깨 순서로 찍으세요.',
  ],
  pitcher: [
    '투수 영역',
    '#76baff',
    desktop
      ? '투수가 타자로 인식될 때 투수만 포함하는 사각형의 두 대각점을 찍으세요.'
      : '투수만 포함하는 사각형의 두 대각점을 찍으면 시작 후보를 찾을 수 있어요.',
  ],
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

function storedPlate(value) {
  if (!value || !Number.isInteger(value.width) || !Number.isInteger(value.height)) return null;
  const { width, height, plate_points, plate_corners } = value;
  const points = plate_points ?? plate_corners;
  if (plate_points !== null && plate_corners !== null) return null;
  if (!Array.isArray(points) || points.length !== (plate_points === null ? 5 : 2)) return null;
  if (
    !points.every(
      (p) =>
        Array.isArray(p) &&
        p.length === 2 &&
        Number.isFinite(p[0]) &&
        Number.isFinite(p[1]) &&
        p[0] >= 0 &&
        p[0] < width &&
        p[1] >= 0 &&
        p[1] < height
    )
  )
    return null;
  const marks = { ...emptyMarks(), plate: plate_points || [], corners: plate_corners || [] };
  return geometryError(marks, false) ? null : { width, height, plate_points, plate_corners };
}

// Only source pixels of the plate survive a reconnect. Never send the clip ID,
// pose, frame numbers or phone/session identifiers to persistent storage.
async function plateStorage(value) {
  const read = value === undefined;
  if (!desktop) {
    if (read) return storedPlate(JSON.parse(localStorage.getItem(plateKey)));
    if (value === null) localStorage.removeItem(plateKey);
    else localStorage.setItem(plateKey, JSON.stringify(value));
    return value;
  }
  const response = await fetch('/api/plate-memory', {
    cache: 'no-store',
    signal: AbortSignal.timeout(4000),
    ...(read
      ? {}
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(value),
        }),
  });
  const data = await response.json();
  if (!response.ok || (!read && !data?.ok)) throw new Error(data?.error || '보정 저장소를 확인하세요.');
  return read ? storedPlate(data) : value;
}

function matchPlate(meta, plate) {
  return isPhone(meta) && plate && meta.width === plate.width && meta.height === plate.height;
}

function restorePlate(marks, plate) {
  marks.plate = plate.plate_points || [];
  marks.corners = plate.plate_corners || [];
}

function markup() {
  const toolButton = (key) => `<button type="button" data-mark="${key}" style="--cal-color:${tools[key][1]}">
    <span>${tools[key][0]}</span><small></small></button>`;
  return `
  <input id="cal-file" type="file" accept="video/*" hidden>
  <div class="section-header cal-header">
    <h1 class="page-title" id="cal-title">영상 분석</h1>
    <button class="secondary" id="cal-cancel" hidden>취소</button>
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
        <li><div><strong>투구 영상 선택</strong><p>${
          desktop
            ? '첫 6초 안에 투구 한 번이 담긴 고정 카메라 영상을 선택하세요.'
            : '투구 전 타자의 준비 자세가 2초 정도 담긴 고정 카메라 영상을 권장해요.'
        }</p></div></li>
        <li><div><strong>홈플레이트 표시</strong><p>앞변의 양 끝을 찍으면 타자의 어깨와 골반, 무릎을 기준으로 존 높이를 계산해요.</p></div></li>
        ${
          desktop
            ? '<li><div><strong>투구 분석</strong><p>홈플레이트만 표시하면 첫 프레임부터 분석할 수 있어요. 투수와 타자 영역은 필요할 때만 지정하세요.</p></div></li>'
            : '<li><div><strong>투구 시작 지정</strong><p>투수가 움직이기 시작하는 프레임을 정하면 공의 궤적과 참고 판정을 확인할 수 있어요.</p></div></li>'
        }
      </ol>
      <div class="cal-notice">${icon('info')} 업로드한 영상은 이 노트북에 저장됩니다.</div>
    </aside>
  </div>
  <div class="cal-grid" id="cal-editor" hidden>
    <div class="card cal-media">
      <div class="cal-filebar">
        <div>
          <strong id="cal-file-name"></strong>
          <small id="cal-meta"><span id="cal-size"></span><span id="cal-limit" hidden>처음 6초만 분석해요</span></small>
        </div>
        <div class="cal-zoom-bar">
          <button id="cal-zoom-out" class="cal-flat" aria-label="축소" title="축소">−</button>
          <output id="cal-ratio">1×</output>
          <button id="cal-zoom" class="cal-flat" aria-label="확대" title="확대">${icon('plus')}</button>
          <button id="cal-fit" class="cal-flat" aria-label="화면에 맞추기" title="화면에 맞추기">${icon('scan')}<span>맞춤</span></button>
        </div>
      </div>
      <div class="cal-viewport" id="cal-view" tabindex="0" aria-label="위치를 지정할 영상 프레임" aria-describedby="cal-navigation">
        <canvas id="cal-canvas"></canvas>
        <canvas id="cal-overlay" aria-hidden="true"></canvas>
        <span id="cal-loading" role="status"></span>
      </div>
      <div class="cal-seek" id="cal-seek">
        <button class="cal-flat" id="cal-prev" aria-label="이전 프레임" title="이전 프레임">${icon('back')}</button>
        <input type="range" id="cal-frame" min="0" value="0" aria-label="영상 프레임">
        <button class="cal-flat" id="cal-next" aria-label="다음 프레임" title="다음 프레임">${icon('next')}</button>
        <output id="cal-time" for="cal-frame"></output>
      </div>
      <div class="cal-instruction"><span id="cal-dot"></span>
        <div><span id="cal-hint"></span><small id="cal-navigation">휠로 확대 · 드래그로 이동 · 점을 끌거나 선택 후 방향키로 1px씩 조정</small></div>
      </div>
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
        <div id="cal-extra">
        ${desktop ? '<p class="cal-optional">선택 사항</p>' : ''}
        <div class="cal-tools">${toolButton('pitcher')}${toolButton('batter')}${toolButton('height')}</div>
        <label class="cal-toggle"><input type="checkbox" id="cal-manual">${desktop ? '직접 지정한 존 높이로 고정' : '타자 없음 · 수동 존 높이 사용'}</label>
        </div>
      </div>
      <div id="cal-plate-guide" class="cal-section" hidden>
        <h2>고정 카메라 설정</h2>
        <p>홈플레이트의 투수 쪽 모서리 두 곳을 찍으세요. 작게 보이면 마우스 휠로 확대할 수 있어요.</p>
        <p>타자 자세를 확인할 수 없고 지정한 높이도 없으면 앞변 너비로 존 높이를 추정해요.</p>
        <p>저장하면 다음 투구부터 같은 위치를 사용해요. 이 화면에서는 판정하지 않아요.</p>
      </div>
      <div class="cal-section" ${desktop ? 'hidden' : ''}>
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
          <button class="cal-flat" id="cal-forget">보정 초기화</button>
        </div>
        <div class="cal-save-info" role="status">
          <span id="cal-plate-badge" hidden>${icon('check')} 저장한 홈플레이트 적용 중</span>
          <p id="cal-saved-label"></p>
        </div>
      </div>
      <div class="cal-bottom" id="cal-plate-actions" hidden>
        <p id="cal-plate-note" role="status"></p>
        <button class="primary" id="cal-plate-confirm">${icon('check')} 저장하고 돌아가기 <kbd>Space</kbd></button>
      </div>
      <div class="cal-bottom" id="cal-analysis-actions">
        ${desktop ? '<p>홈플레이트를 표시한 뒤 Space를 누르세요.</p>' : ''}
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
  let meta, image, marks, mode, trigger, reference, suggested, plateOnly = false;
  let requestId = 0,
    pendingSuggestion = null,
    debounce;

  const overlay = el('overlay'),
    ink = overlay.getContext('2d');
  const maxZoom = 16;
  let zoom = 1,
    center,
    transform,
    drag,
    hover,
    selectedPoint = -1;
  const clamp = (v, max) => Math.max(0, Math.min(max, v));

  // Geometry always lives in the original upright video. Fit + zoom + pan are
  // display transforms only. Draw the overlay at device resolution for crisp
  // handles and text even when a source pixel spans several screen pixels.
  function project([x, y]) {
    return [transform.x + (x + 0.5) * transform.s, transform.y + (y + 0.5) * transform.s];
  }

  function source([x, y]) {
    return [(x - transform.x) / transform.s, (y - transform.y) / transform.s];
  }

  function pixel(point, bound = false) {
    const [x, y] = source(point).map(Math.floor);
    if (!bound && (x < 0 || y < 0 || x >= meta.width || y >= meta.height)) return null;
    return [clamp(x, meta.width - 1), clamp(y, meta.height - 1)];
  }

  function local(event) {
    const box = view.getBoundingClientRect();
    return [event.clientX - box.left, event.clientY - box.top];
  }

  function redraw() {
    if (!image || !transform) return;
    const { w, h, s, x, y } = transform;
    ink.clearRect(0, 0, w, h);
    const color = tools[mode][1];
    const cursor = hover && pixel(hover, drag?.index >= 0);
    ink.save();
    ink.beginPath();
    ink.rect(x, y, meta.width * s, meta.height * s);
    ink.clip();
    ink.lineWidth = 2;
    ink.lineJoin = 'round';
    ink.font = 'bold 13px system-ui';
    ink.shadowColor = '#000e';
    ink.shadowBlur = 3;
    for (const [key, points] of Object.entries(marks)) {
      if (!points.length) continue;
      const positions = points.map(project);
      if (key === mode && drag?.moved && drag.index >= 0 && cursor) positions[drag.index] = project(cursor);
      ink.strokeStyle = ink.fillStyle = tools[key][1];
      if (key === 'batter' || key === 'pitcher') {
        if (positions.length === 2) {
          const [l, t, r, b] = rectangle(positions);
          ink.strokeRect(l, t, r - l, b - t);
          ink.fillStyle = tools[key][1] + '20';
          ink.fillRect(l, t, r - l, b - t);
        }
      } else if (key === 'height') {
        ink.setLineDash([6, 4]);
        for (const [, py] of positions) {
          ink.beginPath();
          ink.moveTo(0, py);
          ink.lineTo(w, py);
          ink.stroke();
        }
        ink.setLineDash([]);
      } else {
        ink.beginPath();
        for (const point of positions) ink.lineTo(...point);
        if (positions.length === 5) ink.closePath();
        ink.stroke();
      }
      positions.forEach(([px, py], i) => {
        const active = key === mode && selectedPoint === i;
        ink.fillStyle = tools[key][1];
        ink.beginPath();
        ink.arc(px, py, 4, 0, 2 * Math.PI);
        ink.fill();
        if (active) {
          ink.beginPath();
          ink.arc(px, py, 7, 0, 2 * Math.PI);
          ink.stroke();
        }
        if (key === 'corners') ink.fillText(i + 1, px + 8, py - 6);
      });
    }
    ink.restore();
    if (!cursor || (drag?.moved && drag.index < 0)) return;
    const [px, py] = project(cursor);
    ink.save();
    ink.strokeStyle = color;
    ink.lineWidth = 1.5;
    ink.shadowColor = '#000';
    ink.shadowBlur = 3;
    ink.beginPath();
    for (const sign of [-1, 1]) {
      ink.moveTo(px + sign * 5, py);
      ink.lineTo(px + sign * 17, py);
      ink.moveTo(px, py + sign * 5);
      ink.lineTo(px, py + sign * 17);
    }
    ink.stroke();
    ink.font = '600 12px monospace';
    const label = cursor.join(', ');
    const width = ink.measureText(label).width + 14;
    const left = px + width + 20 < w ? px + 15 : px - width - 15;
    const top = py > 42 ? py - 36 : py + 14;
    ink.fillStyle = '#061019d9';
    ink.fillRect(left, top, width, 23);
    ink.fillStyle = '#fff';
    ink.fillText(label, left + 7, top + 16);
    ink.restore();
  }

  function resize() {
    const { width: w, height: h } = view.getBoundingClientRect();
    if (!meta || !center || !w || !h) return;
    const s = Math.min(w / meta.width, h / meta.height) * zoom;
    const x = w / 2 - center[0] * s,
      y = h / 2 - center[1] * s;
    transform = { w, h, x, y, s };
    canvas.style.transform = `translate(${x}px,${y}px) scale(${s})`;
    const ratio = window.devicePixelRatio || 1;
    if (overlay.width !== Math.round(w * ratio) || overlay.height !== Math.round(h * ratio)) {
      overlay.width = Math.round(w * ratio);
      overlay.height = Math.round(h * ratio);
    }
    ink.setTransform(overlay.width / w, 0, 0, overlay.height / h, 0, 0);
    el('ratio').textContent = +zoom.toFixed(1) + '×';
    el('zoom-out').disabled = el('fit').disabled = zoom === 1;
    el('zoom').disabled = zoom === maxZoom;
    redraw();
  }
  new ResizeObserver(resize).observe(view);

  function setCenter(x, y) {
    center = [clamp(x, meta.width), clamp(y, meta.height)];
    resize();
  }

  function magnify(amount, anchor) {
    if (!meta || !transform || drag) return;
    const before = zoom;
    zoom = Math.max(1, Math.min(maxZoom, amount));
    if (zoom === 1) return setCenter(meta.width / 2, meta.height / 2);
    if (!anchor) return resize();
    const [x, y] = source(anchor);
    setCenter(x + ((center[0] - x) * before) / zoom, y + ((center[1] - y) * before) / zoom);
  }

  el('zoom').onclick = () => magnify(zoom * 2);
  el('zoom-out').onclick = () => magnify(zoom / 2);
  el('fit').onclick = () => magnify(1);
  view.addEventListener(
    'wheel',
    (event) => {
      if (!image || !transform || event.ctrlKey || !event.deltaY) return;
      hover = local(event);
      if (!pixel(hover)) return;
      event.preventDefault();
      magnify(zoom * (event.deltaY > 0 ? 0.8 : 1.25), hover);
    },
    { passive: false }
  );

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
    el('camera').hidden = plateOnly || !isPhone(meta);
    if (plateOnly) {
      const error = geometryError(marks, false);
      el('plate-confirm').disabled = !image || !!error;
      el('plate-note').textContent = error || '위치를 확인한 뒤 Space를 누르세요.';
    }
    el('plate-badge').hidden = true;
    if (isPhone(meta)) {
      const samePlate =
        matchPlate(meta, remembered) && JSON.stringify(remembered) === JSON.stringify(plateSnapshot());
      el('forget').hidden = !memoryError && !remembered && !savedCamera();
      el('plate-badge').hidden = !samePlate;
      el('saved-label').textContent =
        remembered && !matchPlate(meta, remembered)
          ? '영상 크기가 달라 이전 홈플레이트를 적용하지 않았어요.'
          : samePlate
            ? '점을 끌어 위치를 조정할 수 있어요.'
            : desktop
              ? '분석하면 홈플레이트가 자동으로 저장돼요.'
              : '분석 시 홈플레이트를 기억해요. 다른 영역도 다시 쓰려면 구도를 저장하세요.';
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
    drag = hover = null;
    view.style.cursor = '';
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
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
    el('loading').hidden = true;
    render();
  }

  function reset() {
    clearTimeout(debounce);
    plateOnly = false;
    el('title').textContent = '영상 분석';
    el('cancel').hidden = el('plate-guide').hidden = el('plate-actions').hidden = true;
    el('extra').hidden = el('analysis-actions').hidden = el('seek').hidden = false;
    ++requestId;
    pendingSuggestion = null;
    meta = image = trigger = reference = null;
    marks = emptyMarks();
    mode = 'plate';
    manual.checked = suggested = false;
    zoom = 1;
    drag = hover = center = transform = null;
    selectedPoint = -1;
    ink.clearRect(0, 0, overlay.width, overlay.height);
    el('editor').hidden = el('replace').hidden = true;
    el('intro').hidden = false;
    canvas.width = canvas.height = 1;
  }

  async function open(next, title, options = {}) {
    reset();
    meta = next;
    if (isPhone(next)) await memoryQueue;
    if (meta !== next) return;
    center = [meta.width / 2, meta.height / 2];
    plateOnly = desktop && isPhone(meta) && !!options.plateOnly;
    const saved = !plateOnly && sessionCamera(meta);
    if (saved) {
      marks = saved.marks;
      manual.checked = saved.manual;
    }
    if (matchPlate(meta, remembered)) restorePlate(marks, remembered);
    if (marks.corners.length) mode = 'corners';
    el('intro').hidden = true;
    el('editor').hidden = false;
    el('replace').hidden = el('extra').hidden = el('analysis-actions').hidden = plateOnly;
    el('cancel').hidden = el('plate-guide').hidden = el('plate-actions').hidden = !plateOnly;
    el('seek').hidden = meta.frames === 1;
    if (plateOnly) el('title').textContent = matchPlate(meta, remembered) ? '홈플레이트 수정' : '홈플레이트 설정';
    el('file-name').textContent = title || (isPhone(meta) ? '스마트폰 수신 영상' : '업로드 영상');
    el('size').textContent =
      `${meta.width} × ${meta.height}  ·  ${+meta.fps.toFixed(2)} fps  ·  ${(meta.frames / meta.fps).toFixed(2)}초`;
    el('limit').hidden = !desktop || meta.frames <= Math.round(6 * meta.fps);
    el('original').href = `/media/${encodeURIComponent(meta.id)}/upload.mp4`;
    canvas.width = meta.width;
    canvas.height = meta.height;
    slider.max = meta.frames - 1;
    resize();
    await showFrame(0);
  }

  let remembered = null,
    memoryError = false;
  // Serialize writes so clearing a calibration wins over an outstanding save.
  let memoryQueue = plateStorage()
    .then((value) => {
      remembered = value;
      callbacks.onSaved?.();
    })
    .catch(() => {
      memoryError = true;
      notify('이전 홈플레이트를 불러오지 못했어요. 이번 영상에서 직접 지정해 주세요.');
    });

  function persist(value, fullCamera = null) {
    memoryQueue = memoryQueue.then(async () => {
      try {
        remembered = await plateStorage(value);
        memoryError = false;
        if (!value) {
          sessionStorage.removeItem(storageKey);
          if (isPhone(meta)) {
            marks = emptyMarks();
            mode = 'plate';
            manual.checked = suggested = false;
            reference = trigger = pendingSuggestion = null;
            selectedPoint = -1;
          }
        } else if (fullCamera) {
          sessionStorage.setItem(storageKey, JSON.stringify(fullCamera));
        }
        render();
        callbacks.onSaved?.();
        return true;
      } catch (e) {
        notify((value ? '보정을 저장하지 못했어요. ' : '보정을 초기화하지 못했어요. ') + e.message);
        return false;
      }
    });
    return memoryQueue;
  }

  async function clearSaved() {
    if (await persist(null)) notify('홈플레이트와 저장한 구도를 초기화했어요.');
  }

  function plateSnapshot() {
    const { width, height } = meta;
    const { plate_points, plate_corners } = geometry(marks, manual.checked);
    return { width, height, plate_points, plate_corners };
  }

  function cameraSnapshot() {
    const { width, height, connection_id } = meta;
    return { width, height, connection_id, marks: structuredClone(marks), manual: manual.checked };
  }

  async function save() {
    const error = geometryError(marks, manual.checked);
    if (error) return notify(error);
    if (await persist(plateSnapshot(), cameraSnapshot())) notify('홈플레이트와 이번 연결의 구도를 저장했어요.');
  }

  async function savePlate() {
    if (!plateOnly || !image || drag) return false;
    const error = geometryError(marks, false);
    if (error) {
      notify(error);
      return false;
    }
    return persist(plateSnapshot());
  }

  function sessionCamera(next) {
    if (remembered && !matchPlate(next, remembered)) return null;
    const saved = matchCamera(next);
    if (saved && remembered) restorePlate(saved.marks, remembered);
    return saved;
  }

  function mark(points, selected = points.length - 1) {
    selectedPoint = selected;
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

  function hit([x, y]) {
    let best = -1,
      radius = 9;
    marks[mode].forEach((point, i) => {
      const [px, py] = project(point);
      const distance = Math.hypot(px - x, py - y);
      if (distance < radius) {
        radius = distance;
        best = i;
      }
    });
    return best;
  }

  function movePoint(index, next) {
    const points = marks[mode].slice();
    points[index] = next;
    mark(points, index);
  }

  view.onpointerdown = (e) => {
    if (!image || !transform || drag || !e.isPrimary || e.button !== 0) return;
    hover = local(e);
    const index = hit(hover);
    drag = { id: e.pointerId, start: hover, center, index, moved: false };
    view.setPointerCapture(e.pointerId);
    view.focus({ preventScroll: true });
    if (index >= 0) selectedPoint = index;
    redraw();
  };
  view.onpointermove = (e) => {
    if (!image || !transform || !e.isPrimary) return;
    hover = local(e);
    if (drag) {
      const dx = hover[0] - drag.start[0],
        dy = hover[1] - drag.start[1];
      if (Math.hypot(dx, dy) >= (drag.index >= 0 ? 1 : 4)) drag.moved = true;
      if (drag.moved && drag.index < 0) {
        view.style.cursor = 'grabbing';
        if (zoom > 1) setCenter(drag.center[0] - dx / transform.s, drag.center[1] - dy / transform.s);
        return;
      }
    }
    view.style.cursor = hit(hover) >= 0 ? 'move' : pixel(hover) ? 'none' : 'default';
    redraw();
  };
  view.onpointerup = (e) => {
    if (drag?.id !== e.pointerId) return;
    const { index, moved, start } = drag;
    drag = null;
    view.style.cursor = '';
    if (e.pointerType !== 'mouse') hover = null;
    if (!image) return;
    const end = local(e);
    if (index >= 0 && moved) return movePoint(index, pixel(end, true));
    const point = pixel(start);
    if (moved || !point || index >= 0 || Math.hypot(end[0] - start[0], end[1] - start[1]) >= 4)
      return redraw();
    const points = marks[mode].length === requiredPoints(mode) ? [] : marks[mode];
    mark([...points, point]);
  };
  view.onpointerleave = () => {
    if (!drag) {
      hover = null;
      redraw();
    }
  };
  view.onlostpointercapture = view.onpointercancel = () => {
    if (drag) {
      drag = hover = null;
      view.style.cursor = '';
      redraw();
    }
  };
  view.onkeydown = (e) => {
    if (!image || drag || e.ctrlKey || e.altKey || e.metaKey) return;
    const delta = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    const point = marks[mode][selectedPoint];
    if (!delta || !point) return;
    e.preventDefault();
    const step = e.shiftKey ? 10 : 1;
    const next = [
      clamp(point[0] + delta[0] * step, meta.width - 1),
      clamp(point[1] + delta[1] * step, meta.height - 1),
    ];
    hover = project(next);
    movePoint(selectedPoint, next);
  };

  for (const button of toolButtons)
    button.onclick = () => {
      mode = button.dataset.mark;
      selectedPoint = -1;
      render();
    };
  el('undo').onclick = () => mark(marks[mode].slice(0, -1));
  el('clear').onclick = () => mark([]);
  manual.onchange = () => {
    if (manual.checked) {
      mode = 'height';
      selectedPoint = -1;
      reference = null;
    }
    render();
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

  el('cancel').onclick = () => callbacks.onCancelPlate?.();
  el('plate-confirm').onclick = () => callbacks.onConfirmPlate?.();
  el('analyze').onclick = () => {
    if (plateOnly) return;
    const error = geometryError(marks, manual.checked);
    if (error) return notify(error);
    if (!desktop && trigger === null) return notify('투구 시작 프레임을 지정하세요.');
    if (
      !desktop &&
      reference !== null &&
      (reference >= trigger || trigger - reference > Math.round(5 * meta.fps))
    ) {
      return notify('준비 자세는 투구 시작 전 5초 이내 프레임으로 선택하세요.');
    }
    const plate = isPhone(meta) ? plateSnapshot() : null;
    const camera = desktop && plate ? cameraSnapshot() : null;
    // A late acceptance must not undo a newer manual save or reset.
    const atSubmission = memoryQueue;
    callbacks.onAnalyze(
      {
        id: meta.id,
        trigger_frame: desktop ? 0 : trigger,
        trigger_source: desktop ? 'first_frame' : suggested ? 'pitcher_motion' : 'manual',
        reference_frame: desktop ? null : reference,
        ...geometry(marks, manual.checked),
      },
      plate ? () => atSubmission === memoryQueue && persist(plate, camera) : undefined
    );
  };
  el('save').onclick = save;
  el('forget').onclick = clearSaved;

  function choose(files) {
    if (plateOnly) return;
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
    isPlateSetup: () => plateOnly,
    savePlate,
    clearSaved,
    hasSaved: () => Boolean(savedCamera()),
    hasPlate: () => !!remembered,
    hasCamera(connectionId) {
      const saved = savedCamera();
      return (
        !!saved &&
        saved.connection_id === connectionId &&
        (!remembered || (saved.width === remembered.width && saved.height === remembered.height))
      );
    },
    hasPitcher(connectionId) {
      const saved = savedCamera();
      return !!saved && saved.connection_id === connectionId && saved.marks.pitcher.length === 2;
    },
    savedConfig(next) {
      const saved = sessionCamera(next);
      if (saved) return geometry(saved.marks, saved.manual);
      if (!desktop || !matchPlate(next, remembered)) return null;
      // After a restart or reconnect only the fixed home plate is reusable.
      const restored = emptyMarks();
      restorePlate(restored, remembered);
      return geometry(restored, false);
    },
  };
}
