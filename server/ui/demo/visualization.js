const strike = 'STRIKE_ESTIMATE',
  ball = 'BALL_ESTIMATE';
export const tone = (r) => (r?.preview === strike ? 'strike' : r?.preview === ball ? 'ball' : 'unknown');
export const call = (r) => ({ strike: 'STRIKE', ball: 'BALL', unknown: '판단 불가' })[tone(r)];
export const sequence = (n) => String(n).padStart(2, '0');
export const zoneOf = (r) => r?.zone ?? r?.zone_session?.zone;
export const usesPlateEstimate = (r) => Boolean(zoneOf(r) && r.zone_session?.height_source === 'plate_estimate');

// All marks use the original, upright frame, never the letterboxed result video.
export function relativePoint(r) {
  const z = zoneOf(r),
    xy = r?.position?.center_xy;
  if (z?.length !== 4 || xy?.length !== 2 || ![...z, ...xy].every(Number.isFinite)) return null;
  const [l, t, right, b] = z;
  if (right <= l || b <= t) return null;
  return [(xy[0] - l) / (right - l), (xy[1] - t) / (b - t)];
}
export function locationName(r) {
  const p = relativePoint(r);
  if (!p) return '위치 미확인';
  const [x, y] = p;
  const row = y < 0 ? '높게 벗어남' : y > 1 ? '낮게 벗어남' : y < 1 / 3 ? '상단' : y > 2 / 3 ? '하단' : '중단';
  if (x < 0 || x > 1) return x < 0 ? '왼쪽 벗어남' : '오른쪽 벗어남';
  if (y < 0 || y > 1) return row;
  if (x >= 1 / 3 && x <= 2 / 3 && row === '중단') return '정중앙';
  return (x < 1 / 3 ? '왼쪽' : x > 2 / 3 ? '오른쪽' : '가운데') + ' ' + row;
}
export function evidence(r) {
  return (
    {
      observed: '관측 위치',
      predicted: '예측 위치',
      interpolated: '보간 위치',
      short_extrapolation: '단기 예측',
    }[r?.position?.source] || '근거 부족'
  );
}

// The same zone-relative coordinates serve a single call and the session map.
// Out-of-range coordinates are counted separately, never pinned to the edge.
export function zonePlot(records, mini = false) {
  const parts = [];
  const colors = { strike: '#ff5362', ball: '#57adff', unknown: '#9daabb' };
  const rect = (x, y, w, h, style) =>
    parts.push(`<rect x="${x}" y="${y}" width="${w}" height="${h}" ${style}/>`);
  const line = (x, y, x2, y2, stroke, width = 1, opacity = 1) =>
    parts.push(
      `<path d="M${x} ${y}L${x2} ${y2}" stroke="${stroke}" stroke-width="${width}" opacity="${opacity}"/>`
    );
  const dots = records.map((r) => ({ p: relativePoint(r), color: colors[tone(r)] })).filter((d) => d.p);
  const [w, h] = [150, 186],
    left = 105,
    top = 34;
  if (!mini) {
    // Fine registration marks around the zone, with the plate below.
    for (let i = -10; i <= 10; i++) {
      for (let j = -6; j <= 6; j++) {
        if (Math.abs(i) > 4 || Math.abs(j) > 4) {
          parts.push(
            `<circle cx="${180 + i * 17}" cy="${127 + j * 17}" r=".95" fill="#8495ab" opacity=".23"/>`
          );
        }
      }
    }
    for (let i = 0; i <= 12; i++) {
      const len = i % 4 === 0 ? 10 : 5;
      const y = top + (i * h) / 12,
        x = left + (i * w) / 12;
      for (const side of [-1, 1]) {
        line(180 + side * 87, y, 180 + side * (87 + len), y, '#6c8097', 1.2, 0.8);
        line(x, 127 + side * 104, x, 127 + side * (104 + len / 1.5), '#6c8097', 1.2, 0.8);
      }
    }
    parts.push(
      '<path d="M110 247h140l-9 12-61 20-61-20Z" fill="#9aacbf" fill-opacity=".11" stroke="#95a4b9" stroke-width="1.6" stroke-linejoin="round"/>'
    );
  }
  rect(
    left,
    top,
    w,
    h,
    `fill="#1e2c3c" stroke="${mini ? '#8192aa' : '#d0deed'}" stroke-width="${mini ? 5 : 2.3}"`
  );
  if (!mini && dots.length === 1 && records.length === 1) {
    const {
      p: [x, y],
      color,
    } = dots[0];
    if (x >= 0 && x < 1 && y >= 0 && y < 1)
      rect(
        left + Math.floor(x * 3) * 50,
        top + Math.floor(y * 3) * 62,
        50,
        62,
        `fill="${color}" opacity=".14"`
      );
  }
  for (let n = 1; n < 3; n++) {
    line(left + n * 50, top, left + n * 50, top + h, '#9cacc0', mini ? 4 : 1.3, 0.68);
    line(left, top + n * 62, left + w, top + n * 62, '#9cacc0', mini ? 4 : 1.3, 0.68);
  }
  let outside = 0;
  for (const {
    p: [rx, ry],
    color,
  } of dots) {
    const x = left + w * rx,
      y = top + h * ry;
    if (x < (mini ? 57 : 16) || x > (mini ? 303 : 344) || y < 13 || y > 270) {
      outside++;
      continue;
    }
    const single = !mini && records.length === 1;
    if (single) {
      parts.push(
        `<circle cx="${x}" cy="${y}" r="24" fill="${color}" opacity=".12"/><circle cx="${x}" cy="${y}" r="17" fill="${color}" opacity=".28"/>`
      );
    }
    parts.push(
      `<circle cx="${x}" cy="${y}" r="${mini ? 19 : single ? 10 : 7.5}" stroke="#f7faff" stroke-width="${mini ? 4 : single ? 2.5 : 1.5}" fill="${color}"/>`
    );
  }
  if (outside && !mini)
    parts.push(
      `<text x="348" y="273" text-anchor="end" font-size="12" fill="#bccddd">범위 밖 ${outside}개</text>`
    );
  return `<svg class="${mini ? 'zone-mini' : 'zone-chart'}" viewBox="${mini ? '38 0 284 254' : '0 0 360 290'}" aria-hidden="true">${parts.join('')}</svg>`;
}

