// CinemaAI — Atlas Voice Identity
// The sonic identity of the operating system. Atlas is calm, intelligent,
// precise, authoritative, and slightly synthetic — an AI directing an
// organization, never a cheerful assistant reading text aloud.
//
// This module is the single source of truth for HOW Atlas sounds:
//   • ATLAS_PROFILE  — synthesis tuning (rate / pitch / cadence)
//   • rankVoice()    — pick the most calm-synthetic system voice available
//   • acknowledge()  — terse, immediate command acknowledgements
//   • pace()         — short-sentence clause splitting with natural pauses
//   • resonance()    — a subtle digital earcon fired the instant Atlas engages
//
// Nothing here reads text semantics — it shapes delivery only.

// ---- Tuning profile ------------------------------------------------------
// Lower rate + slightly lowered pitch reads as composed and authoritative.
// Not so low it sounds sedated; not so bright it sounds like a helpdesk bot.
export const ATLAS_PROFILE = {
  rate: 1.06,       // slightly faster than natural conversation — crisp, no lag
  pitch: 0.8,       // medium-deep, grounded resonance; a touch synthetic
  volume: 1,
  clausePauseMs: 110,      // tight but natural pause between clauses — no dead air
  sentencePauseMs: 190,    // brief settle at full stops, never a long pause
  ackPitchLift: 0.03,      // acknowledgements sit marginally brighter — never cheerful
};

// ---- Voice ranking -------------------------------------------------------
// Prefer premium / neural voices that read calm and synthetic. Reject novelty,
// whispery, or overtly cheerful voices. Score, don't first-match.
// Deepest, most premium MALE voices first — this is a deliberate JARVIS-adjacent choice,
// never the generic/default assistant voice. Ordered by typical depth + synthesis quality.
const PREFERRED = [
  /Daniel/i, /Google UK English Male/i, /Microsoft (David|Guy|Ryan|Andrew|Brian|Eric|Christopher)/i,
  /Arthur/i, /Oliver/i, /Fred/i, /Rishi/i, /Nathan/i, /Aaron/i, /Tom/i, /Reed/i, /Jamie/i, /Alex/i,
];
const FEMALE_HINTS = /(Samantha|Serena|Aria|Ava|Emma|Karen|Victoria|Susan|Zira|Fiona|Kate|Moira|Tessa|Veena|Zoe|female|woman|girl)/i;
const REJECT = /(novelty|whisper|bad news|bubbles|jester|cellos|zarvox|trinoids|bells|superstar|wobble|deranged|hysterical|albert|organ|boing)/i;

// Selects the deepest, highest-quality male voice available. Rejects novelty voices and
// deprioritizes female voices entirely rather than defaulting to whichever loads first.
export function rankVoice(voices, langPref = 'en-US') {
  if (!voices || !voices.length) return null;
  const lang = (langPref || 'en-US').toLowerCase();
  const scored = voices.map((v) => {
    let s = 0;
    const name = v.name || '';
    if (REJECT.test(name)) s -= 100;
    if (FEMALE_HINTS.test(name)) s -= 80;               // never fall back to a female/default voice
    for (let i = 0; i < PREFERRED.length; i++) if (PREFERRED[i].test(name)) { s += 60 - i * 3; break; }
    if (/male/i.test(name)) s += 12;
    if (/neural|natural|premium|enhanced/i.test(name)) s += 25;   // premium/studio-quality synthesis
    if (v.localService === false) s += 8;              // cloud voices tend to be higher quality
    const vl = (v.lang || '').toLowerCase();
    if (vl === lang) s += 20;
    else if (vl.slice(0, 2) === lang.slice(0, 2)) s += 8;
    return { v, s };
  });
  scored.sort((a, b) => b.s - a.s);
  // Graceful fallback: best-scored non-female voice, never the raw first/default voice.
  const best = scored.find(x => x.s > -50) || scored[0];
  return best.v || voices[0];
}

