import { icon } from './icons.js';
import { drawPitch } from './visualization.js';

const $ = (id) => document.getElementById(id);
const video = $('video'),
  seek = $('seek');
function format(time) {
  const tenths = Math.round(time * 10);
  return (
    Math.floor(tenths / 600) + ':' + String(Math.floor(tenths / 10) % 60).padStart(2, '0') + '.' + (tenths % 10)
  );
}

export function createPlayer(notify) {
  let result,
    elapsed = 0,
    duration = 0,
    speed = 1,
    anim = 0,
    lastTime = 0,
    atPoster = false;
  let hideTimer;
  function showControls() {
    clearTimeout(hideTimer);
    $('player').classList.remove('clean');
    if (!video.paused) hideTimer = setTimeout(() => $('player').classList.add('clean'), 1800);
  }
  $('player').onpointermove = showControls;
  $('player').onfocusin = showControls;
  function render() {
    const value = duration ? Math.round((1000 * elapsed) / duration) : 0;
    seek.value = value;
    seek.style.setProperty('--pos', value / 10 + '%');
    $('elapsed').textContent = format(elapsed);
    $('duration').textContent = format(duration);
    if (result?.sample) drawPitch($('trajectory'), result, elapsed);
  }
  function playing(isPlaying) {
    const label = isPlaying ? '일시 정지' : '재생';
    $('play').innerHTML = icon(isPlaying ? 'pause' : 'play');
    $('play').setAttribute('aria-label', label);
    $('play').title = label;
  }
  function pause() {
    cancelAnimationFrame(anim);
    anim = 0;
    video.pause();
    playing(false);
  }
  function tick(now) {
    elapsed = Math.min(duration, elapsed + ((now - lastTime) * speed) / 1000);
    lastTime = now;
    render();
    if (elapsed < duration) anim = requestAnimationFrame(tick);
    else pause();
  }
  function toggle() {
    if (!result) return;
    if (anim || !video.paused) return pause();
    if (result.sample) {
      if (atPoster || elapsed >= duration) elapsed = 2.56;
      atPoster = false;
      lastTime = performance.now();
      anim = requestAnimationFrame(tick);
      playing(true);
    } else {
      if (video.ended) video.currentTime = 0;
      video.play().catch(() => notify('이 브라우저에서 재생하지 못했어요. 영상을 저장해 확인하세요.'));
    }
  }
  function jump(seconds) {
    pause();
    atPoster = false;
    elapsed = Math.min(duration, Math.max(0, seconds));
    if (!result.sample) video.currentTime = elapsed;
    render();
  }
  function rate(value) {
    speed = value;
    video.playbackRate = speed;
    for (const el of document.querySelectorAll('[data-rate]'))
      el.setAttribute('aria-pressed', Number(el.dataset.rate) === speed);
  }
  function load(r) {
    pause();
    result = r;
    atPoster = !!r?.sample;
    showControls();
    $('empty').hidden = Boolean(r);
    $('sampleScene').hidden = !r?.sample;
    video.hidden = !r || r.sample;
    $('overlay').hidden = !r?.sample;
    $('saveVideo').hidden = video.hidden;
    $('controls').hidden = $('screenTop').hidden = !r;
    if (video.hasAttribute('src')) {
      video.removeAttribute('src');
      video.removeAttribute('poster');
      video.load();
    }
    if (!r) return;
    $('sourceLabel').textContent = r.sample ? '예시 리플레이' : '분석 리플레이';
    if (r.sample) {
      duration = 4.5;
      elapsed = 3.8;
      $('trajectory').dataset.drawn = '';
    } else {
      duration = 0;
      elapsed = 0;
      video.poster = '/media/' + r.id + '/poster.jpg';
      $('saveVideo').href = video.src = '/media/' + r.id + '/analysis.mp4';
      video.playbackRate = speed;
    }
    render();
  }
  video.onloadedmetadata = () => {
    duration = Number.isFinite(video.duration) ? video.duration : 0;
    video.playbackRate = speed;
    render();
  };
  video.onplay = () => {
    playing(true);
    showControls();
  };
  video.onpause = () => {
    playing(false);
    showControls();
  };
  video.ontimeupdate = () => {
    if (result && !result.sample) {
      elapsed = video.currentTime;
      render();
    }
  };
  video.onerror = () => {
    if (result && !result.sample) notify('결과 영상 파일을 재생할 수 없어요.');
  };
  $('overlay').onclick = (e) => {
    const hidden = $('trajectory').toggleAttribute('hidden');
    e.currentTarget.setAttribute('aria-pressed', !hidden);
  };
  $('play').onclick = toggle;
  video.onclick = $('sampleScene').onclick = toggle;
  $('prevFrame').onclick = () => jump(elapsed - 1 / (result.metadata?.fps || 30));
  $('nextFrame').onclick = () => jump(elapsed + 1 / (result.metadata?.fps || 30));
  seek.oninput = () => jump((Number(seek.value) * duration) / 1000);
  for (const b of document.querySelectorAll('[data-rate]')) b.onclick = () => rate(Number(b.dataset.rate));
  $('fullscreen').onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await $('player').requestFullscreen();
    } catch {
      notify('이 환경에서는 전체 화면을 사용할 수 없어요.');
    }
  };
  document.onfullscreenchange = () => {
    $('fullscreen').innerHTML = icon(document.fullscreenElement ? 'shrink' : 'expand');
    $('fullscreen').setAttribute('aria-label', document.fullscreenElement ? '전체 화면 종료' : '전체 화면');
  };
  rate(1);
  return { load, pause, toggle };
}
