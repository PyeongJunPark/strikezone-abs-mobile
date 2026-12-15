// node --test server/tests/test_demo_umpire.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { createUmpire } from '../ui/demo/umpire.js';

const korean = { lang: 'ko-KR', localService: true };
const otherVoices = [
  { lang: 'ko-KR', localService: false },
  { lang: 'en-US', localService: true },
];
const failPlayback = () => Promise.reject(new Error('Audio unavailable'));

// Inject every audio interface so these tests never use a speaker or a network voice.
function setup(play = () => Promise.resolve()) {
  const clips = [],
    spoken = [],
    warnings = [];
  const env = {
    Audio: class {
      constructor(url) {
        this.url = url;
        this.starts = [];
        this.pauses = 0;
        clips.push(this);
      }
      play() {
        this.starts.push(this.currentTime);
        return play();
      }
      pause() {
        this.pauses++;
      }
    },
    SpeechSynthesisUtterance: class {
      constructor(text) {
        this.text = text;
      }
    },
    speechSynthesis: {
      getVoices: () => [...otherVoices, korean],
      speak: (call) => spoken.push(call),
      cancel: () => {
        env.cancels++;
      },
    },
    cancels: 0,
  };
  const umpire = createUmpire((message) => warnings.push(message), env);
  return { umpire, clips, env, spoken, warnings };
}

test('All verdicts use their bundled WAV and each new call pauses the previous one', async () => {
  const { umpire, clips, spoken, warnings } = setup();
  const kinds = ['strike', 'ball', 'unknown'];
  for (const kind of kinds) await umpire.play(kind);
  assert.deepEqual(
    clips.map((clip) => clip.url),
    kinds.map((kind) => new URL(`../ui/demo/umpire/${kind}.wav`, import.meta.url).href)
  );
  await umpire.play('constructor');
  assert.deepEqual(
    clips.map((clip) => clip.pauses),
    [1, 1, 0]
  );
  umpire.stop();
  umpire.stop();
  assert.equal(clips[2].pauses, 1);
  assert.deepEqual(spoken, []);
  assert.deepEqual(warnings, []);
});

test('A repeated verdict rewinds the cached clip before playing', async () => {
  const { umpire, clips } = setup();
  await umpire.play('ball');
  clips[0].currentTime = 0.75;
  await umpire.play('ball');
  assert.equal(clips.length, 1);
  assert.equal(clips[0].pauses, 1);
  assert.deepEqual(clips[0].starts, [0, 0]);
});

for (const action of ['mute', 'replace']) {
  test(`A late play rejection after ${action} never triggers speech or a warning`, async () => {
    let reject;
    const pending = new Promise((_, fail) => {
      reject = fail;
    });
    let first = true;
    const { umpire, clips, spoken, warnings } = setup(() => {
      if (!first) return Promise.resolve();
      first = false;
      return pending;
    });
    const previous = umpire.play('strike');
    if (action === 'mute') umpire.stop();
    else await umpire.play('ball');
    assert.equal(clips[0].pauses, 1);
    reject(new Error('Playback interrupted'));
    await previous;
    assert.deepEqual(spoken, []);
    assert.deepEqual(warnings, []);
    if (action === 'replace') {
      umpire.stop();
      assert.equal(clips[1].pauses, 1);
    }
  });
}

test('Playback failures use a local Korean voice and ignore events from canceled utterances', async () => {
  const { umpire, env, spoken, warnings } = setup(failPlayback);
  await umpire.play('strike');
  await umpire.play('ball');
  assert.equal(env.cancels, 1);
  spoken[0].onerror();
  spoken[0].onend();
  umpire.stop();
  assert.equal(env.cancels, 2);
  spoken[1].onerror();
  await umpire.play('unknown');
  assert.deepEqual(
    spoken.map((call) => call.text),
    ['스트라이크!', '볼!', '판단 불가.']
  );
  for (const call of spoken) {
    assert.equal(call.voice, korean);
    assert.equal(call.lang, korean.lang);
  }
  spoken[2].onend();
  umpire.stop();
  assert.equal(env.cancels, 2);
  assert.deepEqual(warnings, []);
});

test('Without Audio support a local Korean voice still works', async () => {
  const { umpire, env, spoken, warnings } = setup();
  delete env.Audio;
  await umpire.play('strike');
  assert.equal(spoken[0].voice, korean);
  assert.deepEqual(warnings, []);
});

test('Missing synthesis support or missing local Korean voices warn without speaking', async () => {
  for (const missing of ['speechSynthesis', 'SpeechSynthesisUtterance', 'localVoice']) {
    const { umpire, env, spoken, warnings } = setup(failPlayback);
    if (missing === 'localVoice') env.speechSynthesis.getVoices = () => otherVoices;
    else delete env[missing];
    await umpire.play('ball');
    assert.deepEqual(spoken, []);
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /판정음/);
  }
});

test('A live synthesis error warns once and the next call retries the failed audio', async () => {
  const { umpire, clips, spoken, warnings } = setup(failPlayback);
  await umpire.play('ball');
  spoken[0].onerror();
  assert.equal(warnings.length, 1);
  await umpire.play('ball');
  assert.equal(clips.length, 2);
  assert.equal(clips[1].url, clips[0].url);
});
