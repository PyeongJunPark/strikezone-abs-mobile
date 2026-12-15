// Pre-rendered Korean calls are part of the app. No synthesis or download is
// needed while a pitch is being analyzed.
const labels = { strike: '스트라이크!', ball: '볼!', unknown: '판단 불가.' };

export function createUmpire(notify, env = window) {
  const clips = new Map();
  let current = null;
  let utterance = null;
  let generation = 0;

  function stop() {
    generation++;
    if (current) {
      current.pause();
      current = null;
    }
    if (utterance) {
      utterance = null;
      env.speechSynthesis.cancel();
    }
  }

  function fallback(kind, id) {
    const warn = () => notify('판정음을 재생할 수 없어요. 설정에서 미리 듣기를 눌러 보세요.');
    const synth = env.speechSynthesis;
    const voice = synth?.getVoices().find((v) => v.localService && /^ko(-|$)/i.test(v.lang));
    if (!voice || !env.SpeechSynthesisUtterance) return warn();
    const call = new env.SpeechSynthesisUtterance(labels[kind]);
    call.voice = voice;
    call.lang = voice.lang;
    call.pitch = 0.85;
    call.onend = () => {
      if (id === generation) utterance = null;
    };
    call.onerror = () => {
      if (id === generation) {
        utterance = null;
        warn();
      }
    };
    utterance = call;
    synth.speak(call);
  }

  async function play(kind) {
    if (!Object.hasOwn(labels, kind)) return;
    stop();
    const id = generation;
    try {
      if (!clips.has(kind)) {
        const url = new URL(`./umpire/${kind}.wav`, import.meta.url);
        clips.set(kind, new env.Audio(url.href));
      }
      current = clips.get(kind);
      current.currentTime = 0;
      await current.play();
    } catch {
      // Muting or replacing a pending play rejects its promise. Stay silent in that case.
      if (id !== generation) return;
      current = null;
      clips.delete(kind);
      fallback(kind, id);
    }
  }
  return { play, stop };
}
