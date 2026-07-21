// CinemaAI — Self-echo rejection
//
// Decides whether a speech-recognition result is Atlas hearing itself.
//
// ROOT CAUSE this exists to solve: SpeechRecognition opens its OWN microphone
// capture. The echoCancellation / noiseSuppression / autoGainControl constraints
// requested in AtlasOS.startMicMeter() apply to a different MediaStream — the level
// meter — and never touch the recognition path. Verified against the live API: the
// recognizer exposes only grammars, lang, continuous, interimResults, maxAlternatives,
// processLocally and phrases. There is no audio-constraint surface, and no way to
// attach a MediaStream to it.
//
// Since AEC cannot be applied to STT from the page, rejection happens on the results,
// using two independent signals:
//
//   TEXT    does the transcript overlap what Atlas is CURRENTLY saying? Compared
//           against the full pending utterance, not the rendered caption (which is
//           updated per word by onboundary and therefore races the audio), using token
//           overlap rather than indexOf (ASR differs in casing, punctuation and word
//           errors), with NO length cap — the previous `heard.length < 12` test let
//           whole echoed sentences through untouched.
//
//   ENERGY  is the microphone actually loud enough for a person in the room? The meter
//           stream IS echo-cancelled, so loudspeaker bleed sits near the noise floor
//           while a real speaker is well above it.
//
// Pure and dependency-free so it can be unit tested directly; AtlasOS supplies the
// state and owns none of this logic.

/** Overlap ratio at or above which a transcript is treated as Atlas's own words. */
export const ECHO_OVERLAP_THRESHOLD = 0.5;

/** Absolute floor for accepting an interruption, whatever the room is doing. */
export const MIN_BARGE_IN_LEVEL = 0.14;

/** How far above the observed echo floor a real speaker must sit. */
export const BARGE_IN_MARGIN = 1.8;

/** How long after Atlas stops speaking that trailing reverb is still rejected (ms). */
export const ECHO_GUARD_MS = 700;

export function tokens(text) {
  return String(text || '').toLowerCase().match(/[a-z0-9']+/g) || [];
}

/**
 * Fraction of the heard tokens that appear in what Atlas is currently saying.
 * 1 means every word came from Atlas's own sentence; 0 means none did.
 */
export function echoOverlap(heard, pendingSpeech) {
  const heardTokens = tokens(heard);
  if (!heardTokens.length) return 0;
  const pending = new Set(tokens(pendingSpeech));
  if (!pending.size) return 0;
  let hits = 0;
  for (const t of heardTokens) if (pending.has(t)) hits++;
  return hits / heardTokens.length;
}

/**
 * Minimum mic energy to accept an interruption while Atlas speaks.
 * Tracks the observed echo floor, so a loud room or high output volume raises the bar
 * automatically instead of being hard-coded to one environment.
 */
export function bargeInFloor(echoFloor) {
  return Math.max(MIN_BARGE_IN_LEVEL, (echoFloor || 0) * BARGE_IN_MARGIN);
}

/**
 * @param {object} s
 * @param {string} s.heard          transcript from the recognizer
 * @param {string} s.pendingSpeech  everything Atlas is saying this turn
 * @param {boolean} s.speaking      is TTS currently producing audio
 * @param {number} s.micLevel       0..1 RMS from the echo-cancelled meter stream
 * @param {boolean} s.meterLive     is the meter actually reporting? When false the
 *                                  energy gate is skipped entirely and text overlap
 *                                  alone decides, so barge-in still works without a
 *                                  working analyser.
 * @param {number} s.echoFloor      observed bleed level while speaking
 * @param {number} s.guardUntil     timestamp until which trailing reverb is rejected
 * @param {number} s.now            performance.now()
 * @returns {{echo: boolean, reason: string, overlap: number}}
 */
export function classifyResult({ heard, pendingSpeech, speaking, micLevel,
                                 echoFloor, guardUntil, now,
                                 meterLive = false }) {
  const overlap = echoOverlap(heard, pendingSpeech);
  const inGuardWindow = guardUntil != null && now < guardUntil;

  // Nothing is playing and nothing just finished — it can only be the user.
  if (!speaking && !inGuardWindow) {
    return { echo: false, reason: 'atlas-silent', overlap };
  }

  // Half the words coming back out of Atlas's own sentence is not a coincidence.
  if (overlap >= ECHO_OVERLAP_THRESHOLD) {
    return { echo: true, reason: 'text-overlap', overlap };
  }

  // Energy gate, only while audio is actually playing AND only when the meter is
  // genuinely reporting. If getUserMedia was denied, is still resolving, or the
  // analyser never started, micLevel sits at 0 forever — and an unguarded
  // comparison would then classify EVERY interruption as bleed and make barge-in
  // impossible. Interrupting must always win when we cannot measure the room:
  // wrongly stopping Atlas is recoverable, refusing to listen is not.
  if (speaking && meterLive && micLevel < bargeInFloor(echoFloor)) {
    return { echo: true, reason: 'below-echo-floor', overlap };
  }

  // Loud and unlike anything Atlas is saying: a genuine interruption.
  return { echo: false, reason: 'barge-in', overlap };
}

export default { tokens, echoOverlap, bargeInFloor, classifyResult };
