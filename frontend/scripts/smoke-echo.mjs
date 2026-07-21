// CinemaAI — self-echo rejection checks
//
// Atlas must never interrupt itself because of its own TTS, and must ALWAYS yield to a
// real person. Those two requirements pull in opposite directions, so both are asserted
// here — a guard that rejects everything would pass the first and fail the user.
//
//   npm run smoke:echo
import assert from 'node:assert/strict';
import { classifyResult, echoOverlap, bargeInFloor } from '../src/voice/echo.js';

let passed = 0;
const check = (name, fn) => {
  try { fn(); console.log(`✓ ${name}`); passed++; }
  catch (e) { console.error(`✗ ${name}\n  ${e.message}`); process.exitCode = 1; }
};

const ATLAS_IS_SAYING =
  'The launch campaign centers on a narrative of transformation and connection. '
  + 'Mercer outlined a multi-channel approach across social and email.';

const base = {
  pendingSpeech: ATLAS_IS_SAYING,
  speaking: true,
  micLevel: 0.05,      // loudspeaker bleed on an echo-cancelled stream
  echoFloor: 0.05,
  guardUntil: 0,
  now: 1000,
};

// ---- the regression that motivated this ------------------------------------
check('a long echoed sentence is rejected (old guard capped at 12 chars)', () => {
  const heard = 'the launch campaign centers on a narrative of transformation';
  assert.equal(heard.length > 12, true, 'fixture must exceed the old cap');
  const v = classifyResult({ ...base, heard });
  assert.equal(v.echo, true);
  assert.equal(v.reason, 'text-overlap');
});

check('echo is caught despite ASR casing and punctuation differences', () => {
  const heard = 'MERCER OUTLINED a Multi Channel approach, across social and email!';
  assert.equal(classifyResult({ ...base, heard }).echo, true);
});

check('echo is caught despite ASR word errors', () => {
  // "Mercer" misheard as "mercy", "multi-channel" split — still mostly Atlas's words.
  const heard = 'mercy outlined a multi channel approach across social and femail';
  assert.equal(classifyResult({ ...base, heard }).echo, true);
});

// ---- genuine interruption must survive -------------------------------------
check('a loud, unrelated interruption is NOT rejected', () => {
  const v = classifyResult({
    ...base, heard: 'stop, show me the pricing instead', micLevel: 0.6,
  });
  assert.equal(v.echo, false);
  assert.equal(v.reason, 'barge-in');
});

check('a loud interruption survives even if it shares a word with Atlas', () => {
  const v = classifyResult({
    ...base, heard: 'no, change the campaign completely', micLevel: 0.7,
  });
  assert.equal(v.echo, false);
});

check('a quiet unrelated result while speaking is treated as bleed', () => {
  // Not Atlas's words, but far too quiet to be a person in the room.
  const v = classifyResult({ ...base, heard: 'mumble somewhere far away' });
  assert.equal(v.echo, true);
  assert.equal(v.reason, 'below-echo-floor');
});

check('the barge-in bar rises with the observed echo floor', () => {
  const quietRoom = bargeInFloor(0.02);
  const loudRoom = bargeInFloor(0.30);
  assert.equal(loudRoom > quietRoom, true);
  assert.equal(quietRoom >= 0.14, true, 'never drops below the absolute floor');
});

// ---- when Atlas is silent ---------------------------------------------------
check('nothing is rejected once Atlas is silent and the guard has passed', () => {
  const v = classifyResult({
    ...base, heard: 'the launch campaign centers on a narrative',
    speaking: false, guardUntil: 0, micLevel: 0.02,
  });
  assert.equal(v.echo, false);
  assert.equal(v.reason, 'atlas-silent');
});

check('trailing reverb right after Atlas stops IS rejected', () => {
  const v = classifyResult({
    ...base, heard: 'across social and email', speaking: false,
    guardUntil: 1500, now: 1100,
  });
  assert.equal(v.echo, true);
});

check('a real follow-up during the guard window still gets through', () => {
  // Quiet, but nothing like Atlas's words — the energy gate is deliberately not
  // applied once speaking has stopped, so this must not be swallowed.
  const v = classifyResult({
    ...base, heard: 'actually can we talk about hiring', speaking: false,
    guardUntil: 1500, now: 1100, micLevel: 0.03,
  });
  assert.equal(v.echo, false);
});

// ---- overlap maths ----------------------------------------------------------
check('overlap is 1 for a verbatim echo and 0 for unrelated speech', () => {
  assert.equal(echoOverlap('social and email', ATLAS_IS_SAYING), 1);
  assert.equal(echoOverlap('zebra giraffe helicopter', ATLAS_IS_SAYING), 0);
});

check('empty or absent input never counts as an echo', () => {
  assert.equal(echoOverlap('', ATLAS_IS_SAYING), 0);
  assert.equal(echoOverlap('anything', ''), 0);
  assert.equal(classifyResult({ ...base, heard: '', pendingSpeech: '' }).echo, true,
    'silence while speaking is bleed, not a user');
});


// ---- barge-in must survive a missing meter -----------------------------------
check('interruption is NEVER rejected when the meter is not running', () => {
  // getUserMedia denied / still resolving: micLevel sits at 0 forever. An
  // unguarded energy gate would classify every interruption as bleed and make
  // barge-in impossible — refusing to listen is worse than stopping too eagerly.
  const v = classifyResult({ ...base, heard: 'stop, do something else',
                             micLevel: 0, meterLive: false });
  assert.equal(v.echo, false, 'must not reject when energy is unmeasurable');
});

check('echo is still caught by text when the meter is not running', () => {
  const v = classifyResult({ ...base, meterLive: false,
                             heard: 'the launch campaign centers on a narrative' });
  assert.equal(v.echo, true);
  assert.equal(v.reason, 'text-overlap');
});

check('the energy gate still applies when the meter IS live', () => {
  const v = classifyResult({ ...base, heard: 'mumble far away',
                             micLevel: 0.02, meterLive: true });
  assert.equal(v.echo, true);
  assert.equal(v.reason, 'below-echo-floor');
});

console.log(`\n${passed} echo checks passed.`);
