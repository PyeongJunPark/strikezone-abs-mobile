// The demo and the original localhost UI use the same clip and job IDs.
const jsonHeaders = { 'Content-Type': 'application/json' };
const offline = '판정 서버에 연결할 수 없습니다. 노트북의 서버를 확인하세요.';

function failure(status, data) {
  const message = data?.error || (status === 503 ? offline : `요청 실패 (HTTP ${status})`);
  return Object.assign(new Error(message), { status });
}

async function request(path, options = {}, timeout = 15000) {
  let response;
  try {
    response = await fetch(path, { cache: 'no-store', signal: AbortSignal.timeout(timeout), ...options });
  } catch (err) {
    if (err.name === 'TimeoutError') throw new Error('서버 응답 시간이 초과됐습니다.');
    throw new Error(offline);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw failure(response.status, data);
  if (data === null) throw new Error('판정 서버의 응답을 읽을 수 없습니다.');
  return data;
}

function clipId(id) {
  if (!/^[a-f0-9]{32}$/.test(id)) throw new Error('영상 ID가 올바르지 않습니다.');
  return id;
}

export function history() {
  return request('/api/history');
}

export async function getResult(id) {
  const result = await request(`/media/${clipId(id)}/result.json`);
  return { ...result, id };
}

export function frameUrl(id, frame) {
  if (!Number.isInteger(frame) || frame < 0) throw new Error('프레임 번호를 확인하세요.');
  return `/api/frame?id=${clipId(id)}&frame=${frame}`;
}

export function upload(file, onProgress) {
  return new Promise((resolve, reject) => {
    if (!file?.size || file.size > 1024 ** 3) throw new Error('1GB 이하의 영상 파일을 선택하세요.');
    // Use XHR for real byte progress. The server accepts raw video, not FormData.
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.responseType = 'json';
    xhr.upload.onprogress = (event) => {
      const percent = Math.floor((100 * event.loaded) / file.size);
      onProgress?.(percent < 100 ? `영상 업로드 중 · ${percent}%` : '영상 정보 확인 중');
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response?.id) resolve(xhr.response);
      else reject(failure(xhr.status, xhr.response));
    };
    xhr.onerror = () => reject(new Error(offline));
    xhr.onabort = () => reject(new Error('영상 업로드가 취소됐습니다.'));
    onProgress?.('영상 업로드 중');
    xhr.send(file);
  });
}

export async function submit(config, onProgress, onAccepted, onDecision) {
  const { job } = await request('/api/analyze', {
    method: 'POST',
    headers: jsonHeaders,
    body: JSON.stringify(config),
  });
  const path = `/api/jobs/${clipId(job)}`;
  await onAccepted?.();
  let after = '', announced = false;
  function announce({ preview, zone_session }) {
    if (!announced && preview) {
      announced = true;
      onDecision?.({ id: job, preview, ...(zone_session && { zone_session }) });
    }
  }
  for (;;) {
    const state = await request(path + after);
    announce(state);
    if (state.status === 'done') {
      const result = await getResult(job);
      announce(result); // Older servers may only expose the call in result.json.
      return result;
    }
    if (state.status === 'error') throw new Error(state.message || '영상 분석에 실패했습니다.');
    if (!['queued', 'running'].includes(state.status)) {
      throw new Error('분석 요청을 찾을 수 없습니다. 판정 기록을 확인하세요.');
    }
    if (!announced) onProgress?.(state.message || (state.status === 'queued' ? '분석 대기 중' : '영상 분석 중'));
    // A revision-aware server waits for a change, waking immediately on a call.
    after = Number.isSafeInteger(state.revision) ? `?after=${state.revision}` : '';
    if (!after) await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}

export function inferenceStatus() {
  return request('/api/inference/status', {}, 3500);
}

export async function phoneStatus() {
  const disabled = {
    enabled: false,
    connected: false,
    busy: false,
    host: null,
    port: null,
    peer: null,
    connection_id: null,
    error: null,
  };
  try {
    const status = await request('/api/phone/status', {}, 4000);
    return { ...disabled, ...status };
  } catch (err) {
    if (err.status === 404) return disabled;
    throw err;
  }
}

export function capturePhone(playhead = null, plateOnly = false) {
  // The receiver expects application/json with a zero-length body. Never retry a DUMP.
  const options = { method: 'POST', headers: jsonHeaders };
  if (playhead !== null) options.body = JSON.stringify({ time: playhead, plate_only: plateOnly });
  return request('/api/phone/capture', options, 30000);
}

export async function suggestStart(meta, config) {
  const { pitcher_roi, batter_roi } = config;
  try {
    return await request(
      '/api/pitch-start',
      {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ id: clipId(meta.id), pitcher_roi, batter_roi }),
      },
      60000
    );
  } catch (err) {
    if (err.status === 404 && err.message !== '영상을 찾을 수 없습니다.') return null;
    throw err;
  }
}
