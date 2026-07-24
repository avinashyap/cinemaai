// CinemaAI — Browser Speech Provider
// The default SpeechProvider. Implements Atlas's voice using the browser's native
// SpeechSynthesis API — same behavior as the original inline implementation in
// AtlasOS.jsx, moved here unchanged so it can be swapped for a cloud provider
// (ElevenLabs, OpenAI, Azure, Google) later without touching AtlasOS.
import { SpeechProvider } from '../interfaces/SpeechProvider.js';
import { rankVoice, pace } from '../AtlasVoice.js';

export class BrowserSpeechProvider extends SpeechProvider {
  static id = 'browser';

  constructor() {
    super();
    this._atlasVoice = null;
    this._voicesBound = false;
    this._gen = 0; // bumped on cancel() to invalidate any in-flight utterance callbacks/timers
  }

  async ready() {
    if (!window.speechSynthesis) return null;
    if (this._atlasVoice) return this._atlasVoice;
    return new Promise((resolve) => {
      const load = () => {
        const voices = window.speechSynthesis.getVoices();
        if (voices && voices.length && !this._atlasVoice) this._atlasVoice = this._pickVoice(voices);
      };
      load();
      if (!this._atlasVoice && !this._voicesBound && 'onvoiceschanged' in window.speechSynthesis) {
        this._onVoices = () => { load(); if (this._atlasVoice) resolve(this._atlasVoice); };
        window.speechSynthesis.addEventListener('voiceschanged', this._onVoices);
        this._voicesBound = true;
      }
      resolve(this._atlasVoice || null);
    });
  }

  // Persist the selected voice across refreshes/sessions so Atlas always sounds the same;
  // never falls back to a raw first/default voice (see rankVoice's female/novelty rejection).
  _pickVoice(voices) {
    const env = (typeof import.meta !== 'undefined' && import.meta.env) || {};
    const lang = env.VITE_ATLAS_VOICE_LANG || 'en-US';
    let stored = null;
    // key bumped to v2 so a previously-cached male voice pick from before the
    // female-voice-default change doesn't silently override the new ranking
    try { stored = localStorage.getItem('atlas_voice_name_v2'); } catch (_) {}
    if (stored) { const m = voices.find((v) => v.name === stored); if (m) return m; }
    const picked = rankVoice(voices, lang);
    try { if (picked) localStorage.setItem('atlas_voice_name_v2', picked.name); } catch (_) {}
    return picked;
  }

  dispose() {
    if (this._onVoices && window.speechSynthesis) window.speechSynthesis.removeEventListener('voiceschanged', this._onVoices);
    this._onVoices = null; this._voicesBound = false;
  }

  // ---- One-shot speak ----
  speak(text, style, handlers = {}) {
    const { onCaption, onDone } = handlers;
    if (!window.speechSynthesis) { if (onDone) setTimeout(onDone, 2600); return; }
    window.speechSynthesis.cancel();
    const gen = ++this._gen;
    const synth = window.speechSynthesis;
    if (!this._atlasVoice) this.ready();
    const pick = this._atlasVoice || null;
    const clauses = pace(text);
    let shown = '';
    let idx = 0;
    const speakNext = () => {
      if (gen !== this._gen) return;
      if (idx >= clauses.length) { onDone && onDone(); return; }
      const { text: clause, pauseMs } = clauses[idx++];
      const u = new SpeechSynthesisUtterance(clause);
      if (pick) u.voice = pick;
      u.rate = style.rate; u.pitch = style.pitch; u.volume = style.volume != null ? style.volume : 1;
      u.onboundary = (ev) => {
        if (gen !== this._gen) return;
        if (ev.name === 'word' || ev.charIndex != null) onCaption && onCaption((shown + clause.slice(0, ev.charIndex)).trim());
      };
      u.onend = () => {
        if (gen !== this._gen) return;
        shown += clause + ' ';
        onCaption && onCaption(shown.trim());
        setTimeout(speakNext, pauseMs);
      };
      synth.speak(u);
    };
    speakNext();
  }

  // ---- Streaming speak: sentences arrive over time, spoken back-to-back ----
  streamBegin(style, handlers = {}, turn) {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    this._gen++;
    this._streamHandlers = handlers;
    this._streamStyle = style || { rate: 1.06, pitch: 0.8 };
    this._streamTurn = turn;
    this._streamGen = this._gen;
    this._streamQueue = [];
    this._streamRunning = false;
    this._streamEnded = false;
    this._streamDone = false;
    this._playbackMarked = false;
    this._streamShown = '';
  }

  pushSentence(sentence) {
    if (!sentence || this._streamGen == null) return;
    for (const c of pace(sentence)) this._streamQueue.push(c);   // clause-paced for natural cadence
    this._runQueue();
  }

  _runQueue() { if (!this._streamRunning) { this._streamRunning = true; this._step(); } }

  _step() {
    const gen = this._streamGen;
    const synth = window.speechSynthesis;
    if (gen !== this._gen || !synth) { this._streamRunning = false; if (!synth) this._finish(gen); return; }
    if (!this._streamQueue.length) { this._streamRunning = false; if (this._streamEnded) this._finish(gen); return; }
    const style = this._streamStyle;
    const { onCaption } = this._streamHandlers;
    const { text: clause, pauseMs } = this._streamQueue.shift();
    const u = new SpeechSynthesisUtterance(clause);
    if (this._atlasVoice) u.voice = this._atlasVoice;
    u.rate = style.rate; u.pitch = style.pitch; u.volume = style.volume != null ? style.volume : 1;
    if (!this._playbackMarked) {
      this._playbackMarked = true;
      u.onstart = () => { this._streamHandlers.onFirstAudio && this._streamHandlers.onFirstAudio(); };
    }
    u.onboundary = (ev) => {
      if (gen !== this._gen) return;
      if (ev.name === 'word' || ev.charIndex != null) onCaption && onCaption((this._streamShown + clause.slice(0, ev.charIndex)).trim());
    };
    u.onend = () => {
      if (gen !== this._gen) return;
      this._streamShown += clause + ' ';
      onCaption && onCaption(this._streamShown.trim());
      setTimeout(() => this._step(), pauseMs);
    };
    synth.speak(u);
  }

  streamEnd(turn) {
    if (turn !== this._streamTurn) return;
    this._streamEnded = true;
    if (!this._streamRunning) this._finish(this._streamGen);
  }

  _finish(gen) {
    if (this._streamDone || gen !== this._streamGen) return;
    this._streamDone = true;
    const cb = this._streamHandlers && this._streamHandlers.onDone;
    if (cb) cb();
  }

  cancel() {
    this._gen++;
    if (window.speechSynthesis) window.speechSynthesis.cancel();
  }
}

export default BrowserSpeechProvider;