// A simulated track on a still, separated from server results at every step.
const sampleZone = [748, 306, 959, 599];
const examples = [
  [0.28, 0.22],
  [1.24, 0.65],
  [0.48, 0.45],
  [0.81, 0.79],
  [-0.22, 0.26],
  [0.38, 1.06],
  [0.78, 0.22],
  [0.54, 0.65],
  [1.26, 0.86],
  [0.15, 0.49],
  [0.76, 0.12],
  null,
  [0.45, -0.1],
  [0.17, 0.79],
];
export function samplePitch(number) {
  const p = examples[(number - 1) % examples.length];
  return {
    id: 'sample-' + number,
    number,
    sample: true,
    zone: sampleZone,
    preview: !p ? 'UNJUDGEABLE' : p.every((a) => a >= 0 && a <= 1) ? strike : ball,
    metadata: { fps: 30, frames: 135, width: 1672, height: 941 },
    position: p && { center_xy: [748 + 211 * p[0], 306 + 293 * p[1]], frame_index: 106, source: 'observed' },
    reason: p ? '시연용 가상 투구 위치' : '공 추적 중단 예시',
  };
}

export function drawPitch(svg, r, seconds) {
  // Project an illustrative 3D path onto the image. No frame is treated as a detection.
  const t = Math.min(1, Math.max(0, (seconds - 2.68) / 0.85));
  const [tx, ty] = r.position?.center_xy ?? [870, 465];
  const path = (u) => {
    const depth = 0.44 + 0.56 * u;
    const shift = ((1 - u) * 0.44) / depth;
    return [tx + (1480 - tx) * shift, ty + (320 - ty) * shift - (170 * u * (1 - u)) / depth];
  };
  if (t === 0) svg.replaceChildren();
  else if (svg.dataset.drawn === r.id && t === 1) return;
  svg.dataset.drawn = t === 1 ? r.id : '';
  const [l, top, bottomX, bottomY] = r.zone;
  const w = bottomX - l,
    h = bottomY - top;
  const trail = [];
  // Fading observations move towards the catch with the simulated clock.
  const progress = r.position ? t : Math.min(t, 0.64);
  for (let i = 0; i <= progress * 80; i++) trail.push(path(i / 80).join(','));
  const [cx, cy] = path(progress),
    radius = 14 / (0.44 + 0.56 * progress);
  let flight = '';
  if (t > 0) {
    const dots = Array.from({ length: Math.floor(progress * 15) }, (_, n) => {
      const [x, y] = path(n / 15);
      return `<circle cx="${x}" cy="${y}" r="${4 + n * 0.16}" fill="#bbfff3" opacity="${0.4 + n / 26}"/>`;
    });
    flight = `<polyline points="${trail.join(' ')}" stroke="url(#trail)" stroke-width="5" fill="none"/>${dots.join('')}`;
    if (r.position || t <= 0.64)
      flight += `<g transform="translate(${cx} ${cy})"><circle r="${radius + 10}" stroke="#46eed0" stroke-width="3" fill="#46eed0" fill-opacity=".24"/><circle r="${radius}" fill="white"/></g>`;
  }
  svg.innerHTML = `<defs><linearGradient id="trail"><stop stop-color="#43f9d4"/><stop offset="1" stop-color="#43f9d4" stop-opacity=".15"/></linearGradient></defs>
    <rect x="${l}" y="${top}" width="${w}" height="${h}" fill="#00ffd2" fill-opacity=".07" stroke="#63ffe1" stroke-width="4"/>
    <path d="M${l + w / 3} ${top}v${h} M${l + (w * 2) / 3} ${top}v${h} M${l} ${top + h / 3}h${w} M${l} ${top + (h * 2) / 3}h${w}" fill="none" stroke="#eafffb" stroke-width="2.4" opacity=".73" stroke-dasharray="8 5"/>
    ${flight}`;
}
