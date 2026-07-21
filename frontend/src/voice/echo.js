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
// THE KEY INSIGHT, learned the hard way: when the user talks over Atlas, the
// microphone captures BOTH — the user's voice and Atlas's TTS bleeding back in.
// The transcript is a mix, and Atlas's longer sentence usually dominates it. An
// earlier version rejected any result that mostly overlapped Atlas's words, which
// meant a genuine interruption ("no, stop, do the other thing" heard as
// "no stop do the other thing positioning angle channel plan") looked like echo
// and Atlas never stopped.
//
// So the question is NOT "how much of this is Atlas's words" — during a real
// barge-in, a lot of it is. The question is "did the user contribute words Atlas
// is NOT saying?" Any novel content means a person is in the room, however much
// echo is mixed in. Pure echo — Atlas alone, nothing new — is the only thing
// rejected.
//
// Priority (the product rule): barge-in must win. Stopping Atlas occasionally
// when he didn't need to is recoverable in a breath; failing to stop when the
// user speaks is not. So this biases hard toward letting speech through, and the
// ONLY rejection is a transcript that is essentially Atlas's own words with no
// novel content of the user's own.
//
// Pure and dependency-free so it can be unit tested directly; AtlasOS supplies
// the state and owns none of this logic.

/** Words too common to count as the user "contributing content" of their own. */
const STOPWORDS = new Set(
  ('a an and are as at be been but by can could did do does for from had has ' +
   'have he her him his i if in into is it its me my of on or our so than that ' +
   'the their them then there these they this to us was we were what when where ' +
   'which who will with would you your').split(' '));

export function tokens(text) {
  return String(text || '').toLowerCase().match(/[a-z0-9']+/g) || [];
}

/**
 * The user's OWN words: heard tokens that do not appear in what Atlas is saying.
 * This is the barge-in signal — a person introducing content Atlas isn't voicing.
 * @returns {{novel: string[], novelContent: string[], novelRatio: number}}
 */
export function novelty(heard, pendingSpeech) {
  const heardTokens = tokens(heard);
  if (!heardTokens.length) return { novel: [], novelContent: [], novelRatio: 0 };
  const pending = new Set(tokens(pendingSpeech));
  const novel = heardTokens.filter((t) => !pending.has(t));
  const novelContent = novel.filter((t) => t.length > 1 && !STOPWORDS.has(t));
  return { novel, novelContent, novelRatio: novel.length / heardTokens.length };
}

/**
 * Fraction of heard tokens that came from Atlas's own sentence. Retained for
 * diagnostics/telemetry; the decision below turns on novelty, not this.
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
 * @param {object} s
 * @param {string} s.heard          transcript from the recognizer
 * @param {string} s.pendingSpeech  everything Atlas is saying this turn
 * @param {boolean} s.speaking      is TTS currently producing audio
 * @param {number} s.guardUntil     timestamp until which trailing reverb is watched
 * @param {number} s.now            performance.now()
 * @returns {{echo: boolean, reason: string, overlap: number, novelContent: number}}
 */
export function classifyResult({ heard, pendingSpeech, speaking, guardUntil, now }) {
  const overlap = echoOverlap(heard, pendingSpeech);
  const { novelContent } = novelty(heard, pendingSpeech);
  const inGuardWindow = guardUntil != null && now < guardUntil;
  const detail = { overlap, novelContent: novelContent.length };

  // Nothing is playing and nothing just finished — it can only be the user.
  if (!speaking && !inGuardWindow) {
    return { echo: false, reason: 'atlas-silent', ...detail };
  }

  // The user said words of their own that Atlas is not voicing → a real person
  // is interrupting, even if the transcript also contains echoed words. Barge-in
  // wins. One clear novel content word is enough; ambient noise rarely
  // transcribes to a clean content word, and stopping too eagerly is the safe
  // failure.
  if (novelContent.length >= 1) {
    return { echo: false, reason: 'barge-in', ...detail };
  }

  // No novel content — the transcript is (essentially) Atlas's own words coming
  // back through the mic, or trailing reverb just after he stopped. Reject it,
  // so Atlas does not interrupt himself.
  return { echo: true, reason: 'self-echo', ...detail };
}

export default { tokens, novelty, echoOverlap, classifyResult };
