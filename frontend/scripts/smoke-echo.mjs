// CinemaAI — self-echo rejection checks
//
// Two requirements pull in opposite directions and both must hold:
//   * Atlas must never interrupt himself because of his own TTS bleeding back in.
//   * Atlas must ALWAYS stop when a real person speaks over him.
//
// The decision turns on NOVELTY: did the user contribute words Atlas is not
// saying? During a real barge-in the mic hears both voices, so the transcript
// contains echo AND the user's own words — any novel content means a person is
// there. Pure echo (Atlas alone) is the only thing rejected.
//
//   npm run smoke:echo
import assert from 'node:assert/strict';
import { classifyResult, novelty, echoOverlap } from '../src/voice/echo.js';

let passed = 0;
const check = (name, fn) => {
  try { fn(); console.log(`✓ ${name}`); passed++; }
  catch (e) { console.error(`✗ ${name}\n  ${e.message}`); process.exitCode = 1; }
};

const ATLAS_IS_SAYING =
  'The launch campaign centers on a narrative of transformation and connection. '
  + 'Mercer outlined a multi-channel approach across social and email.';

const base = { pendingSpeech: ATLAS_IS_SAYING, speaking: true, guardUntil: 0, now: 1000 };

// ---- barge-in must win, even mixed with echo (the reported bug) -------------
check('interruption wins even when the transcript is mostly Atlas echo', () => {
  // Realistic barge-in capture: the user's words plus Atlas bleeding back in.
  const heard = 'no stop do the pricing instead the launch campaign centers on a narrative';
  const v = classifyResult({ ...base, heard });
  assert.equal(v.echo, false, 'must not reject — the user contributed novel words');
  assert.equal(v.reason, 'barge-in');
});

check('a short interruption over Atlas is caught', () => {
  const v = classifyResult({ ...base, heard: 'wait, change the direction' });
  assert.equal(v.echo, false);
  assert.equal(v.reason, 'barge-in');
});

check('a single novel content word is enough to interrupt', () => {
  // "stop" is not in Atlas's sentence and is not a stopword.
  const v = classifyResult({ ...base, heard: 'stop' });
  assert.equal(v.echo, false);
});

check('interruption survives whatever the mic energy is (no energy gate)', () => {
  // Energy is no longer part of the decision; novel content alone decides.
  const v = classifyResult({ ...base, heard: 'actually lets do something else' });
  assert.equal(v.echo, false);
});

// ---- pure echo must still be rejected ---------------------------------------
check('a verbatim echo of Atlas is rejected', () => {
  const v = classifyResult({ ...base, heard: 'the launch campaign centers on a narrative of transformation' });
  assert.equal(v.echo, true);
  assert.equal(v.reason, 'self-echo');
});

check('echo is rejected despite ASR casing and punctuation', () => {
  const v = classifyResult({ ...base, heard: 'MERCER OUTLINED a Multi Channel approach, across social and email!' });
  assert.equal(v.echo, true);
});

check('echo whose only non-Atlas tokens are stopwords is still rejected', () => {
  // ASR added filler function words but no real content of the user's own.
  const v = classifyResult({ ...base, heard: 'the the launch campaign and a narrative' });
  assert.equal(v.echo, true);
});

// ---- guard window after Atlas stops -----------------------------------------
check('trailing reverb right after Atlas stops is rejected', () => {
  const v = classifyResult({ ...base, heard: 'across social and email', speaking: false, guardUntil: 1500, now: 1100 });
  assert.equal(v.echo, true);
});

check('a real follow-up during the guard window gets through', () => {
  const v = classifyResult({ ...base, heard: 'can we talk about hiring instead', speaking: false, guardUntil: 1500, now: 1100 });
  assert.equal(v.echo, false);
});

check('once Atlas is silent and the guard has passed, nothing is rejected', () => {
  const v = classifyResult({ ...base, heard: 'the launch campaign', speaking: false, guardUntil: 0 });
  assert.equal(v.echo, false);
  assert.equal(v.reason, 'atlas-silent');
});

// ---- novelty maths ----------------------------------------------------------
check('novelty isolates the user\'s own words from the echo', () => {
  const { novelContent } = novelty('stop change the pricing across social', ATLAS_IS_SAYING);
  // "stop", "change", "pricing" are the user's; "across"/"social" are Atlas's, "the" a stopword.
  assert.deepEqual(novelContent.sort(), ['change', 'pricing', 'stop']);
});

check('a pure echo has zero novel content', () => {
  assert.equal(novelty('across social and email', ATLAS_IS_SAYING).novelContent.length, 0);
});

check('empty input is never a barge-in while speaking', () => {
  const v = classifyResult({ ...base, heard: '' });
  assert.equal(v.echo, true, 'silence while speaking is bleed, not a person');
});

check('overlap is still computed for telemetry', () => {
  assert.equal(echoOverlap('social and email', ATLAS_IS_SAYING), 1);
  assert.equal(echoOverlap('zebra giraffe helicopter', ATLAS_IS_SAYING), 0);
});

console.log(`\n${passed} echo checks passed.`);
