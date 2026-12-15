// All paths share a 24 px viewBox, including the controls inside the player.
const paths = {
  live: '<circle cx="12" cy="12" r="2" fill="currentColor"/><path d="M7.8 7.8a6 6 0 0 0 0 8.4m8.4 0a6 6 0 0 0 0-8.4M5 5a10 10 0 0 0 0 14m14 0a10 10 0 0 0 0-14"/>',
  video: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="m10 9 5 3-5 3Z"/>',
  history: '<path d="M3 11a9 9 0 1 1 2.3 7.1M3 4.5V11h6M12 7v5l3.5 2"/>',
  speaker: '<path d="M3 9h4l5-4v14l-5-4H3zM16 9a4 4 0 0 1 0 6m3-9a8 8 0 0 1 0 12"/>',
  muted: '<path d="M3 9h4l5-4v14l-5-4H3zM16 10l5 5m-5 0 5-5"/>',
  phone: '<rect x="5.5" y="2" width="13" height="20" rx="2.5"/><path d="M11 18.5h2"/>',
  settings:
    '<path d="m9.6 4 .5-2h3.8l.5 2 2.2.9 1.8-1.1 2.6 2.7-1 1.8.9 2.1 2 .5v3.3l-2 .6-.9 2 1 1.7-2.6 2.7-1.8-1.1-2.2.9-.5 2h-3.8l-.5-2-2.2-.9-1.8 1.1L3 18.5l1-1.7-.9-2-2-.6v-3.3l2-.5L4 8.3 3 6.5l2.6-2.7 1.8 1.1Z"/><circle cx="12" cy="12.5" r="3.5"/>',
  play: '<path d="m6 4 14 8-14 8Z" fill="currentColor"/>',
  pause: '<path d="M7 5v14M17 5v14" stroke-width="4"/>',
  back: '<path d="M5 5v14M19 5 9 12l10 7Z"/>',
  next: '<path d="M19 5v14M5 5l10 7-10 7Z"/>',
  expand: '<path d="M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5"/>',
  shrink: '<path d="M4 9h5V4m6 0v5h5M9 20v-5H4m16 0h-5v5"/>',
  chevronRight: '<path d="m9 5 7 7-7 7"/>',
  chevronLeft: '<path d="m15 5-7 7 7 7"/>',
  chevronDown: '<path d="m5 9 7 7 7-7"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  scan: '<path d="M9 3H5a2 2 0 0 0-2 2v4m12-6h4a2 2 0 0 1 2 2v4M3 15v4a2 2 0 0 0 2 2h4m12-6v4a2 2 0 0 1-2 2h-4"/><circle cx="12" cy="12" r="4"/>',
  target:
    '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.5"/><path d="M12 1v4m0 14v4M1 12h4m14 0h4"/>',
  list: '<path d="M8 5h13M8 12h13M8 19h13M3 5h.2M3 12h.2M3 19h.2" stroke-width="2.2"/>',
  grid: '<rect x="3" y="3" width="18" height="18" rx="1.5"/><path d="M9 3v18m6 0V3M3 9h18M3 15h18"/>',
  demo: '<path d="M9 3h6M10 3v6l-6 10a1.4 1.4 0 0 0 1 2h14a1.4 1.4 0 0 0 1-2L14 9V3M8 14h8"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  upload: '<path d="M12 16V3M7 8l5-5 5 5M4 16v5h16v-5"/>',
  save: '<path d="M5 3h11l5 5v13H3V3h2m2 0v6h9V3M7 21v-7h10v7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  plus: '<path d="M12 4v16M4 12h16"/>',
  undo: '<path d="M3 4v7h7M3 11l5-4a8 8 0 1 1 0 13"/>',
  reset: '<path d="M3 4v6h6M3 10a9 9 0 1 1 1 7"/>',
  arrowRight: '<path d="M3 12h17m-7-7 7 7-7 7"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.2"/>',
  folder: '<path d="M2 6a2 2 0 0 1 2-2h6l2 3h8a2 2 0 0 1 2 2v11H2Z"/>',
  bolt: '<path d="M14 2 4 14h7l-1 8 10-13h-7Z"/>',
  camera: '<path d="M8 6l2-3h4l2 3h4a2 2 0 0 1 2 2v11H2V8a2 2 0 0 1 2-2Z"/><circle cx="12" cy="12.5" r="4"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5"/>',
  pitch:
    '<path d="M1 9h5m-6 3h4m-2 3h4"/><circle cx="15" cy="12" r="7.5"/><path d="M10.7 6a8 8 0 0 1 0 12m8.6 0a8 8 0 0 1 0-12" stroke-width="1.4"/>',
};
export function icon(name) {
  return (
    '<svg aria-hidden="true" class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
    paths[name] +
    '</svg>'
  );
}