// ---- Acknowledgement lexicon --------------------------------------------
// Immediate, terse, high-density. Atlas confirms and acts — no filler, no
// "sure!", no "I'd be happy to". One or two beats, then execution.
const ACK_RULES = [
  { test: /^\s*atlas[.!?]?\s*$/i,                       say: "I'm here." },
  { test: /\b(stop|halt|pause|cancel|abort)\b/i,        say: 'Stopping.' },
  { test: /\b(continue|resume|proceed|go on|keep going)\b/i, say: 'Continuing execution.' },
  { test: /\bshow\s+(.+)/i,                             say: (m) => `${cap(clean(m[1]))} is now in focus.` },
  { test: /\bfocus\s+(?:on\s+)?(.+)/i,                  say: (m) => `${cap(clean(m[1]))} is now in focus.` },
  { test: /\b(build|create|launch|start|assemble|plan|design|produce)\b/i, say: 'Mission received. Assembling the organization.' },
  { test: /\b(who|status|where|report|update)\b/i,      say: 'Reading the organization.' },
  { test: /\b(thank(s| you))\b/i,                       say: 'Acknowledged.' },
];
function clean(s) { return String(s).replace(/[.?!,\s]+$/, '').trim(); }
function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

/**
 * Return a terse immediate acknowledgement for a command utterance, or null if
 * the utterance is a full task that should flow to the normal reasoning path.
 * @param {string} utterance
 * @returns {string|null}
 */
export function acknowledge(utterance) {
  if (!utterance) return null;
  const u = utterance.trim();
  // Broad keyword rules (show/build/status/etc.) are meant for short, command-only
  // utterances — gate them by word count so longer questions/tasks that merely contain one
  // of those words flow to the full reasoning path instead of a canned one-liner.
  const wordCount = u.split(/\s+/).filter(Boolean).length;
  const SHORT_COMMAND_ONLY = new Set([3, 4, 5, 6]); // indices of the broad keyword rules below
  for (let i = 0; i < ACK_RULES.length; i++) {
    const r = ACK_RULES[i];
    if (SHORT_COMMAND_ONLY.has(i) && wordCount > 6) continue;
    const m = u.match(r.test);
    if (m) return typeof r.say === 'function' ? r.say(m) : r.say;
  }
  return null;
}

// ---- Cadence -------------------------------------------------------------
// Split into short clauses so synthesis breathes naturally. Returns clauses
// with a trailing pause weight so the speak loop can time the gaps.
export function pace(text) {
  const out = [];
  let acc = '';
  for (const ch of String(text)) {
    acc += ch;
    if (/[.!?;:,—]/.test(ch)) {
      const isSentence = /[.!?]/.test(ch);
      out.push({ text: acc.trim(), pauseMs: isSentence ? ATLAS_PROFILE.sentencePauseMs : ATLAS_PROFILE.clausePauseMs });
      acc = '';
    }
  }
  if (acc.trim()) out.push({ text: acc.trim(), pauseMs: ATLAS_PROFILE.clausePauseMs });
  return out;
}

// ---- Sonic signature -----------------------------------------------------
// A brief, low-level digital resonance the instant Atlas engages — the OS
// "waking" to answer. Two detuned sine partials + a short filtered swell.
// Subliminal, not a chime. Returns quickly; safe to call before every reply.
export function resonance(ctx, { gain = 0.05, when = 0 } = {}) {
  if (!ctx) return;
  const t = ctx.currentTime + when;
  const master = ctx.createGain();
  master.gain.setValueAtTime(0.0001, t);
  master.gain.exponentialRampToValueAtTime(gain, t + 0.03);
  master.gain.exponentialRampToValueAtTime(0.0001, t + 0.42);
  const lp = ctx.createBiquadFilter();
  lp.type = 'lowpass';
  lp.frequency.setValueAtTime(1400, t);
  lp.frequency.exponentialRampToValueAtTime(520, t + 0.4);
  master.connect(lp).connect(ctx.destination);
  [196, 294].forEach((f, i) => {                 // G3 + D4 — a calm, resolved interval
    const o = ctx.createOscillator();
    o.type = 'sine';
    o.frequency.setValueAtTime(f * (i ? 1.003 : 1), t);   // slight detune → digital shimmer
    const g = ctx.createGain();
    g.gain.value = i ? 0.6 : 1;
    o.connect(g).connect(master);
    o.start(t); o.stop(t + 0.45);
  });
}

export default { ATLAS_PROFILE, rankVoice, acknowledge, pace, resonance };
