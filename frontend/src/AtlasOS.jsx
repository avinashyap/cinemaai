import React from 'react';
import { DCLogic } from './dc-logic.js';
import { AtlasLLM } from './llm/AtlasLLM.js';
import { AtlasSpeech } from './voice/AtlasSpeech.js';
import { resonance, acknowledge } from './voice/AtlasVoice.js';
import { classifyResult } from './voice/echo.js';
import { SPECIALISTS } from './specialists.js';
import { createExecutive } from './executive.js';
import { createAtlasEngine, EVENT_TYPES } from './engine.js';
import { preloadSkills } from './skills/index.js';
import { MemoryClient } from './memory/MemoryClient.js';
import { emitOrchestrationEvent, subscribeOrchestrationEvents, getConnectionState, dispatchLocalOrchestrationEvent } from './orchestration/bridge.js';
import { createSessionRecorder } from './orchestration/recorder.js';
import { getSessionId } from './session.js';
import MissionBriefModal from './MissionBriefModal.jsx';
import { TextInputProvider } from './input/TextInputProvider.js';
import { log } from './log.js';

// Input method feature flag. The default experience is text-first (the Mission
// Brief modal): live microphone listening, VAD, speech recognition,
// transcription, end-of-turn detection and the permission prompt are all OFF
// unless VITE_VOICE_INPUT=on. The voice pipeline below is not deleted — it is
// gated at ensureVoice() and at mount, ready to be restored by flipping this
// flag. Everything AFTER a request enters endOfTurn() is identical either way.
const VOICE_INPUT_ENABLED = (() => {
  const env = (typeof import.meta !== 'undefined' && import.meta.env) || {};
  return (env.VITE_VOICE_INPUT || 'off').trim().toLowerCase() === 'on';
})();

// Memoized per-executive label: static identity (name/role) only ever needs to paint
// once — all dynamic state (act/state/workload) is written directly to these nodes via
// refs in syncOverlay(), never through React re-render, so this component intentionally
// never re-renders after mount (comparison is on the stable idx alone).
const ExecutiveLabel = React.memo(function ExecutiveLabel({ agent, setRef }) {
  return (
    <div data-idx={agent.idx} onClick={agent.onSelect} onMouseEnter={agent.onHover} onMouseLeave={agent.onLeave} style={{position:"absolute",left:"0",top:"0",width:"150px",marginLeft:"-75px",marginTop:"-12px",textAlign:"center",cursor:"pointer",pointerEvents:"auto",willChange:"transform, opacity"}}>
      <div style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"9px",letterSpacing:"3px",color:"#7a746b",textTransform:"uppercase",marginBottom:"3px"}}>{agent.role}</div>
      <div style={{fontSize:"14px",fontWeight:"500",letterSpacing:".4px",color:"#e6e1d8"}}>{agent.name}</div>
      <div ref={el=>setRef('wState'+agent.idx, el)} style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"8px",letterSpacing:"2px",color:"#c98a4b",textTransform:"uppercase",marginTop:"4px",height:"9px",opacity:"0",transition:"opacity .4s ease"}}></div>
      <div style={{width:"64px",height:"2px",margin:"4px auto 0",borderRadius:"2px",background:"rgba(255,255,255,.08)",overflow:"hidden"}}>
        <div ref={el=>setRef('wBar'+agent.idx, el)} style={{height:"100%",width:"0%",background:"linear-gradient(90deg, #7a4a28, #c98a4b)",borderRadius:"2px",transition:"width .5s cubic-bezier(.2,.7,.2,1)"}}></div>
      </div>
    </div>
  );
}, (prev, next) => prev.agent.idx === next.agent.idx);

/* =========================================================================
 * Atlas Operating System — ported from the original Design Component.
 * The engine (src/engine.js) is imported dynamically inside componentDidMount,
 * exactly as in the source, so the orchestration layer stays modular.
 * ========================================================================= */
class AtlasLogic extends DCLogic {
  state = {};

  // Ring roster: a per-instance Executive (see executive.js) built from the static
  // config in specialists.js. Count is whatever SPECIALISTS holds — nothing below
  // assumes 6, 7, or any fixed number.
  agents = SPECIALISTS.map((s, i) => createExecutive(s, i, SPECIALISTS.length));

  componentDidMount() {
    if (this._mounted) return;            // StrictMode-safe: never double-init listeners/RAF
    this._mounted = true;
    // Dev-only handle for debugging and automated verification (the voice/barge-in
    // path can only be exercised on a live instance). Never present in a build.
    try { if (import.meta.env && import.meta.env.DEV) window.__atlas = this; } catch (_) {}
    // Respect reduced-motion: the particle field is brand identity and stays, but the panel
    // slide-in and the disagreement jitter soften for users who ask for less motion.
    try { this._reducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (_) { this._reducedMotion = false; }
    const cv = this.refs.canvasRef;
    if (!cv) { this._mounted = false; return; }
    this.cv = cv; this.ctx = cv.getContext('2d');
    this.t = 0;
    this.energyAlpha = 1;
    this.transfers = [];
    this.lastTransfer = 0;
    // ---- Organization Runtime: the pipeline every mission travels through ----
    //   Sleep → [User Speaks] → Listening → Understanding (knowledge retrieved · agents wake)
    //   → Collaborating → Validation → Response → Settling → Sleep
    this.PHASES = [
      { name: 'Sleep',         dur: 999, speed: 0.10, alpha: 0.42, coreScale: 0.74, ringVis: 0.24, energy: 0.50 },
      { name: 'Listening',     dur: 4.4, speed: 0.30, alpha: 0.90, coreScale: 0.90, ringVis: 0.50, energy: 0.92 },
      { name: 'Understanding', dur: 2.6, speed: 0.55, alpha: 0.96, coreScale: 0.96, ringVis: 0.72, energy: 0.96 },
      { name: 'Collaborating', dur: 6.0, speed: 1.00, alpha: 1.00, coreScale: 1.00, ringVis: 1.00, energy: 1.00 },
      { name: 'Validation',    dur: 2.4, speed: 0.48, alpha: 0.98, coreScale: 0.98, ringVis: 0.80, energy: 0.97 },
      { name: 'Response',      dur: 6.8, speed: 0.60, alpha: 0.97, coreScale: 0.98, ringVis: 0.85, energy: 0.95 },
      { name: 'Settling',      dur: 3.6, speed: 0.32, alpha: 0.70, coreScale: 0.82, ringVis: 0.42, energy: 0.72 },
    ];
    // ---- Atlas orchestration engine (modular intelligence behind the interface) ----
    // Eager, synchronous import: engine.js is a small (~15KB), always-needed module with
    // no heavy dependencies — a dynamic import here only delayed the first orchestration
    // (engine undefined until the microtask resolved) for zero bundle-size benefit, since
    // every session loads it within the first few seconds anyway. Measured: removes a
    // ~1 extra network/module-eval round trip from cold start with no lazy-load upside.
    this.plan = null;
    this.engine = createAtlasEngine();
    this.conv = { speed: 0.13, alpha: 0.55, coreScale: 0.82, ringVis: 0.34 };
    this.engagedT = []; this.primaryT = null;
    this.panelVis = 0; this.reasonI = 0; this.reasonAccum = 0; this._panelWanted = false;
    this._engagedAny = false;
    this.agents.forEach((a, i) => { a.act = 0; a.actVel = 0; a.jitter = 0; a.ack = 0; a.confNow = null; a.seed = i * 1.7; a._reached = true; a.selReadyAt = 0; a.confStartAt = 0; a.hoverAmt = 0; a._helpUntil = 0; a.state = 'idle'; });
    this.reaches = []; this.calmPulses = []; this.tension = null; this.nextTension = 0; this.bloom = null; this.bloomK = null;
    this.mode = 'org'; this.specialist = null; this.hovered = null; this.nextInternal = 0;
    this.debugOpen = false;
    this.debugLog = [];   // bounded mirror of engine.getHistory(), for the dev overlay only
    // Single subscription to the engine — the ONE authoritative source of orchestration
    // state. AtlasOS never derives executive/timeline state itself; it only forwards
    // engine events to the server bridge and to the DOM (rendering-only interpolation).
    this._unsubEngine = this.engine.on((evt) => this.handleEngineEvent(evt));
    this.recorder = createSessionRecorder(this.engine);   // records everything; no playback UI yet
    // Real backend orchestration events feed the contextual panel's reasoning
    // stream. Conversation and Knowledge modes publish nothing, so the panel
    // never opens for them — the Mission Control rule enforces itself at the
    // source rather than through a visibility flag here.
    this._unsubOrch = subscribeOrchestrationEvents((evt) => {
      log.info('orch.received', evt);
      if (!evt || !evt.type || !String(evt.type).startsWith('atlas_')) return;
      // Handoff choreography — the galaxy telling the story. These events carry
      // no `line` (they are not log text), so they are handled before the panel
      // filter below and never reach the reasoning stream.
      if (evt.type === 'atlas_specialist_active') { this.onSpecialistActive(evt.payload || {}); return; }
      if (evt.type === 'atlas_returning') { this.onAtlasReturning(evt.payload || {}); return; }
      const line = evt.payload && evt.payload.line;
      if (!line) return;
      if (evt.type === 'atlas_received') {
        if (this.refs.pStream) this.refs.pStream.innerHTML = '';
        if (this.refs.pLead) this.refs.pLead.textContent = '';
      }
      // The lead line comes from the backend's ACTUAL selection rather than the
      // local phase machine, so it cannot disagree with the specialists that
      // really ran. Phrased with Atlas as the subject: the user is always
      // collaborating with Atlas, never switching to another AI.
      if (evt.type === 'atlas_specialists_selected' && this.refs.pLead) {
        const p = evt.payload || {};
        const others = (p.specialists || []).filter((n) => n !== p.lead);
        // "A and B and C" reads like a machine listing array elements. Spoken
        // English puts commas between all but the last pair.
        const list = others.length > 1
          ? `${others.slice(0, -1).join(', ')} and ${others[others.length - 1]}`
          : others[0];
        this.refs.pLead.textContent = p.lead
          ? (others.length ? `I've asked ${p.lead} to lead, with ${list}.`
                           : `I've asked ${p.lead} to take this.`)
          : 'Handling this myself.';
      }
      this.pushReasoning(line);
      // Work is finished: the panel retires and the interface returns to
      // conversation with Atlas.
      if (evt.type === 'atlas_complete') this.hideContextPanel();
    });
    this.voiceActive = false; this.liveTranscript = ''; this.micLevel = 0; this.sleepT = 0; this.ember = 0; this._speaking = false;
    // Self-echo rejection state (see _isSelfEcho). _pendingSpeech is everything Atlas is
    // currently saying this turn — the comparison target for echo detection. _echoFloor is
    // the observed mic energy while Atlas speaks, i.e. the loudspeaker bleed level.
    this._pendingSpeech = ''; this._echoFloor = 0; this._speechGuardUntil = 0;
    this._onKey = (e) => {
      if (e.key === 'Escape') this.exitSpecialist();
      if (e.key.toLowerCase() === 'd' && e.ctrlKey && e.shiftKey) { this.debugOpen = !this.debugOpen; this.forceUpdate(); }
    };
    window.addEventListener('keydown', this._onKey);
    this.preloadVoices();               // warm up AtlasSpeech's voice selection at startup
    preloadSkills();                    // warm the specialist-skill cache (fire-and-forget)
    this.setupLiveRegion();             // ARIA live region mirroring Atlas's speech
    this.clock = 0; this.lastNow = performance.now();
    // Atlas starts awake and listening rather than sleeping until clicked. The
    // first visit to an origin still needs a gesture for microphone permission —
    // that is a browser rule we cannot opt out of — but once granted, every
    // later load comes up live. ensureVoice() is safe to call twice, and any
    // failure leaves the click path exactly as it was.
    this.setPhase(1);   // Listening, not Sleep
    // Voice input is opt-in (VITE_VOICE_INPUT=on). With it OFF — the default,
    // text-first experience — the microphone auto-wake and the gesture-driven
    // permission grant never run, so no getUserMedia call and no permission
    // prompt is ever issued. Atlas's spoken OUTPUT is unaffected.
    if (VOICE_INPUT_ENABLED) {
      this._autoWakeT = setTimeout(() => { try { this.ensureVoice(); } catch (_) {} }, 0);
      // Safety net for the microphone gesture requirement: the auto-wake above is
      // best-effort (browsers block getUserMedia without a user gesture on a fresh
      // origin), so the FIRST interaction anywhere — click or key — grants the mic.
      // ensureVoice is idempotent and retryable, so this simply guarantees a
      // gesture reaches it even if the user never clicks the stage itself.
      this._gestureWake = () => { try { this.ensureVoice(); } catch (_) {} };
      window.addEventListener('pointerdown', this._gestureWake);
      window.addEventListener('keydown', this._gestureWake);
    }

    // Text-first input. The provider owns the Mission Brief modal's open state
    // and hands the submitted brief to the UNCHANGED Atlas runtime via
    // endOfTurn() — the exact entry that speech transcription used to feed.
    this.missionModalOpen = false;
    this._input = new TextInputProvider({
      onSubmit: (text) => this._runMission(text),
      onOpenChange: (open) => { this.missionModalOpen = open; this.forceUpdate(); },
    });
    this._resize = () => this.resize();
    window.addEventListener('resize', this._resize);
    this.resize();
    this.initField();
    // A throw inside draw() used to kill the render loop permanently: the
    // exception escaped before requestAnimationFrame was queued again, so the
    // galaxy, the agent labels and the core all froze for the rest of the
    // session with no visible cause. One bad frame must degrade to a dropped
    // frame, never to a dead interface — the loop always reschedules itself,
    // and the first failure is reported once rather than every 16ms.
    const loop = () => {
      try {
        this.draw();
      } catch (err) {
        if (!this._drawFailed) {
          this._drawFailed = true;
          log.error('render.draw_failed', { message: err && err.message, stack: err && err.stack });
        }
      }
      this.raf = requestAnimationFrame(loop);
    };
    this.raf = requestAnimationFrame(loop);
  }
  componentWillUnmount() {
    cancelAnimationFrame(this.raf);
    window.removeEventListener('resize', this._resize);
    window.removeEventListener('keydown', this._onKey);
    this._voiceWanted = false; this._recRunning = false;
    if (this._autoWakeT) clearTimeout(this._autoWakeT);
    if (this._eotDebounce) clearTimeout(this._eotDebounce);
    if (this._gestureWake) {
      window.removeEventListener('pointerdown', this._gestureWake);
      window.removeEventListener('keydown', this._gestureWake);
    }
    if (this._recRestartT) clearTimeout(this._recRestartT);
    try { if (this.rec) { this.rec.onend = null; this.rec.abort ? this.rec.abort() : this.rec.stop(); } } catch (_) {}
    if (this._micRaf) cancelAnimationFrame(this._micRaf);
    try { if (this._micSrc) this._micSrc.disconnect(); } catch (_) {}
    try { if (this._micAnalyser) this._micAnalyser.disconnect(); } catch (_) {}
    try { if (this._micStream) this._micStream.getTracks().forEach(t => t.stop()); } catch (_) {}
    if (this._eotT) clearTimeout(this._eotT);
    try { AtlasLLM.cancel(); } catch (_) {}   // abort any in-flight LLM stream
    try { AtlasSpeech.cancel(); } catch (_) {}
    try { if (this._micAC && this._micAC.state !== 'closed') this._micAC.close(); } catch (_) {}
    try { if (this._sigCtx && this._sigCtx.state !== 'closed') this._sigCtx.close(); } catch (_) {}
    this._micSrc = null; this._micAnalyser = null;
    if (this._liveRegion && this._liveRegion.parentNode) this._liveRegion.parentNode.removeChild(this._liveRegion);
    this._liveRegion = null; this._mounted = false;
    if (this._unsubOrch) { this._unsubOrch(); this._unsubOrch = null; }
    if (this._unsubEngine) { this._unsubEngine(); this._unsubEngine = null; }
    if (this.recorder) { this.recorder.stop(); this.recorder = null; }
  }

  // Physics-only: how strongly the ring animates a given executive. Business state
  // (idle/thinking/researching/...) is authoritative in the engine (see engine.js
  // stateForExec) — this is purely the interpolation target for the canvas, not a
  // second source of truth.

  stateFactors() {
    const e = this.ember || 0;
    return {
      speed: this.conv.speed * (1 - 0.6 * e),
      alpha: this.conv.alpha * (1 - 0.55 * e),
      coreScale: this.conv.coreScale * (1 - 0.4 * e),
      ringVis: this.conv.ringVis * (1 - 0.85 * e),
      ember: e,
    };
  }

  // Every orchestration event flows through here exactly once: forward to the backend
  // bridge (server fan-out over SSE), mirror into the bounded debug log, and — for
  // agent_state_changed — sync the engine's canonical record onto the matching local
  // executive so the render layer (labels, workload bar) reflects it. This is the ONLY
  // place a.state/a.currentTask/a.workload are ever written from orchestration data.
  handleEngineEvent(evt) {
    emitOrchestrationEvent(evt.type, evt.payload);
    this.debugLog.push(evt);
    if (this.debugLog.length > 200) this.debugLog.shift();
    if (evt.type === EVENT_TYPES.AGENT_STATE_CHANGED) {
      const a = this.agents.find(x => x.name === evt.payload.name);
      if (a) {
        a.state = evt.payload.state; a.currentTask = evt.payload.currentTask;
        a.active = evt.payload.active; a.workload = evt.payload.progress || 0;
      }
    }
    if (evt.type === EVENT_TYPES.TASK_PROGRESS) {
      const a = this.agents.find(x => x.name === evt.payload.name);
      if (a) a.workload = evt.payload.progress;
    }
    // The Mission Timeline panel is gone (replaced by ProjectWorkspace, which
    // subscribes to the orchestration bus independently). AtlasOS no longer
    // needs to re-render on TIMELINE_UPDATED itself — only the dev overlay
    // (Ctrl+Shift+D) still reads timeline data, straight from the engine.
    if (this.debugOpen) this.forceUpdate();
  }

  setPhase(idx) {
    this.phaseIdx = idx;
    this.phaseT0 = this.clock;
    const name = this.PHASES[idx].name;
    if (name !== 'Listening') this.liveTranscript = '';
    if (name === 'Listening') {
      // Idle "demo mission" utterances (nextMission) used to stream into the
      // caption to hint what you could say by voice. In the text-first
      // experience the Mission Brief modal's placeholder does that, so an idle
      // demo just looks like phantom input popping up ("Should we take this
      // $30k project…"). Skip it unless voice input is enabled; a real turn
      // still sets this.plan from the actual utterance in endOfTurn().
      if (this.engine && VOICE_INPUT_ENABLED) {
        this.plan = this.engine.orchestrate(this.engine.nextMission(), { remember: false });
      } else {
        this.plan = null;
      }
      this.engagedT = []; this.primaryT = null;
    } else if (name === 'Understanding') {   // Atlas chooses specialists, one by one
      const plan = this.plan || { engaged: [0, 5], primary: 0 };
      this.engagedT = plan.engaged.slice(); this.primaryT = null;
      const order = plan.engaged.slice().sort((a, b) => (a === plan.primary ? -1 : b === plan.primary ? 1 : 0));
      this.agents.forEach((a, i) => { a._reached = true; a.selReadyAt = Infinity; });
      order.forEach((idx, o) => { const a = this.agents[idx]; a.selReadyAt = this.clock + o * 0.4; a._reached = false; });
    } else if (name === 'Collaborating') {
      const plan = this.plan; if (!plan) { this.engagedT = []; this.primaryT = null; this.engine.transitionPhase(name, plan); return; }
      this.engagedT = plan.engaged.slice(); this.primaryT = plan.primary;
      // confidence starts uncertain and spreads outward from Atlas over time
      const order = plan.engaged.slice().sort((a, b) => (a === plan.primary ? -1 : b === plan.primary ? 1 : 0));
      order.forEach((idx, o) => { const a = this.agents[idx]; const b = plan.briefs[idx]; a.confTarget = b ? b.conf : 90; a.confNow = (b ? b.conf : 88) * 0.5; a.confStartAt = this.clock + o * 0.7; });
      this.nextTension = this.clock + 1.8; this.tension = null;
      this.fillPanel(plan.primary, plan.briefs[plan.primary]);
    } else if (name === 'Validation') {
      // the field calms as confidence finalizes, before Atlas speaks
      const plan = this.plan || { engaged: [], primary: null };
      this.engagedT = plan.engaged.slice(); this.primaryT = plan.primary;
      this.tension = null;
      this.calmPulses.push({ t0: this.t, dur: 1.8 });
      plan.engaged.forEach(idx => { const a = this.agents[idx]; if (a.confTarget != null) a.confNow = a.confTarget; });
    } else if (name === 'Response') {
      const plan = this.plan || { engaged: [], primary: null };
      this.engagedT = plan.engaged.slice(); this.primaryT = plan.primary;
      this.bloom = { t0: this.clock, dur: 2.4 };   // validation blooms through the field
      // TTS output never depends on mic-input readiness: speakAtlas() must always run,
      // or Atlas silently never speaks when voiceActive hasn't resolved yet (async
      // getUserMedia race against SpeechRecognition firing first).
      this.speakAtlas();
    } else {                                  // Sleep / Settling
      this.engagedT = []; this.primaryT = null;
      this.tension = null;
    }
    this.engine.transitionPhase(name, this.plan);
  }

  interrupt() {
    // The instant the user speaks, Atlas stops and drops into Listening.
    try { AtlasLLM.cancel(); } catch (_) {}   // in-flight provider request is aborted immediately
    this.energyAlpha = 0.42;
    this.paused = false;
    this.setPhase(1);
  }

  pinSpecialist(i) {
    // A deliberate click pins one specialist for a direct line (never hover).
    if (this.mode === 'specialist' && this.specialist === i) return;
    try { AtlasLLM.cancel(); } catch (_) {}   // switching targets cancels any reply still in flight
    this.mode = 'specialist';
    this.specialist = i;
    this.hovered = null;
    this.tension = null;
    this.reaches.push({ b: this.agents[i], t0: this.t, dur: 0.9 });  // specialist moves in toward Atlas
    const brief = this.engine ? this.engine.specialistDirect(i) : { role: this.agents[i].role, objective: '', reasoning: [''], output: '', conf: 88 };
    this.agents[i].confTarget = brief.conf;
    this.agents[i].confNow = brief.conf;
    this.nextInternal = this.clock + 4.5;
    this.fillPanel(i, brief);
  }

  exitSpecialist() {
    // Escape / Atlas / empty space returns calmly to Organization Mode.
    if (this.mode !== 'specialist') return;
    try { AtlasLLM.cancel(); } catch (_) {}   // leaving specialist mode cancels its in-flight reply
    this.mode = 'org';
    this.specialist = null;
    this.hovered = null;
    this.setPhase(0);
  }

  // ================= VOICE RUNTIME =================
  // Full-duplex conversational voice: live mic, streaming recognition, barge-in,
  // VAD, end-of-turn detection, streaming synthesis. Falls back to click-to-speak.
  // Preload + cache synthesis voices at startup; resolve Atlas's voice before first response.
  // Warm up AtlasSpeech's voice selection at startup so it's resolved before the first reply.
  preloadVoices() {
    AtlasSpeech.ready();
  }

  // Atlas's sonic signature — a brief digital resonance as the OS engages.
  atlasResonance() {
    try {
      if (!this._sigCtx) this._sigCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (this._sigCtx.state === 'suspended') this._sigCtx.resume();
      resonance(this._sigCtx, { gain: 0.045 });
    } catch (e) { /* audio optional — never block speech */ }
  }

  // Bring voice up. Safe to call repeatedly, and MUST be — the microphone's
  // getUserMedia needs a user gesture the first time in most browsers, so the
  // gesture-less auto-wake on load often can't grant it. The one-shot lock this
  // used to have meant that first silent failure permanently disabled voice: a
  // later click early-returned and the mic never started. Now every call retries
  // whatever isn't yet live, so the auto-wake is best-effort and the user's first
  // interaction reliably starts listening.
  ensureVoice() {
    // Master gate: with voice input disabled (the default), this is the single
    // point that keeps the entire mic/recognition/VAD pipeline dormant, even if
    // a stage or specialist click still calls through. No getUserMedia, no
    // permission prompt, no continuous listening.
    if (!VOICE_INPUT_ENABLED) return;
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { this.voiceActive = false; return; }
    this._voiceWanted = true;
    this._recBackoff = this._recBackoff || 400;
    if (!this._recRunning) this.startRecognition();
    if (!this.voiceActive && !this._micRequesting) this.startMicMeter();
    // A context created without an active gesture (the mount-time auto-wake)
    // starts suspended. Every later real gesture — which is exactly when this
    // is called from the window pointerdown/keydown listener — is a fresh
    // chance to resume it properly. Calling resume() on an already-running
    // context is a harmless no-op.
    if (this._micAC && this._micAC.state === 'suspended') {
      this._micAC.resume().catch(() => {});
    }
  }

  startRecognition() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR || !this._voiceWanted || this._recRunning) return;   // no duplicate instances
    try {
      const rec = new SR();
      rec.continuous = true; rec.interimResults = true; rec.lang = 'en-US';
      rec.onresult = (e) => { this._recBackoff = 400; this.onSpeech(e); };  // reset backoff on activity
      rec.onstart = () => { this._recRunning = true; log.info('perf.speech_recognition_start', {}); };
      rec.onend = () => {
        this._recRunning = false;
        if (!this._voiceWanted) return;
        // exponential backoff prevents a tight restart loop; recovers automatically
        if (this._recRestartT) clearTimeout(this._recRestartT);
        this._recRestartT = setTimeout(() => this.startRecognition(), this._recBackoff);
        this._recBackoff = Math.min(this._recBackoff * 2, 8000);
      };
      rec.onerror = (e) => {
        if (e.error === 'not-allowed' || e.error === 'service-not-allowed') { this.voiceActive = false; this._voiceWanted = false; }
      };
      this.rec = rec;
      rec.start();
    } catch (_) { this._recRunning = false; }
  }

  startMicMeter() {
    if (this.voiceActive || this._micRequesting) return;   // already live / in-flight
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { this.voiceActive = false; return; }
    const t0 = performance.now();
    this._micRequesting = true;
    navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }).then((stream) => {
      this._micRequesting = false;
      log.info('perf.mic_ready', { ms: Math.round(performance.now() - t0) });
      this.voiceActive = true;   // full-duplex voice is live
      this._micStream = stream;   // retained so tracks can be released on unmount
      const ac = new (window.AudioContext || window.webkitAudioContext)();
      // Chrome's autoplay policy suspends a newly-created AudioContext unless it
      // was constructed inside an active user gesture. getUserMedia() resolving
      // is asynchronous, so by the time this .then() runs the gesture that
      // triggered ensureVoice() has typically already expired — the context is
      // then born suspended and the level meter silently reads zero forever.
      // resume() is safe to call even when not suspended, and this also means
      // the meter recovers on its own the next time any gesture fires
      // ensureVoice() again (idempotent — see ensureVoice).
      if (ac.state === 'suspended') { ac.resume().catch(() => {}); }
      const src = ac.createMediaStreamSource(stream);
      const an = ac.createAnalyser(); an.fftSize = 512;
      src.connect(an);
      const buf = new Uint8Array(an.frequencyBinCount);
      this._micAC = ac; this._micSrc = src; this._micAnalyser = an;   // retained so nodes can be disconnected on unmount
      const tick = () => {
        an.getByteTimeDomainData(buf);
        let sum = 0; for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; sum += v * v; }
        this.micLevel = Math.min(1, Math.sqrt(sum / buf.length) * 3.2);
        // While Atlas speaks, whatever this stream hears is by definition loudspeaker
        // bleed (it is the echo-cancelled stream, and the user is listening). Tracking it
        // adapts the barge-in threshold to the room and output volume rather than
        // hard-coding one environment. Decays slowly so a genuine interruption cannot
        // drag the floor up behind it.
        if (this._speaking) {
          this._echoFloor = Math.max(this.micLevel, (this._echoFloor || 0) * 0.995);
        } else {
          this._echoFloor = (this._echoFloor || 0) * 0.98;
        }
        this._micRaf = requestAnimationFrame(tick);
      };
      tick();
    }).catch((err) => {
      // Denied or deferred (commonly: no user gesture yet). Clear the in-flight
      // flag so the next user interaction retries — never lock voice out on a
      // first silent failure.
      this._micRequesting = false;
      log.info('perf.mic_unavailable', { name: err && err.name });
    });
  }

  // ---- Self-echo rejection --------------------------------------------------
  //
  // ROOT CAUSE: SpeechRecognition opens its OWN microphone capture. The
  // echoCancellation/noiseSuppression/autoGainControl constraints in startMicMeter()
  // apply to a different MediaStream — the level meter — and have never touched the
  // recognition path. Verified against the live API: the recognizer exposes only
  // grammars/lang/continuous/interimResults/maxAlternatives/processLocally/phrases,
  // there is no audio-constraint surface, and no way to attach a MediaStream to it.
  //
  // So AEC cannot be applied to STT from the page. Rejection has to happen on the
  // results, using two independent signals:
  //
  //   TEXT   does the transcript overlap what Atlas is CURRENTLY saying? Compared
  //          against the full pending utterance rather than the rendered caption
  //          (the caption lags/leads the audio), with token overlap rather than
  //          indexOf (ASR differs in casing, punctuation and word errors), and with
  //          NO length cap (the old `< 12` test let whole sentences straight through).
  //
  //   ENERGY is the microphone actually loud enough for someone in the room? The
  //          meter stream IS echo-cancelled, so loudspeaker bleed sits near the floor
  //          while a real speaker is well above it.
  //
  // A result is rejected only when it looks like Atlas's own words. Genuine barge-in
  // is preserved: loud, non-matching speech always interrupts.
  _isSelfEcho(heard) {
    // Decision turns on whether the user contributed words Atlas isn't saying —
    // not on energy, which was unreliable (the meter is a different stream, and a
    // loud speaker raised the floor so real speech got rejected). Barge-in wins.
    return classifyResult({
      heard,
      pendingSpeech: this._pendingSpeech,
      speaking: this._speaking,
      guardUntil: this._speechGuardUntil,
      now: performance.now(),
    });
  }

  onSpeech(e) {
    let interim = '', final = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) final += r[0].transcript; else interim += r[0].transcript;
    }
    const heard = (final || interim).trim();
    if (!heard) return;

    const verdict = this._isSelfEcho(heard);
    if (verdict.echo) {
      log.info('voice.self_echo_rejected', {
        chars: heard.length, reason: verdict.reason,
        overlap: Number(verdict.overlap.toFixed(2)),
        micLevel: Number((this.micLevel || 0).toFixed(3)),
      });
      return;
    }

    // Barge-in / wake: genuine speech stops Atlas and begins listening immediately
    if (this._speaking || this.PHASES[this.phaseIdx].name !== 'Listening') {
      if (this._speaking) log.info('voice.barge_in', { micLevel: Number((this.micLevel || 0).toFixed(3)) });
      this.bargeIn();
    }
    // Accumulate finalized speech across brief pauses. The Web Speech API
    // finalizes a segment whenever it detects a short silence, so a mid-sentence
    // breath ("build a concept for a company called… one stop") arrives as two
    // finals. Firing on the first one starts work on half a request — which is
    // exactly the "it began before I finished" bug. Instead we buffer the finals
    // and only end the turn after the user has genuinely stopped.
    if (final) this._finalBuf = ((this._finalBuf || '') + ' ' + final).trim();
    this.liveTranscript = ((this._finalBuf || '') + ' ' + interim).trim() || heard;

    // Debounced end-of-turn: any new speech (interim or final) resets the timer,
    // so it only fires after a real pause. Interim-only speech still ends the
    // turn if the recognizer never finalizes.
    if (this._eotDebounce) clearTimeout(this._eotDebounce);
    const SILENCE_MS = this._EOT_SILENCE_MS || 1000;
    const trailingInterim = interim.trim();
    this._eotDebounce = setTimeout(() => {
      this._eotDebounce = null;
      const utt = (this._finalBuf || trailingInterim || '').trim();
      this._finalBuf = '';
      if (utt) { log.info('stage.voice_detected', { chars: utt.length }); this.endOfTurn(utt); }
    }, SILENCE_MS);
  }

  // The active specialist's name + current status, in CinemaAI's type. Fades in
  // only while a specialist is working; the galaxy carries the rest.
  updateStatusReadout() {
    const name = this.refs.statusName, line = this.refs.statusLine, wrap = this.refs.statusWrap;
    if (!wrap) return;
    const active = this._choreoActive && this._activeName;
    wrap.style.opacity = active ? '1' : '0';
    if (!active) return;
    if (name) name.textContent = `${this._activeName} · ${this._activeRole || ''}`;
    if (line && this._activeStatuses) line.textContent = this._activeStatuses[this._statusIdx || 0] || '';
  }

  // ---- Handoff choreography ------------------------------------------------
  // The organisation working, told by the galaxy. One specialist is active at a
  // time; a beam of light travels from the previous focus (or Atlas's centre) to
  // the next, who brightens, grows and breathes while the others rest. The ring
  // never rearranges — only the spotlight moves. Driven entirely by the backend's
  // real sequence, so the visible handoffs reflect genuine sequential work.
  onSpecialistActive(p) {
    const idx = SPECIALISTS.findIndex((s) => s.name === p.owner);
    if (idx < 0) return;
    const from = (this._activeSpecialist != null) ? this._activeSpecialist : 'center';
    this._beams = this._beams || [];
    this._beams.push({ from, to: idx, t0: this.clock, dur: 0.7 });
    this._activeSpecialist = idx;
    this._choreoActive = true;
    this._activeName = p.owner;
    this._activeRole = p.isReview ? 'Executive review' : p.role;
    // Cycle the human status lines while this specialist works.
    this._activeStatuses = (p.statuses && p.statuses.length) ? p.statuses : ['Working'];
    this._statusIdx = 0;
    this._statusNextAt = this.clock + 1.5;
    log.info('choreo.specialist_active', { owner: p.owner, index: p.index });
  }

  onAtlasReturning() {
    // The pulse comes home; Atlas becomes the focus again.
    if (this._activeSpecialist != null) {
      this._beams = this._beams || [];
      this._beams.push({ from: this._activeSpecialist, to: 'center', t0: this.clock, dur: 0.7 });
    }
    this._activeSpecialist = null;
    this._activeStatuses = null;
    this._activeName = null;
    // Let the returning beam finish, then hand emphasis back to the normal path.
    if (this._choreoEndT) clearTimeout(this._choreoEndT);
    this._choreoEndT = setTimeout(() => { this._choreoActive = false; }, 900);
    log.info('choreo.atlas_returning', {});
  }

  bargeIn() {
    // A barge-in ends any handoff choreography in flight.
    this._choreoActive = false; this._activeSpecialist = null; this._activeStatuses = null; this._beams = [];
    try { AtlasSpeech.cancel(); } catch (_) {}  // instant stop
    // A barge-in starts a fresh utterance; drop any half-accumulated one and its
    // pending end-of-turn so the new speech is judged on its own.
    if (this._eotDebounce) { clearTimeout(this._eotDebounce); this._eotDebounce = null; }
    this._finalBuf = '';
    if (this._eotT) { clearTimeout(this._eotT); this._eotT = null; }  // cancel any pending turn advance
    if (this._watchdogT) { clearTimeout(this._watchdogT); this._watchdogT = null; }   // barge-in invalidates any pending watchdog
    this._turnId = (this._turnId || 0) + 1;   // invalidate any in-flight speaking / LLM turn
    try { AtlasLLM.cancel(); } catch (_) {}    // abort the LLM stream so tokens stop arriving
    this._speaking = false;
    this.energyAlpha = 0.42;
    this.liveTranscript = '';
    this.setPhase(1);   // Listening
  }

  // ---- Mission Brief entry (text-first) --------------------------------
  // Open / close the Mission Brief modal through the input provider.
  onOpenMission() { if (this._input) this._input.start(); }
  onMissionCancel() { if (this._input) this._input.stop(); }
  onMissionSubmit(text) { if (this._input) this._input.submit(text); }

  // Runs a submitted brief. This is the replacement for the speech path: the
  // text enters the SAME runtime (endOfTurn) that transcription used to feed —
  // orchestration, agents, streaming and Atlas's spoken reply are unchanged.
  _runMission(text) {
    const clean = String(text || '').trim();
    if (!clean) return;
    // "Mission received…" — shown the instant the modal closes, before the
    // phase machine transitions the interface into Mission Control.
    const cap = this.refs && this.refs.capB;
    if (cap) { cap.textContent = 'Mission received. Atlas is assembling the executive team…'; cap.style.opacity = 1; }
    this.endOfTurn(clean);
  }

  endOfTurn(utterance) {
    // Perf instrumentation: this marks the start of one response turn end-to-end.
    this._turnStart = performance.now();
    log.info('stage.final_transcript', { utterance });
    log.info('stage.end_of_turn', {});
    this._firstTokenMarked = false;
    log.info('perf.end_of_turn', { utterance });
    // Wake word + control / courtesy utterances answer instantly, ahead of any LLM call.
    // Task-initiating utterances (build, plan, show, status…) fall through to the full pipeline.
    //
    // Control words only count as commands when they are a SHORT, STANDALONE
    // utterance — "stop", "cancel that", "pause". A content word like "stop" or
    // "cancel" inside a real task ("build a concept for a company called One
    // Stop", "design a cancellation flow") must never halt Atlas. Word count is
    // the discriminator: a command is brief; a brief with the word in it is not.
    const trimmed = utterance.trim();
    const wordCount = trimmed.split(/\s+/).filter(Boolean).length;
    const isBrief = wordCount <= 4;
    const isControlCommand = isBrief
      && /^(atlas[,\s]+)?(stop|halt|pause|cancel|abort)\b/i.test(trimmed);
    const isCourtesy = isBrief && /^(atlas[,\s]+)?(thanks|thank you)\b/i.test(trimmed);
    const ack = acknowledge(utterance);
    const terminalAck = /^\s*atlas[.!?]?\s*$/i.test(trimmed)
      || isControlCommand || isCourtesy;
    if (ack && terminalAck) {
      this.atlasResonance();
      this.speak(ack, this.engine ? this.engine.atlasVoice() : { rate: 1.06, pitch: 0.8 }, () => {});
      return;
    }
    // context preserved in engine.memory; run the live pipeline on the real utterance
    if (this.mode === 'specialist') {
      this.setPhase(1);
      const idx = this.specialist;
      const turn = this._turnId = (this._turnId || 0) + 1;
      // LATENCY FIX: the network call now starts the instant end-of-turn fires, in parallel
      // with the 500ms listen-beat animation, instead of waiting for the timeout to elapse.
      const pending = AtlasLLM.complete(this.engine.atlasFocusPrompt(idx, utterance));
      clearTimeout(this._eotT);
      this._eotT = setTimeout(() => this.speakSpecialist(idx, utterance, pending), 500);
      return;
    }
    if (this.engine) {
      const t0 = performance.now();
      // Prompt construction, knowledge retrieval and conversation-memory lookup all run
      // inside orchestrate() — classify/select/edges are pure sync functions over the same
      // in-memory data, and memory.recent() is an O(1) array slice, so there is no awaited
      // I/O to parallelize here; the cost is entirely CPU-bound and already sub-millisecond.
      this.plan = this.engine.orchestrate(utterance);
      log.info('perf.retrieval', { ms: Math.round(performance.now() - t0) });
      // Kick off every engaged specialist's OWN LLM call against their OWN skill file, in
      // parallel, right now — so real per-specialist reasoning is already in flight before
      // Atlas ever composes its synthesis. beginAtlasRequest() awaits this before calling
      // composePrompt(), so Atlas's answer is grounded in genuine delegated work, not the
      // static brief templates.
      this._panelPromise = this.engine.runSpecialistPanel(this.plan, (req) => AtlasLLM.complete(req))
        .then((liveBriefs) => { this.plan.liveBriefs = liveBriefs; return liveBriefs; })
        .catch(() => ({}));
      // Memory-first retrieval: search the persistent filesystem store BEFORE the LLM call,
      // in parallel with delegation — never sequential, never blocking. Results are attached
      // to the plan and consumed by composePrompt ahead of in-tab/LLM-context history.
      this._memoryPromise = MemoryClient.search(utterance, { limit: 5 })
        .then((results) => { this.plan.longTermMemories = results; return results; })
        .catch(() => []);
      // LATENCY FIX: previously the fetch only started once the choreographed animation
      // phases (Understanding → Collaborating → Validation, several seconds) reached
      // Response and called speakAtlas(). The request now starts immediately here; tokens
      // are buffered until the Response phase visually arrives, then flushed to speech —
      // same UX/pacing, but time-to-first-token is no longer gated behind the animation.
      this.beginAtlasRequest(this.plan);
    }
    // advance the runtime: Understanding runs on the real plan; stages flow to Response
    clearTimeout(this._eotT);
    this._eotT = setTimeout(() => this.setPhase(2), 350);  // Understanding → (auto) → Response
  }

  // Starts the LLM request immediately at end-of-turn, well before the Response phase is
  // reached. Tokens/sentences are queued in _reqSentences until speakAtlas() (called when
  // the Response phase arrives) marks _speechReady and drains what's already arrived.
  beginAtlasRequest(plan) {
    const turn = this._turnId;
    this.engine.responseStarted({ turn });
    log.info('stage.request_started', { turn });
    this._armResponseWatchdog(turn);
    this._reqBuf = ''; this._reqSentences = []; this._reqDone = false; this._reqFallback = plan.atlas;
    this._speechReady = false;
    this._speechOpened = false;   // one speech channel per turn; see openSpeechChannel()
    if (!this.engine) return;
    log.info('perf.provider_request_start', {});
    // Wait for the specialist panel (each engaged executive's own skill-driven call) so
    // Atlas's request is composed with their REAL output, not the static brief. The panel
    // was already started in parallel back at endOfTurn, so this is usually an already-
    // resolved (or near-resolved) promise, not extra sequential latency.
    (this._panelPromise || Promise.resolve()).then(() => (this._memoryPromise || Promise.resolve())).then(() => {
      if (turn !== this._turnId) return;
      const request = this.engine.composePrompt(plan);
      // Stable per-tab id: AtlasProvider (backend orchestrator) uses this to
      // resume memory and, in the Phase 6 agency workflow, to know which
      // project (if any) this reply is about.
      request.sessionId = this._sessionId || (this._sessionId = getSessionId());
    const flushReq = (final) => {
      if (turn !== this._turnId) return;
      let m;
      while ((m = this._reqBuf.match(/^([\s\S]*?[.!?])\s+/)) && m[1].trim()) {
        this._reqSentences.push(m[1].trim());
        this._reqBuf = this._reqBuf.slice(m[0].length);
      }
      if (final) {
        const tail = this._reqBuf.trim(); this._reqBuf = '';
        if (tail) this._reqSentences.push(tail);
        log.info('perf.final_token', { ms: Math.round(performance.now() - this._turnStart) });
        this._reqDone = true;
      }
      this._drainReqSentences();
    };
    AtlasLLM.stream(request, {
      onToken: (t) => {
        if (turn !== this._turnId) return;
        if (!this._firstTokenMarked) { this._firstTokenMarked = true; log.info('stage.first_token_received', { ms: Math.round(performance.now() - this._turnStart) }); }
        this._reqBuf += t; flushReq(false);
      },
      onDone: (_text, meta) => {
        log.info('stage.stream_completed', { turn });
        flushReq(true);
        // Persist this turn to the filesystem memory store — fire-and-forget, never blocks
        // speech/response. Executives credited so future "find where Mercer discussed X"
        // queries work.
        MemoryClient.save({
          sessionId: this._sessionId || (this._sessionId = getSessionId()),
          userText: plan.userText, atlasText: this._reqSentences.length ? this._reqSentences.join(' ') : plan.atlas,
          executives: (plan.domains || []).map((o) => { const i = SPECIALISTS.findIndex(s => s.owner === o); return i >= 0 ? SPECIALISTS[i].name : o; }),
        });
        // ROOT-CAUSE FIX: the project payload already arrived reliably right
        // here, on the same per-request stream as the reply text. Deliver it
        // straight to ProjectWorkspace instead of relying solely on the
        // separate orchestration SSE stream, which has no replay — if that
        // connection was down or mid-reconnect (e.g. after a backend
        // restart) when the backend published its own copy, the workspace
        // would otherwise never learn the project was ready for approval.
        if (meta && meta.project) {
          const evtType = meta.project.stage === 'delivered'
            ? 'atlas_project_delivered' : 'atlas_project_awaiting_approval';
          dispatchLocalOrchestrationEvent(evtType, { project: meta.project });
        }
      },
      onError: (e) => { if (turn === this._turnId) log.error('llm.stream_failed', { turn, message: e && e.message, code: e && e.code }); },
    }).catch((e) => {
      if (turn !== this._turnId) return;
      log.error('llm.stream_rejected', { turn, message: e && e.message, code: e && e.code });
      this._reqDone = true; this._drainReqSentences();
    });
    });
  }

  // AUDIO FIRST: opens the speech channel the instant a coherent sentence exists,
  // instead of waiting for the phase machine to reach Response.
  //
  // Previously speech was gated behind the animation: endOfTurn armed a 350ms timer to
  // Understanding (2.6s) → Collaborating (6.0s) → Validation (2.4s) → Response, and only
  // on entering Response did speakAtlas() set _speechReady. Tokens arrived in ~1.2s and
  // then sat buffered for the remaining ~10s. Atlas finished thinking long before it was
  // allowed to speak — 11,350ms of fixed animation in front of every reply.
  //
  // Now the visuals follow the conversation: speech starts, and the phase machine is
  // pushed to Response so the interface catches up to what Atlas is already doing. Every
  // visual state still occurs in the same order; their durations compress to how long the
  // work actually took. Idempotent — the Response phase also calls speakAtlas(), and
  // whichever happens first wins.
  openSpeechChannel() {
    if (this._speechOpened || !this.engine) return;
    this._speechOpened = true;
    const turn = this._turnId;
    this.atlasResonance();
    const advance = () => { if (this.PHASES[this.phaseIdx].name === 'Response') this.setPhase(6); };
    log.info('stage.speech_started', { turn, audioFirst: true });
    if (this._turnStart) log.info('perf.speech_channel_open', { ms: Math.round(performance.now() - this._turnStart) });
    this.beginSpeechStream(this.engine.atlasVoice(), advance, turn);
    this._speechReady = true;
    // Visuals catch up to the audio rather than gating it. Not a jump-cut: the phases
    // between here and Response have already been entered and rendered, just briefly.
    if (this.PHASES[this.phaseIdx].name !== 'Response') this.setPhase(5);
  }

  // Flushes any sentences already buffered by beginAtlasRequest into the speech queue.
  // Opens the speech channel on demand, so the first complete sentence is spoken as soon
  // as it exists rather than when an animation says it may be.
  _drainReqSentences() {
    if (!this._speechReady && (this._reqSentences.length || this._reqDone)) this.openSpeechChannel();
    if (!this._speechReady) return;
    while (this._reqSentences.length) this.pushSpeechSentence(this._reqSentences.shift());
    if (this._reqDone) {
      // BUG FIX: beginSpeechStream() already opened a streamBegin() session before this
      // runs. Calling the separate one-shot speak() here (as before) started a second,
      // conflicting TTS call on top of that still-open stream — the browser's speech
      // queue would block on it and onDone never fired, freezing the phase machine on
      // any turn where the LLM produced nothing (missing/invalid API key, empty
      // response, provider error). Speak the fallback THROUGH the same open stream instead.
      if (!this._streamSpokeAny) this.pushSpeechSentence(this._reqFallback);
      this.endSpeechStream(this._turnId);
      this._speechReady = false;
    }
  }

  // Speech synthesis (one-shot) with natural pacing + word-synced captions — delegated to
  // AtlasSpeech (see src/voice/AtlasSpeech.js); AtlasOS owns only its own turn/state bookkeeping.
  speak(text, style, onDone) {
    this._speaking = true;
    this._pendingSpeech = text;
    this.engine.voiceStarted({ text: text.slice(0, 80) });
    if (this._liveRegion) this._liveRegion.textContent = '';   // reset so SR re-announces the new reply
    const tx = this.refs.voiceText;
    AtlasSpeech.speak(text, style, {
      onCaption: (shown) => { if (tx) tx.textContent = shown; if (this._liveRegion) this._liveRegion.textContent = shown; },
      onDone: () => { this._speaking = false; this._armEchoGuard(); if (onDone) onDone(); },
    });
  }

  speakAtlas() {
    const plan = this.plan; if (!plan) return;
    const advance = () => { if (this.PHASES[this.phaseIdx].name === 'Response') this.setPhase(6); };  // → Settling
    const fallback = plan.atlas;
    // The earcon fires in openSpeechChannel() so it plays at the moment Atlas actually
    // starts speaking, whichever path got there. Firing it here too would double it on
    // every turn that reached Response the normal way.
    if (!this.engine) { this.atlasResonance(); this.speak(fallback, { rate: 1.06, pitch: 0.8 }, advance); return; }

    // ROOT-CAUSE FIX: this used to start a SECOND, fully redundant AtlasLLM.stream()
    // call here (paying for two LLM requests per turn) while _speechReady — the flag
    // meant to flush the request already started by beginAtlasRequest() at end-of-turn
    // — was never set true anywhere, so that first request's tokens were always
    // silently discarded. Reuse the SAME turn/request instead: open the speech channel
    // and flush whatever has already arrived; beginAtlasRequest's flushReq() keeps
    // pushing the rest of the tokens into this same speech stream as they arrive.
    // Audio-first: the channel is normally already open by the time the Response phase
    // arrives, because _drainReqSentences() opens it as soon as a sentence exists.
    // openSpeechChannel() is idempotent, so this is now a safety net for the paths that
    // reach Response without any tokens (no engine, empty stream) rather than the
    // primary trigger it used to be.
    this.openSpeechChannel();
    this._drainReqSentences();
  }

  // ---- Streaming synthesis engine ----
  // One speech session that accepts sentences as they arrive and speaks them back-to-back
  // — delegated to AtlasSpeech; AtlasOS keeps only the turn/perf/fallback bookkeeping that
  // is its own business logic (whether anything was actually spoken, total-time perf marks).
  beginSpeechStream(style, onDone, turn) {
    this._speaking = true;
    this._pendingSpeech = '';
    this.engine.voiceStarted({ turn });
    this._streamOnDone = onDone;
    this._streamTurn = turn;
    this._streamDone = false;
    this._streamSpokeAny = false;
    if (this._liveRegion) this._liveRegion.textContent = '';
    if (this.refs.voiceText) this.refs.voiceText.textContent = '';
    const tx = this.refs.voiceText;
    AtlasSpeech.streamBegin(style, {
      onCaption: (shown) => { if (tx) tx.textContent = shown; if (this._liveRegion) this._liveRegion.textContent = shown; },
      onFirstAudio: () => { if (this._turnStart) log.info('perf.playback_start', { ms: Math.round(performance.now() - this._turnStart) }); },
      onDone: () => this._finishSpeechStream(turn),
    }, turn);
  }
  pushSpeechSentence(sentence) {
    if (!sentence) return;
    this._streamSpokeAny = true;
    // Echo comparison target. The rendered caption cannot be used for this: it is updated
    // per word by onboundary, so it races the audio it describes.
    this._pendingSpeech += ' ' + sentence;
    AtlasSpeech.pushSentence(sentence);
  }
  // BUG FIX: these two methods used to be defined TWICE each in this class. JS silently
  // keeps only the later definition, so the first pair (which told AtlasSpeech the stream
  // had actually ended) was dead code, and the live endSpeechStream() checked
  // `this._streamRunning` — a flag that only ever exists on the speech PROVIDER instance,
  // never on AtlasOS — so it was always undefined/falsy and never real-signalled the
  // provider. Merged into one correct pair below.
  endSpeechStream(turn) {
    if (turn !== this._turnId) return;
    log.info('stage.speech_end_requested', { turn });
    AtlasSpeech.streamEnd(turn);   // real completion still arrives async via onDone below
  }
  _finishSpeechStream(turn) {
    if (this._streamDone || turn !== this._turnId) return;
    this._streamDone = true;
    this._speaking = false;
    this._armEchoGuard();
    if (this._watchdogT) { clearTimeout(this._watchdogT); this._watchdogT = null; }
    this.engine.voiceFinished({ turn });
    this.engine.responseFinished({ turn });
    if (this._turnStart) log.info('stage.speech_finished', { turn, totalMs: Math.round(performance.now() - this._turnStart) });
    const cb = this._streamOnDone; this._streamOnDone = null;
    if (cb) cb();
  }

  // Room reverb and the recognizer's own buffering keep producing transcripts of Atlas's
  // last words for a short while after the audio stops. Text overlap still guards this
  // window; the flag just keeps _isSelfEcho active once _speaking has gone false.
  _armEchoGuard() {
    this._speechGuardUntil = performance.now() + 700;
  }

  // Watchdog: the network/LLM layer now has its own hard timeouts (BackendProvider), but
  // this is the last line of defense — if ANY step in Response (LLM stall, speech engine
  // stall, an exception swallowed somewhere) fails to reach _finishSpeechStream within the
  // ceiling, force a full reset back to idle. Never requires a page refresh. Extended to
  // 35s (from 20s) now that Response waits on the specialist panel before Atlas's own call
  // — two sequential LLM round trips need more headroom than one.
  _armResponseWatchdog(turn) {
    if (this._watchdogT) clearTimeout(this._watchdogT);
    this._watchdogT = setTimeout(() => {
      if (turn !== this._turnId || this._streamDone) return;
      log.error('stage.watchdog_timeout', { turn });
      this._recoverToListening(turn, 'watchdog_timeout');
    }, 35000);
  }
  _recoverToListening(turn, reason) {
    if (turn !== this._turnId) return;
    try { AtlasLLM.cancel(); } catch (_) {}
    try { AtlasSpeech.cancel(); } catch (_) {}
    this._speaking = false; this._streamDone = true; this._reqDone = true; this._reqSentences = [];
    if (this._watchdogT) { clearTimeout(this._watchdogT); this._watchdogT = null; }
    this.engine.voiceFinished({ turn }); this.engine.responseFinished({ turn });
    log.error('stage.recovered_to_listening', { turn, reason });
    this.setPhase(0);   // → Sleep, ready to listen again
  }

  // Atlas answering ABOUT a focused specialist. Named for the mode, not the
  // speaker: the voice is always Atlas's, and the reply refers to the specialist
  // in the third person. Previously this used engine.voiceFor(idx) — a different
  // rate/pitch per department — so the user heard a second AI take over the
  // conversation. One personality, start to finish.
  speakSpecialist(idx, utterance, pending) {
    if (idx == null || !this.engine) return;
    const style = this.engine.atlasVoice();
    const fallback = this.engine.specialistReply(idx, utterance);
    const turn = this._turnId;
    const done = () => {};
    (pending || AtlasLLM.complete(this.engine.atlasFocusPrompt(idx, utterance))).then((txt) => {
      if (turn !== this._turnId) return;              // barged-in: drop the stale reply
      this.speak((txt || fallback).trim(), style, done);
    }).catch((e) => {
      if (turn === this._turnId) { log.error('llm.complete_failed', { turn, idx, message: e && e.message, code: e && e.code }); this.speak(fallback, style, done); }
    });
  }

  // The panel now says who Atlas handed the work to, phrased so Atlas remains
  // the subject. Confidence lives on the agent's own card (it already had a
  // bar); objective and output are gone — Atlas says both aloud, better.
  fillPanel(idx, brief) {
    if (idx == null || !brief) return;
    const r = this.refs, a = this.agents[idx];
    if (r.pLead) r.pLead.textContent = `I've asked ${a.name} to take this — ${(brief.role || a.role)}.`;
  }

  // ---- Live reasoning stream -------------------------------------------
  // One region, fed by real backend orchestration events. Replaces the floating
  // Mission Control panel AND the templated "Live Reasoning" that repeated the
  // same three sentences every turn.
  pushReasoning(line) {
    const host = this.refs.pStream;
    if (!host || !line) return;
    const row = document.createElement('div');
    row.className = 'cai-mc-line';
    row.style.cssText = 'display:flex;align-items:flex-start;gap:8px';
    const tick = document.createElement('span');
    tick.textContent = '✓';
    tick.style.cssText = "font-family:'IBM Plex Mono',monospace;font-size:9px;line-height:1.55;color:#c98a4b;flex-shrink:0";
    const text = document.createElement('span');
    text.textContent = line;
    text.style.cssText = 'font-size:13.5px;font-weight:300;line-height:1.55;color:#e6e1d8;letter-spacing:.1px;transition:color .5s ease';
    row.appendChild(tick); row.appendChild(text);
    // Earlier steps recede so the eye lands on what just happened.
    Array.from(host.children).forEach((el) => {
      const t = el.lastChild; if (t) t.style.color = '#8f897f';
    });
    host.appendChild(row);
    while (host.children.length > 7) host.removeChild(host.firstChild);
    this.showContextPanel();
  }

  // ---- Contextual visibility -------------------------------------------
  // Conversation and Knowledge never call this, so the panel simply never
  // appears for them. Reasoning and Execution open it; completion closes it and
  // the interface returns to conversation.
  // These set intent only. The animation loop owns the panel's DOM, so there is
  // exactly one writer and the eased transition is never fought by an imperative
  // style assignment.
  showContextPanel() {
    if (this._panelHideT) { clearTimeout(this._panelHideT); this._panelHideT = null; }
    this._panelWanted = true;
    const p = this.refs.panelRef;
    if (p) p.classList.add('cai-context-open');
  }

  hideContextPanel(delay = 1600) {
    if (this._panelHideT) clearTimeout(this._panelHideT);
    // A short hold so the last line stays readable, then it retires. This delays
    // nothing except the panel's own exit — never Atlas, never audio.
    this._panelHideT = setTimeout(() => {
      this._panelWanted = false;
      const p = this.refs.panelRef;
      if (p) p.classList.remove('cai-context-open');
      setTimeout(() => { if (this.refs.pStream) this.refs.pStream.innerHTML = ''; }, 800);
    }, delay);
  }

  streamWords(text, frac) {
    const words = text.split(' ');
    const n = Math.max(0, Math.min(words.length, Math.ceil(frac * words.length)));
    return words.slice(0, n).join(' ');
  }

  updateConversation() {
    const now = performance.now();
    let dt = (now - this.lastNow) / 1000; this.lastNow = now;
    if (dt > 0.05) dt = 0.05;
    this.clock += dt;
    const autoplay = this.props.autoplay !== false && !this.paused;
    const pace = Math.max(0.4, this.props.pace || 1);
    const phase = this.PHASES[this.phaseIdx];
    const dur = phase.dur * pace;
    const elapsed = this.clock - this.phaseT0;
    let tgt, tgtEnergy;
    if (this.mode === 'specialist') {
      // frozen, attentive: the organization holds a direct line to one specialist
      this.engagedT = [this.specialist]; this.primaryT = this.specialist;
      tgt = { speed: 0.4, alpha: 0.95, coreScale: 0.92, ringVis: 0.55 }; tgtEnergy = 0.85;
    } else {
      const rest = this.PHASES[this.phaseIdx].name;
    if (autoplay && rest !== 'Sleep') {
      if (rest === 'Listening') {
        // When the microphone is live, Atlas holds here calmly and waits for the
        // user — it must never start narrating demo missions to itself while
        // someone is sitting in front of it. The ambient auto-demo below only
        // runs in the pure visual showcase (no mic granted), where there is no
        // real conversation to interrupt.
        const midUtterance = this.voiceActive && !!this.liveTranscript;
        if (!VOICE_INPUT_ENABLED) {
          // Text-first: the app rests quietly and waits for a Mission Brief.
          // Never auto-run hardcoded demo missions ("Should we take this $30k
          // project…") — with voice input off, voiceActive is always false, so
          // that idle showcase would otherwise loop forever as phantom input.
        } else if (this.voiceActive) {
          // live and listening — do nothing; wait for genuine speech
        } else if (!midUtterance && elapsed > dur) {
          if (!this.plan && this.engine) this.plan = this.engine.orchestrate(this.engine.nextMission(), { remember: false });
          this.setPhase(2);
        }
      } else if (rest === 'Response') {
        // in voice, speech synthesis onDone advances; otherwise time it out
        if (!this.voiceActive && elapsed > dur) this.setPhase(6);
        else if (this.voiceActive && elapsed > dur + 6) this.setPhase(6);  // safety
      } else if (elapsed > dur) {
        this.setPhase((this.phaseIdx + 1) % this.PHASES.length);
      }
    }
    // deep-sleep ember: the longer the organization rests, the more it contracts
    if (rest === 'Sleep') this.sleepT += dt; else this.sleepT = 0;
    const emberTarget = Math.max(0, Math.min(1, (this.sleepT - 9) / 12));
    this.ember += (emberTarget - this.ember) * (1 - Math.exp(-1.2 * dt));
      tgt = phase; tgtEnergy = phase.energy;
    }
    // Never "Specialist": the user has not switched to anyone. Atlas has simply
    // brought one colleague's work to the front of the conversation.
    const dispName = this.mode === 'specialist' ? 'Focused' : this.PHASES[this.phaseIdx].name;
    // ease factors toward the target — inertia gives every transition weight
    const k = 1 - Math.exp(-1.9 * dt);
    for (const key of ['speed', 'alpha', 'coreScale', 'ringVis']) {
      this.conv[key] += (tgt[key] - this.conv[key]) * k;
    }
    this.energyAlpha += (tgtEnergy - this.energyAlpha) * (1 - Math.exp(-2.6 * dt));
    if (this.voiceActive && this.PHASES[this.phaseIdx].name === 'Listening') this.energyAlpha = Math.max(this.energyAlpha, 0.72 + 0.28 * this.micLevel);
    // Atlas is the visual centre and stays that way. While it speaks, the core
    // lifts and the surrounding organisation eases back a little — the team
    // remains present and legible, it simply stops competing with the voice.
    // Eased rather than switched, so the shift reads as breathing.
    const focusTarget = this._speaking ? 1 : 0;
    this._atlasFocus = (this._atlasFocus || 0)
      + (focusTarget - (this._atlasFocus || 0)) * (1 - Math.exp(-3.4 * dt));
    if (this._atlasFocus > 0.01) this.energyAlpha = Math.min(1, this.energyAlpha * (1 + 0.22 * this._atlasFocus));
    // ---- Organizational choreography: selection, movement, confidence, tension ----
    const name = dispName;
    const working = name === 'Collaborating' || name === 'Validation' || name === 'Response';
    this.agents.forEach((a, i) => {
      let base = this.primaryT === i ? 1 : (this.engagedT.indexOf(i) >= 0 ? 0.6 : 0);
      if (this.mode === 'specialist' && a._helpUntil && this.clock < a._helpUntil) base = Math.max(base, 0.4);
      // During a real handoff, the backend's sequence is the source of truth:
      // exactly one specialist is active and the rest rest, whatever the local
      // phase machine thinks. This is what makes "one at a time" honest.
      if (this._choreoActive) base = (i === this._activeSpecialist) ? 1 : 0.1;
      // a specialist only wakes once Atlas has reached out to it (sequenced selection)
      const target = (base > 0 && (this._choreoActive || this.clock >= a.selReadyAt)) ? base : 0;
      // critically-weighted spring — bodies with mass settle into place, slight overshoot
      a.actVel += ((target - a.act) * 70 - a.actVel * 16) * dt;
      a.act += a.actVel * dt;
      if (a.act < 0) { a.act = 0; if (a.actVel < 0) a.actVel = 0; }
      // Atlas physically reaches toward each chosen specialist as it is selected
      if (base > 0 && !a._reached && this.clock >= a.selReadyAt) {
        a._reached = true; a.ack = 1; this.reaches.push({ b: a, t0: this.t, dur: 0.9 });
      }
      a.ack += (0 - a.ack) * (1 - Math.exp(-6 * dt));   // acknowledgment flash decays
      // confidence spreads outward from Atlas; validation is it reaching its true value
      if (working && a.confNow != null && (this.primaryT === i || this.engagedT.indexOf(i) >= 0) && this.clock >= a.confStartAt) {
        a.confNow += ((a.confTarget || 90) - a.confNow) * (1 - Math.exp(-0.75 * dt));
      }
      // uncertainty = a trembling, unsteady field until confidence validates it
      let jt = 0;
      if ((this.primaryT === i || this.engagedT.indexOf(i) >= 0) && a.confNow != null) jt = Math.max(0, 1 - a.confNow / (a.confTarget || 90));
      if (this.tension && !this.tension.resolved && (a === this.tension.a || a === this.tension.b)) jt += this._reducedMotion ? 0.15 : 0.9; // disagreement
      a.jitter += (jt - a.jitter) * (1 - Math.exp(-4 * dt));
      a.hoverAmt += ((this.hovered === i ? 1 : 0) - a.hoverAmt) * (1 - Math.exp(-8 * dt)); // hover preview
      // Throttled progress push: engine stays the source of truth for workload, but we
      // only report whole-percent changes so the event bus/history isn't flooded at 60fps.
      if (a.confNow != null) {
        const pct = Math.round(a.confNow);
        if (a._lastReportedPct !== pct) { a._lastReportedPct = pct; this.engine.updateProgress(i, pct, Math.round(a.confNow)); }
      }
    });
    // disagreement between two specialists, resolved by Atlas intervening (organization mode only)
    if (this.mode === 'org' && name === 'Collaborating') {
      if (!this.tension && this.clock > this.nextTension && this.plan && this.plan.engaged.length > 1) {
        const eng = this.plan.engaged;
        const x = this.agents[eng[Math.floor(Math.random() * eng.length)]];
        let y; do { y = this.agents[eng[Math.floor(Math.random() * eng.length)]]; } while (y === x);
        this.tension = { a: x, b: y, t0: this.clock, dur: 2.4, resolved: false };
      }
      if (this.tension) {
        const te = this.clock - this.tension.t0;
        if (!this.tension.resolved && te > this.tension.dur * 0.55) {
          this.tension.resolved = true;
          this.calmPulses.push({ t0: this.t, dur: 1.6 });     // Atlas intervenes — a calming wave
          [this.tension.a, this.tension.b].forEach(x => { if (x.confNow != null) { const tgt = x.confTarget || 90; x.confNow = Math.min(tgt, x.confNow + (tgt - x.confNow) * 0.6 + 5); } });
        }
        if (te > this.tension.dur) { this.nextTension = this.clock + 3 + Math.random() * 2; this.tension = null; }
      }
    }
    // internal coordination: in Specialist Mode the specialist quietly loops in a peer via Atlas
    if (this.mode === 'specialist' && this.specialist != null && this.clock > this.nextInternal) {
      this.nextInternal = this.clock + 4 + Math.random() * 3;
      const others = this.agents.map((_, x) => x).filter(x => x !== this.specialist);
      const helper = others[Math.floor(Math.random() * others.length)];
      this.transfers.push({ a: this.agents[this.specialist], b: this.agents[helper], t0: this.t, dur: 1.4 });
      this.agents[helper]._helpUntil = this.clock + 1.7;
    }
    // celebration bloom clock
    if (this.bloom) { this.bloomK = (this.clock - this.bloom.t0) / this.bloom.dur; if (this.bloomK >= 1) { this.bloom = null; this.bloomK = null; } }
    else this.bloomK = null;
    this._engagedAny = this.agents.some(a => a.act > 0.06);
    // Contextual visibility. The panel is no longer tied to "is a specialist
    // selected" — Atlas selects specialists for reasoning AND execution, but a
    // question answered directly must leave the interface alone. _panelWanted is
    // set by real orchestration events (which Conversation and Knowledge modes
    // never publish) and cleared on completion, so the panel appears only while
    // work is genuinely progressing and then retires on its own.
    const pv = this._panelWanted ? 1 : 0;
    this.panelVis += (pv - this.panelVis) * (1 - Math.exp(-2.2 * dt));
    // ---- conversation DOM ----
    this.updateVoiceDOM(dispName, elapsed, dur);
    // The contextual panel's visibility is a CSS class (see showContextPanel),
    // not a per-frame style write: transitions run without requestAnimationFrame,
    // so it cannot be frozen by a throttled render loop.
    // Confidence is rendered once, on the active agent's own card (wBar) — it
    // used to appear there AND as a second bar in this panel.
    const sl = this.refs.stateLabelEl;
    if (sl) {
      sl.textContent = dispName;
      // At rest the field animation and Atlas's own voice already say where we
      // are; a redundant word competing for attention is exactly the noise this
      // pass removes.
      sl.style.opacity = (this._panelWanted || this._speaking) ? 0.9 : 0;   // also set on transition below
    }
  }

  updateVoiceDOM(name, elapsed, dur) {
    const r = this.refs;
    const bar = r.voiceBar, sp = r.voiceSpeaker, tx = r.voiceText;
    let speaker = '', text = '', barOp = 0.4, spColor = '#6b6660', writeText = true;
    if (name === 'Specialist') {
      speaker = 'Speaking with ' + this.agents[this.specialist].name; barOp = 0.7; spColor = '#c98a4b';
    }
    // Rest-state input prompts ("Speak naturally", "Listening") only make sense
    // when the microphone is live. In the text-first experience the "Talk to
    // Atlas" button is the resting call to action, so these stay blank.
    else if (name === 'Sleep') { speaker = VOICE_INPUT_ENABLED ? 'Speak naturally to Atlas' : ''; barOp = 0.4; }
    else if (name === 'Listening') { speaker = VOICE_INPUT_ENABLED ? 'Listening' : ''; barOp = this.voiceActive ? (0.5 + 0.5 * this.micLevel) : 1; text = this.voiceActive ? this.liveTranscript : this.streamWords((this.plan && this.plan.userText) || '', Math.min(1, elapsed / (dur * 0.8))); }
    else if (name === 'Understanding') { barOp = 0.55; }   // no words — the ring reorganizes
    else if (name === 'Collaborating') { barOp = 0.6; }
    else if (name === 'Validation') { barOp = 0.55; }     // the field settles as confidence lands
    else if (name === 'Response') {
      speaker = 'Atlas'; barOp = 0.9;
      // Atlas's REAL answer is streamed into the caption by the speech channel
      // (beginSpeechStream → onCaption). `plan.atlas` is only the local template
      // synthesis ("Mercer's on it — Positioning angle…") — never the real
      // reply in backend mode. So once a real response is streaming, let the
      // speech caption stand; fall back to the template only as a true offline
      // preview when nothing is actually being produced.
      const hasRealResponse = this._streamSpokeAny || this._reqDone
        || (this._reqSentences && this._reqSentences.length)
        || (this._reqBuf && this._reqBuf.length);
      if (hasRealResponse) writeText = false;
      else text = this.streamWords((this.plan && this.plan.atlas) || '', Math.min(1, elapsed / (dur * 0.85)));
    }
    else { barOp = 0.5; }                                   // Settling
    if (sp && sp.textContent !== speaker) sp.textContent = speaker;
    if (sp) { sp.style.opacity = speaker ? 0.8 : 0; sp.style.color = spColor; }
    if (tx && writeText && tx.textContent !== text) tx.textContent = text;
    if (tx && writeText) tx.style.opacity = text ? 1 : 0;
    // screen-reader parity in the non-voice fallback (voice path mirrors via speak())
    if (writeText && !this.voiceActive && name === 'Response' && this._liveRegion && this._liveRegion.textContent !== text) this._liveRegion.textContent = text;
    if (bar) bar.style.opacity = barOp;
  }

  drawInflow(ctx, ang, k, alpha) {
    const r0 = this.R * 0.98, r1 = this.R * 0.14;
    const rr = r0 + (r1 - r0) * k;
    const x = this.cx + Math.cos(ang) * rr, y = this.cy + Math.sin(ang) * rr;
    const fade = Math.sin(k * Math.PI);
    const g = ctx.createRadialGradient(x, y, 0, x, y, 6);
    g.addColorStop(0, `rgba(226,190,150,${0.8 * fade * alpha})`);
    g.addColorStop(1, 'rgba(184,115,51,0)');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(x, y, 6, 0, Math.PI * 2); ctx.fill();
  }

  drawReach(ctx, agent, k, alpha) {
    if (!agent || agent._x == null) return;
    // a packet extends from Atlas out to the chosen specialist — selection made visible
    const x = this.cx + (agent._x - this.cx) * k;
    const y = this.cy + (agent._y - this.cy) * k;
    const fade = Math.sin(k * Math.PI);
    const g = ctx.createRadialGradient(x, y, 0, x, y, 6.5);
    g.addColorStop(0, `rgba(238,206,168,${0.9 * fade * alpha})`);
    g.addColorStop(1, 'rgba(184,115,51,0)');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(x, y, 6.5, 0, Math.PI * 2); ctx.fill();
  }

  drawTension(ctx, a, b, intensity, alpha) {
    if (!a._x || !b._x || intensity <= 0) return;
    // a taut, stuttering copper thread — the friction of two minds disagreeing
    const segs = 7;
    ctx.strokeStyle = `rgba(206,146,86,${0.28 * intensity * alpha})`;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let i = 0; i <= segs; i++) {
      const u = i / segs;
      const jx = (Math.random() - 0.5) * 6 * intensity;
      const jy = (Math.random() - 0.5) * 6 * intensity;
      const x = a._x + (b._x - a._x) * u + jx;
      const y = a._y + (b._y - a._y) * u + jy;
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    }
    ctx.stroke();
  }

  // ARIA live region — mirrors Atlas's spoken response for screen readers (visually hidden)
  setupLiveRegion() {
    if (this._liveRegion || typeof document === 'undefined') return;
    const el = document.createElement('div');
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.setAttribute('aria-atomic', 'true');
    el.style.cssText = 'position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);clip-path:inset(50%);border:0;white-space:nowrap;';
    document.body.appendChild(el);
    this._liveRegion = el;
  }

  resize() {
    // Cap devicePixelRatio: high-DPI/Retina/4K panels gain little visible sharpness on a
    // particle field but cost GPU fill-rate quadratically. Cap tighter as the panel grows.
    const raw = window.devicePixelRatio || 1;
    // Cap DPR tighter as the panel grows — backing-store memory & fill-rate scale with pixel count.
    const px = window.innerWidth * window.innerHeight;
    const cap = px > 4000000 ? 1.25 : (px > 2800000 ? 1.5 : 2);
    const dpr = Math.min(raw, cap);
    this._dpr = dpr;
    this.w = window.innerWidth; this.h = window.innerHeight;
    this.cv.width = this.w * dpr; this.cv.height = this.h * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.cx = this.w / 2; this.cy = this.h / 2 - 8;
    this.R = Math.min(this.w * 0.35, this.h * 0.62);
  }

  initField() {
    // ---- Organization Ring: a living gravitational field with specialist territories ----
    const ring = [];
    // Adaptive density: halve the particle budget on low-core devices to hold 60fps.
    const perf = (navigator.hardwareConcurrency || 8) <= 4 ? 0.6 : 1;
    const N = Math.round(860 * perf);
    const agentAng = this.agents.map(a => a.angDeg * Math.PI / 180);
    this.agentAng = agentAng;
    // independent regional rhythms — incommensurate freqs so no two regions ever
    // breathe or accelerate in sync. Scales to any executive count: the first 6 values
    // are the tuned original constants (unchanged layout for the current roster);
    // any additional executive gets a golden-ratio-detuned repeat so it never locks
    // into sync with an earlier region either.
    const BASE_FREQ = [0.130, 0.187, 0.101, 0.233, 0.157, 0.091];
    const BASE_FREQS = [0.071, 0.053, 0.089, 0.041, 0.067, 0.049];
    const NA = this.agents.length;
    this.regFreq  = Array.from({ length: NA }, (_, i) => BASE_FREQ[i % 6]  * (1 + 0.618 * Math.floor(i / 6)));
    this.regFreqS = Array.from({ length: NA }, (_, i) => BASE_FREQS[i % 6] * (1 + 0.618 * Math.floor(i / 6)));
    for (let i = 0; i < N; i++) {
      const clustered = Math.random() < 0.48;   // ~half form specialist territories
      let th, region;
      if (clustered) {
        region = Math.floor(Math.random() * NA);
        const spread = 0.20 + Math.random() * 0.16;
        const g = (Math.random() + Math.random() + Math.random() - 1.5) / 1.5; // ~gaussian
        th = agentAng[region] + g * spread;
      } else {
        region = -1;                            // diffuse suspended field
        th = Math.random() * Math.PI * 2;
      }
      const z = Math.random();                  // depth: 0 near … 1 far
      const band = 0.80 + Math.random() * 0.30;
      const inward = Math.random() < 0.06 ? 0.55 + Math.random() * 0.3 : 1;
      ring.push({
        th, region, z,
        base: this.R * band * inward,
        off: Math.random() * Math.PI * 2,
        size: (0.5 + Math.random() * 1.7) * (1 - z * 0.45),
        sp: 0.018 + Math.random() * 0.05,
        ph: Math.random() * Math.PI * 2,
        warm: Math.random(),
      });
    }
    this.ring = ring;
    const core = [];
    const NC = Math.round(2200 * perf);
    for (let i = 0; i < NC; i++) {
      const rn = Math.pow(Math.random(), 0.68);          // density biased to center
      core.push({
        th: Math.random() * Math.PI * 2,
        r0: rn * this.R * 0.19,
        rn,                                              // normalized 0..1 radius
        size: 0.5 + Math.random() * 1.5 * (1 - rn * 0.5),
        ph: Math.random() * Math.PI * 2,
        grp: Math.random() * Math.PI * 2,               // fracture group phase
        spin: 0.5 + Math.random() * 0.5,
      });
    }
    this.core = core;
  }

  agentPos(a, sf) {
    const ang = a.angDeg * Math.PI / 180;
    const rad = this.R * (0.98 - 0.30 * a.act) * (0.85 + sf.coreScale * 0.15);
    return { x: this.cx + Math.cos(ang) * rad, y: this.cy + Math.sin(ang) * rad, ang };
  }

  draw() {
    const ctx = this.ctx; if (!ctx) return;
    // Idle throttle: in deep Sleep the field is nearly static — render every other frame
    // (~30fps) to roughly halve idle CPU. Active phases always run full 60fps.
    if (this.PHASES && this.PHASES[this.phaseIdx] && this.PHASES[this.phaseIdx].name === 'Sleep' && this.ember > 0.5) {
      this._frameSkip = !this._frameSkip;
      if (this._frameSkip) return;
    }
    this.updateConversation();
    const sf = this.stateFactors();
    this.t += 0.016 * sf.speed;

    ctx.clearRect(0, 0, this.w, this.h);
    ctx.globalCompositeOperation = 'lighter';

    // ---- Organization Ring — a living gravitational field ----
    const ringAlpha = sf.alpha * sf.ringVis;
    const T = this.t;
    // per-region expansion + acceleration this frame (each independent)
    const regExp = [], regAcc = [];
    for (let i = 0; i < this.regFreq.length; i++) {
      regExp[i] = 1 + 0.11 * Math.sin(T * this.regFreq[i] + i * 1.7)
                    + 0.05 * Math.sin(T * this.regFreq[i] * 2.3 + i);
      regAcc[i] = 0.55 + 0.45 * Math.sin(T * this.regFreqS[i] + i * 2.1);
    }
    for (const p of this.ring) {
      const reg = p.region;
      // regions accelerate and slow independently; diffuse field drifts on a global swell
      const acc = reg >= 0 ? regAcc[reg]
                           : 0.5 + 0.5 * Math.sin(p.th * 2 + T * 0.12);
      p.th += p.sp * 0.02 * (0.4 + acc) * sf.speed;
      // regional expand/contract + personal breath + global octaves — never identical
      const expand = reg >= 0 ? regExp[reg]
                              : 1 + 0.06 * Math.sin(p.th * 3 - T * 0.19)
                                  + 0.04 * Math.sin(p.th * 7 + T * 0.11);
      const personal = Math.sin(T * 0.7 + p.ph) * this.R * 0.02;
      // hierarchy: each territory's activation draws it inward and densifies it
      let regPull = 1, regBoost = 1;
      const engagedAny = this._engagedAny;
      if (reg >= 0) {
        const act = this.agents[reg].act;
        regPull = 1 - 0.12 * act;
        regBoost = engagedAny ? (0.4 + 1.5 * act) : 1;
      } else if (engagedAny) {
        regBoost = 0.6;                         // diffuse field recedes during work
      }
      const rad = p.base * expand * regPull + personal;
      // atmospheric perspective + subtle depth parallax
      const par = (1 - p.z) * 2.4 * Math.sin(T * 0.4 + p.off);
      const x = this.cx + Math.cos(p.th) * rad + par;
      const y = this.cy + Math.sin(p.th) * rad;
      const tw = 0.55 + 0.45 * Math.sin(T * 1.1 + p.ph);
      const depthDim = 0.35 + 0.65 * (1 - p.z);
      const a = ringAlpha * (0.07 + 0.26 * tw) * depthDim * regBoost;
      // near = copper, far = cool graphite (depth reads as receding into space)
      const cw = p.warm > 0.6;
      const nr = cw ? 190 : 148, ng = cw ? 124 : 120, nb = cw ? 74 : 104;
      const r = nr * (1 - p.z) + 104 * p.z;
      const g = ng * (1 - p.z) + 100 * p.z;
      const b = nb * (1 - p.z) + 98 * p.z;
      ctx.fillStyle = `rgba(${r|0},${g|0},${b|0},${Math.max(a, 0)})`;
      const s = p.size * (0.9 + 0.3 * (1 - p.z));
      ctx.fillRect(x - s * 0.5, y - s * 0.5, s, s);
    }

    // ---- Agents (living phenomena) ----
    for (const a of this.agents) {
      const pos = this.agentPos(a, sf);
      a._x = pos.x; a._y = pos.y;              // steady anchor for labels + links
      let dx = pos.x, dy = pos.y;
      // uncertainty: an unsteady specialist trembles until its confidence validates
      if (a.jitter > 0.01) {
        const j = a.jitter * this.R * 0.014;
        dx += Math.sin(this.t * 11 + a.seed) * j;
        dy += Math.cos(this.t * 13.7 + a.seed) * j;
      }
      // disagreement: two specialists lean apart under tension
      if (this.tension && !this.tension.resolved && (a === this.tension.a || a === this.tension.b)) {
        const other = a === this.tension.a ? this.tension.b : this.tension.a;
        const ldx = a._x - other._x, ldy = a._y - other._y, d = Math.hypot(ldx, ldy) || 1;
        const amp = (Math.sin((this.clock - this.tension.t0) * 6) + 1) * 0.5 * this.R * 0.03;
        dx += ldx / d * amp; dy += ldy / d * amp;
      }
      const on = a.act > 0.55;
      // Focus by emphasis, never by relocation OR removal. The galaxy is the
      // identity: every specialist stays visible at all times, because the
      // interface must always say "the team is here", never "the team appears
      // when needed". Attention is directed with light and scale, and the
      // floors below are what keep an unengaged specialist present rather than
      // dimmed out of existence.
      //
      //   AT REST      calm, not hidden — the whole organisation is legible
      //   ENGAGED      collaborators recede but stay clearly there
      //   LEAD         brighter, slightly larger, slightly more motion
      const REST_CALM = 0.78;        // conversation mode: quieter, still alive
      const PRESENCE_FLOOR = 0.55;   // an unengaged specialist never falls below this
      // While Atlas speaks, the surrounding team steps back by a fixed, gentle
      // amount — never below the presence floor, so nobody vanishes mid-sentence.
      const speakingRecess = 1 - 0.18 * (this._atlasFocus || 0) * (1 - a.act);
      const idleFade = (this._engagedAny
        ? (PRESENCE_FLOOR + (1 - PRESENCE_FLOOR) * a.act)
        : REST_CALM) * speakingRecess;
      // Identity comparison, not index: this loop iterates values
      // (`for (const a of this.agents)`) and has no index in scope.
      const isLead = this._choreoActive ? (this._activeSpecialist === i)
        : (this.primaryT != null && this.agents[this.primaryT] === a);
      // Eased so the lift arrives with the agent's own activation rather than
      // snapping the instant the plan changes.
      const leadLift = isLead ? 1 + 0.40 * Math.min(1, a.act) : 1;
      let bright = (0.42 + 0.95 * a.act) * sf.alpha * idleFade * leadLift;
      // A slow breath on the lead only — subtle motion that reads as presence,
      // not as a progress indicator.
      if (isLead && a.act > 0.2) bright *= 1 + 0.06 * Math.sin(this.t * 1.6);
      // Scale is the other half of the emphasis, and it is deliberately small:
      // the eye reads a 12% size change as focus, while anything larger would
      // start to feel like the layout moving.
      const leadScale = isLead ? 1 + 0.12 * Math.min(1, a.act) : 1;
      if (this.bloomK != null && a.act > 0.2) bright *= 1 + 0.45 * Math.sin(this.bloomK * Math.PI); // celebration lift
      if (a.ack > 0.01) bright *= 1 + 0.6 * a.ack;                                                  // acknowledgment nod
      if (a.hoverAmt > 0.01) bright *= 1 + 0.4 * a.hoverAmt;                                         // hover preview
      this.drawPhenomenon(ctx, a, { x: dx, y: dy, ang: pos.ang }, bright, on, leadScale);
    }

    // ---- Handoff beams: light travelling between specialists ----
    // A bright copper pulse with a fading trail, from the previous focus (or
    // Atlas's centre) to the next active specialist. Same palette as everything
    // else; the only new motion is the travelling point.
    if (this._beams && this._beams.length) {
      const posOf = (ref) => ref === 'center'
        ? { x: this.cx, y: this.cy }
        : (this.agents[ref] ? { x: this.agents[ref]._x, y: this.agents[ref]._y } : null);
      this._beams = this._beams.filter((b) => {
        const A = posOf(b.from), B = posOf(b.to);
        const k = (this.clock - b.t0) / b.dur;
        if (!A || !B || A.x == null || B.x == null || k >= 1) return k < 1 && A && B;
        const ease = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
        const hx = A.x + (B.x - A.x) * ease, hy = A.y + (B.y - A.y) * ease;
        // fading trail behind the head
        for (let t = 0; t < 6; t++) {
          const tk = Math.max(0, ease - t * 0.05);
          const tx = A.x + (B.x - A.x) * tk, ty = A.y + (B.y - A.y) * tk;
          const al = (1 - t / 6) * 0.5 * Math.sin(Math.min(1, k) * Math.PI);
          ctx.beginPath();
          ctx.fillStyle = `rgba(226,168,116,${al})`;
          ctx.arc(tx, ty, 2.6 - t * 0.3, 0, Math.PI * 2); ctx.fill();
        }
        // bright head with glow
        const glow = ctx.createRadialGradient(hx, hy, 0, hx, hy, 14);
        glow.addColorStop(0, 'rgba(246,228,208,0.9)');
        glow.addColorStop(0.4, 'rgba(226,168,116,0.5)');
        glow.addColorStop(1, 'rgba(200,138,75,0)');
        ctx.fillStyle = glow;
        ctx.beginPath(); ctx.arc(hx, hy, 14, 0, Math.PI * 2); ctx.fill();
        return true;
      });
    }

    // ---- Active-specialist status line (cycles while they work) ----
    if (this._choreoActive && this._activeStatuses && this.clock >= (this._statusNextAt || 0)) {
      this._statusIdx = ((this._statusIdx || 0) + 1) % this._activeStatuses.length;
      this._statusNextAt = this.clock + 1.5;
    }
    this.updateStatusReadout();

    // ---- Collaboration + energy flow ----
    const pname = this.PHASES[this.phaseIdx].name;
    if (pname === 'Collaborating' && this.plan && this.plan.edges && this.plan.edges.length) {
      // brief copper packets travel only along the collaboration edges the engine chose
      if (this.t - this.lastTransfer > 0.9 && Math.random() < 0.7) {
        this.lastTransfer = this.t;
        const e = this.plan.edges[Math.floor(Math.random() * this.plan.edges.length)];
        this.transfers.push({ a: this.agents[e[0]], b: this.agents[e[1]], t0: this.t, dur: 1.2 });
      }
    } else if (pname === 'Listening') {
      // copper energy gently flows inward as Atlas absorbs the instruction
      if (this.t - this.lastTransfer > 0.5 && Math.random() < 0.6) {
        this.lastTransfer = this.t;
        this.transfers.push({ inward: true, ang: Math.random() * Math.PI * 2, t0: this.t, dur: 1.0 });
      }
    }
    this.transfers = this.transfers.filter(tr => this.t - tr.t0 < tr.dur);
    for (const tr of this.transfers) {
      const k = (this.t - tr.t0) / tr.dur;
      if (tr.inward) { this.drawInflow(ctx, tr.ang, k, sf.alpha); }
      else {
        this.drawTransfer(ctx, tr.a, tr.b, k, sf.alpha);
        if (!tr._ack && k > 0.9) { tr._ack = true; tr.b.ack = 1; }   // recipient acknowledges
      }
    }

    // ---- Atlas reaches out to each specialist it selects ----
    this.reaches = this.reaches.filter(r => this.t - r.t0 < r.dur);
    for (const r of this.reaches) this.drawReach(ctx, r.b, (this.t - r.t0) / r.dur, sf.alpha);

    // ---- Disagreement thread between two specialists ----
    if (this.tension) {
      const te = this.clock - this.tension.t0;
      const at = this.tension.resolved
        ? Math.max(0, 1 - (te - this.tension.dur * 0.55) / (this.tension.dur * 0.45))
        : 1;
      this.drawTension(ctx, this.tension.a, this.tension.b, at, sf.alpha);
    }

    // ---- Atlas intervenes: a single calming wave (never a loading ring) ----
    this.calmPulses = this.calmPulses.filter(p => this.t - p.t0 < p.dur);
    for (const p of this.calmPulses) {
      const k = (this.t - p.t0) / p.dur;
      const rr = this.R * (0.1 + 0.95 * k);
      ctx.strokeStyle = `rgba(200,138,75,${(1 - k) * 0.22 * sf.alpha})`;
      ctx.lineWidth = 1.4 * (1 - k) + 0.4;
      ctx.beginPath(); ctx.arc(this.cx, this.cy, rr, 0, Math.PI * 2); ctx.stroke();
    }

    // ---- Validation bloom: a warm swell of successful completion ----
    if (this.bloomK != null) {
      const bp = Math.sin(this.bloomK * Math.PI);
      const rr = this.R * (0.25 + 0.7 * this.bloomK);
      const bg = ctx.createRadialGradient(this.cx, this.cy, rr * 0.55, this.cx, this.cy, rr);
      bg.addColorStop(0, 'rgba(226,168,116,0)');
      bg.addColorStop(0.72, `rgba(220,154,106,${0.12 * bp * sf.alpha})`);
      bg.addColorStop(1, 'rgba(184,115,51,0)');
      ctx.fillStyle = bg;
      ctx.beginPath(); ctx.arc(this.cx, this.cy, rr, 0, Math.PI * 2); ctx.fill();
    }

    // ---- Atlas core ----
    this.drawCore(ctx, sf);

    ctx.globalCompositeOperation = 'source-over';

    // sync overlay labels + captions
    this.syncOverlay(sf);
  }

  drawCore(ctx, sf) {
    const cs = sf.coreScale;
    const pulse = 1 + 0.05 * Math.sin(this.t * 1.4);
    const glowR = this.R * 0.34 * cs * pulse * this.energyAlpha;
    // soft volumetric copper glow — Atlas is the gravitational center of the frame
    const g = ctx.createRadialGradient(this.cx, this.cy, 0, this.cx, this.cy, glowR);
    g.addColorStop(0, `rgba(220,154,106,${0.62 * sf.alpha})`);
    g.addColorStop(0.32, `rgba(184,115,51,${0.24 * sf.alpha})`);
    g.addColorStop(1, 'rgba(120,74,40,0)');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(this.cx, this.cy, glowR, 0, Math.PI * 2); ctx.fill();

    if (sf.ember > 0.02) {
      // deep-sleep ember — a lone copper glow when the organization rests
      const er = this.R * (0.045 + 0.02 * Math.sin(this.t * 1.2));
      const e = ctx.createRadialGradient(this.cx, this.cy, 0, this.cx, this.cy, er);
      e.addColorStop(0, `rgba(220,152,104,${0.9 * sf.ember})`);
      e.addColorStop(1, 'rgba(184,115,51,0)');
      ctx.fillStyle = e;
      ctx.beginPath(); ctx.arc(this.cx, this.cy, er, 0, Math.PI * 2); ctx.fill();
    }

    // flowing matter — Atlas is millions of copper motes bound by invisible gravity.
    // Layered incommensurate turbulence + breathing/condense/fracture so the
    // geometry is never identical between frames; it feels physical, not looped.
    const T = this.t;
    const breathe = 0.94 + 0.08 * Math.sin(T * 0.31 + 0.6);      // slow inhale/exhale
    const condense = 0.74 + 0.26 * (0.5 + 0.5 * Math.sin(T * 0.21));  // draw in / release
    const react = this.energyAlpha;                              // reacts to spoken word
    for (const p of this.core) {
      // differential rotation: inner matter spins faster → organic shear
      p.th += (0.05 + (1 - p.rn) * 0.14) * p.spin * 0.02 * sf.speed;
      const th = p.th;
      // angular displacement field — three non-harmonic octaves that never re-align
      const disp = this.R * 0.052 * (
          Math.sin(th * 3 + T * 0.71 + p.ph) +
          0.6 * Math.sin(th * 5 - T * 0.53) +
          0.4 * Math.sin(th * 8 + T * 0.31)
        );
      // fracture: brief outward bursts sweeping through particle groups
      const fr = Math.pow(Math.max(0, Math.sin(T * 0.45 + p.grp)), 7) * this.R * 0.11;
      const rad = (p.r0 * condense + disp * (0.35 + p.rn) + fr) * cs * breathe * (0.9 + 0.1 * react);
      const x = this.cx + Math.cos(th) * rad;
      const y = this.cy + Math.sin(th) * rad * 0.96;
      const tw = 0.5 + 0.5 * Math.sin(T * 1.7 + p.ph);
      const a = sf.alpha * react * (0.34 + 0.56 * tw) * (0.45 + 0.55 * (1 - p.rn));
      // hotter (whiter) toward the gravitational center, copper at the edges
      const hot = 1 - p.rn;
      const r = 210 + 36 * hot, g = 158 + 40 * hot, b = 110 + 60 * hot;
      ctx.fillStyle = `rgba(${r|0},${g|0},${b|0},${Math.max(a, 0)})`;
      const s = p.size * cs;
      ctx.fillRect(x - s * 0.5, y - s * 0.5, s, s);
    }
    // dense hot center
    const c = ctx.createRadialGradient(this.cx, this.cy, 0, this.cx, this.cy, this.R * 0.08 * cs);
    c.addColorStop(0, `rgba(246,228,208,${0.7 * sf.alpha * this.energyAlpha})`);
    c.addColorStop(0.5, `rgba(226,168,116,${0.28 * sf.alpha * this.energyAlpha})`);
    c.addColorStop(1, 'rgba(200,138,75,0)');
    ctx.fillStyle = c;
    ctx.beginPath(); ctx.arc(this.cx, this.cy, this.R * 0.08 * cs, 0, Math.PI * 2); ctx.fill();
  }

  drawPhenomenon(ctx, a, pos, bright, on, scale = 1) {
    // `scale` lifts the specialist Atlas has delegated to. Applied to the radius
    // only — position is untouched, so the orbital layout never moves.
    const R = this.R * (on ? 0.11 : 0.075) * scale;
    const type = a.phenom;
    ctx.save();
    ctx.translate(pos.x, pos.y);
    const b = Math.max(bright, 0);
    const copper = (al) => `rgba(200,138,75,${al * b})`;
    const warm = (al) => `rgba(226,190,150,${al * b})`;
    if (type === 'ribbon') {
      // flowing ribbon
      ctx.strokeStyle = copper(0.8); ctx.lineWidth = on ? 2 : 1.3;
      ctx.beginPath();
      for (let i = 0; i <= 40; i++) {
        const u = i / 40, ang = u * Math.PI * 3 + this.t * 1.2;
        const rr = R * (0.3 + u * 0.9);
        const x = Math.cos(ang) * rr, y = Math.sin(ang) * rr * 0.5;
        i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }
      ctx.stroke();
    } else if (type === 'aperture') {
      // aperture blades
      const blades = 6;
      for (let i = 0; i < blades; i++) {
        const ang = (i / blades) * Math.PI * 2 + this.t * 0.5;
        const op = R * (0.6 + 0.3 * Math.sin(this.t * 1.4));
        ctx.strokeStyle = copper(0.7); ctx.lineWidth = on ? 1.8 : 1.1;
        ctx.beginPath();
        ctx.moveTo(Math.cos(ang) * R * 0.25, Math.sin(ang) * R * 0.25);
        ctx.lineTo(Math.cos(ang + 0.5) * op, Math.sin(ang + 0.5) * op);
        ctx.stroke();
      }
    } else if (type === 'rings') {
      // concentric pulse rings
      for (let i = 0; i < 4; i++) {
        const ph = (this.t * 0.6 + i * 0.25) % 1;
        ctx.strokeStyle = copper(0.7 * (1 - ph));
        ctx.lineWidth = 1.2;
        ctx.beginPath(); ctx.arc(0, 0, R * ph * 1.4, 0, Math.PI * 2); ctx.stroke();
      }
    } else if (type === 'shards') {
      // fragmenting shards
      for (let i = 0; i < 5; i++) {
        const ang = (i / 5) * Math.PI * 2 + this.t * 0.3;
        const d = R * (0.5 + 0.35 * Math.sin(this.t * 1.6 + i));
        ctx.fillStyle = warm(0.8);
        const x = Math.cos(ang) * d, y = Math.sin(ang) * d;
        ctx.fillRect(x - 1.6, y - 1.6, 3.2, 3.2);
      }
    } else if (type === 'vortex') {
      // turbulent vortex
      ctx.strokeStyle = copper(0.6); ctx.lineWidth = on ? 1.6 : 1;
      for (let s = 0; s < 3; s++) {
        ctx.beginPath();
        for (let i = 0; i <= 30; i++) {
          const u = i / 30, ang = u * Math.PI * 4 + this.t * 2 + s * 2;
          const rr = R * u;
          const x = Math.cos(ang) * rr, y = Math.sin(ang) * rr;
          i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.stroke();
      }
    } else { // arc — Creative
      // sweeping copper gradient arc field
      for (let i = 0; i < 22; i++) {
        const ang = (i / 22) * Math.PI * 2;
        const rr = R * (0.7 + 0.3 * Math.sin(this.t * 1.5 + ang * 2));
        const x = Math.cos(ang) * rr, y = Math.sin(ang) * rr;
        const al = 0.4 + 0.5 * Math.sin(this.t + ang * 3);
        ctx.fillStyle = warm(al);
        ctx.beginPath(); ctx.arc(x, y, 1.6, 0, Math.PI * 2); ctx.fill();
      }
    }
    // agent nucleus
    const ng = ctx.createRadialGradient(0, 0, 0, 0, 0, R * 0.4);
    ng.addColorStop(0, warm(0.95)); ng.addColorStop(1, copper(0));
    ctx.fillStyle = ng;
    ctx.beginPath(); ctx.arc(0, 0, R * 0.4, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  drawTransfer(ctx, a, b, k, alpha) {
    if (!a._x || !b._x) return;
    const mx = (a._x + b._x) / 2, my = (a._y + b._y) / 2;
    // bow the control point toward Atlas center
    const cxp = mx + (this.cx - mx) * 0.4, cyp = my + (this.cy - my) * 0.4;
    const t = k;
    const bx = (1-t)*(1-t)*a._x + 2*(1-t)*t*cxp + t*t*b._x;
    const by = (1-t)*(1-t)*a._y + 2*(1-t)*t*cyp + t*t*b._y;
    const fade = Math.sin(k * Math.PI); // in-out
    // faint arc
    ctx.strokeStyle = `rgba(184,115,51,${0.16 * fade * alpha})`;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(a._x, a._y); ctx.quadraticCurveTo(cxp, cyp, b._x, b._y);
    ctx.stroke();
    // travelling copper spark
    const g = ctx.createRadialGradient(bx, by, 0, bx, by, 7);
    g.addColorStop(0, `rgba(226,190,150,${0.95 * fade * alpha})`);
    g.addColorStop(1, 'rgba(184,115,51,0)');
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(bx, by, 7, 0, Math.PI * 2); ctx.fill();
  }

  syncOverlay(sf) {
    const engagedAny = this._engagedAny;
    const layer = this.refs.agentLayer;
    if (layer) {
      const nodes = layer.querySelectorAll('[data-idx]');
      nodes.forEach(node => {
        const i = +node.getAttribute('data-idx');
        const a = this.agents[i]; if (!a || a._x == null) return;
        // Label prominence follows the same emphasis rule as the phenomena: the
        // lead's name reads clearly, engaged collaborators sit below it, and at
        // rest every label recedes so the resting interface is quiet.
        // Names stay readable at rest — a first-time viewer should recognise a
        // named executive team within a second of opening the app. While work
        // runs, collaborators dim but never disappear; only the lead lifts.
        const isLead = this._choreoActive ? (this._activeSpecialist === i) : (this.primaryT === i);
        const base = engagedAny ? (0.34 + 0.56 * a.act) : 0.46;
        const op = Math.max(isLead ? Math.min(1, base + 0.24) : base,
                            0.4 + 0.55 * a.hoverAmt);
        const ang = a.angDeg * Math.PI / 180;
        let lx = a._x + Math.cos(ang) * (this.R * 0.16);
        let ly = a._y + Math.sin(ang) * (this.R * 0.16);
        lx = Math.max(84, Math.min(this.w - 84, lx));
        ly = Math.max(108, Math.min(this.h - 40, ly));
        node.style.transform = `translate(${lx}px, ${ly}px)`;
        node.style.opacity = op;
        const stEl = this.refs['wState' + i], barEl = this.refs['wBar' + i];
        if (stEl || barEl) {
          const pct = a.confNow != null ? Math.max(0, Math.min(100, Math.round(a.confNow))) : Math.round(a.act * 100);
          if (stEl) { stEl.textContent = a.state === 'idle' ? '' : a.state; stEl.style.opacity = a.state === 'idle' ? 0 : 0.85; }
          if (barEl) barEl.style.width = (a.state === 'idle' ? 0 : pct) + '%';
        }
      });
    }
    const cap = this.refs.atlasCaption;
    if (cap) cap.style.opacity = this.PHASES[this.phaseIdx].name === 'Sleep' ? 0.42 : 0;
    const dot = this.refs.healthDot;
    if (dot) {
      const e = this.energyAlpha;
      dot.style.boxShadow = `0 0 ${(6 + 8 * e).toFixed(1)}px 1px rgba(184,115,51,${(0.4 + 0.5 * e).toFixed(2)})`;
    }
  }

  renderVals() {
    const R = (this.refs = this.refs || {});
    const ref = (k) => (el) => { R[k] = el; };
    const agents = this.agents.map((a, i) => ({
      idx: i, name: a.name, role: a.role,
      onSelect: (e) => { if (e && e.stopPropagation) e.stopPropagation(); this.ensureVoice(); this.pinSpecialist(i); },
      onHover: () => { this.hovered = i; },
      onLeave: () => { if (this.hovered === i) this.hovered = null; },
    }));
    return {
      agents,
      debugOpen: this.debugOpen,
      debugSnapshot: this.debugOpen ? {
        executives: this.engine.getExecutives(),
        timeline: this.engine.getTimeline(),
        history: this.debugLog.slice(-24).reverse(),
        connection: getConnectionState(),
        queueDepth: this.debugLog.length,
        phase: this.PHASES[this.phaseIdx].name,
      } : null,
      missionTitle: this.props.missionTitle || 'Atlas — Live Session',
      canvasRef: ref('canvasRef'),
      agentLayer: ref('agentLayer'),
      atlasCaption: ref('atlasCaption'), capA: ref('capA'), capB: ref('capB'),
      statusWrap: ref('statusWrap'), statusName: ref('statusName'), statusLine: ref('statusLine'),
      healthDot: ref('healthDot'), stateLabelEl: ref('stateLabelEl'),
      panelRef: ref('panelRef'),
      // pName/pRole/pObj/pReason/pConfNum/pConfBar/pOut are gone: Contextual
      // Intelligence, Current Objective, Live Reasoning, Confidence and Output
      // Preview all rendered the same plan object, and Atlas said it aloud too.
      // One lead line plus one real reasoning stream replaces all five.
      pLead: ref('pLead'), pStream: ref('pStream'),
      voiceBar: ref('voiceBar'), voiceSpeaker: ref('voiceSpeaker'), voiceText: ref('voiceText'),
      onStageClick: () => { this.ensureVoice(); if (this.mode === 'specialist') this.exitSpecialist(); else this.interrupt(); },
      // Text-first Mission Brief wiring.
      voiceInputEnabled: VOICE_INPUT_ENABLED,
      missionModalOpen: this.missionModalOpen,
      onOpenMission: () => this.onOpenMission(),
      onMissionCancel: () => this.onMissionCancel(),
      onMissionSubmit: (text) => this.onMissionSubmit(text),
    };
  }
}

// Attach the view (JSX) + prop defaults to the ported logic class.
AtlasLogic.prototype.view = function(rv, setRef){
  return (
    <div style={{position:"fixed",inset:"0",width:"100vw",height:"100vh",overflow:"hidden",background:"radial-gradient(120% 120% at 50% 46%, #0e0b08 0%, #080604 42%, #040302 100%)",fontFamily:"'Hanken Grotesk', sans-serif",color:"#f2efe9",cursor:"default"}}>
    
      <canvas ref={el=>setRef('canvasRef', el)} onClick={rv.onStageClick} style={{position:"absolute",inset:"0",width:"100%",height:"100%",display:"block"}}></canvas>
    
      {/*grain / vignette overlay*/}
      <div style={{position:"absolute",inset:"0",pointerEvents:"none",background:"radial-gradient(150% 150% at 50% 50%, transparent 55%, rgba(0,0,0,.55) 100%)"}}></div>
    
      {/*TOP BAR*/}
      <div style={{position:"absolute",top:"0",left:"0",right:"0",height:"92px",display:"flex",alignItems:"center",justifyContent:"space-between",padding:"0 56px",pointerEvents:"none",zIndex:"5"}}>
        <div style={{display:"flex",alignItems:"baseline",gap:"2px",fontWeight:"700",fontSize:"19px",letterSpacing:"4.5px"}}>
          <span style={{color:"#f2efe9"}}>CINEMA</span><span style={{color:"#b87333"}}>AI</span>
        </div>
        <div style={{display:"flex",flexDirection:"column",alignItems:"center",gap:"5px"}}>
          <span style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"10px",letterSpacing:"3.5px",color:"#6b6660",textTransform:"uppercase"}}>Active Mission</span>
          <span style={{fontSize:"15px",fontWeight:"500",letterSpacing:".3px",color:"#e6e1d8"}}>{rv.missionTitle}</span>
        </div>
        <div style={{display:"flex",alignItems:"center",gap:"12px"}}>
          <span ref={el=>setRef('healthDot', el)} style={{width:"7px",height:"7px",borderRadius:"50%",background:"#b87333",boxShadow:"0 0 10px 1px rgba(184,115,51,.7)"}}></span>
          {/*"SYSTEM NOMINAL" was a constant — it never changed, so it carried no
             information and only competed for attention. The state word stays
             (the health dot beside it is genuinely driven by connection state)
             but fades out at rest: the field animation and Atlas's own voice
             already say what phase we are in.*/}
          <div style={{display:"flex",flexDirection:"column",alignItems:"flex-end",gap:"2px"}}>
            <span ref={el=>setRef('stateLabelEl', el)} style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"11px",letterSpacing:"1px",color:"#cdc7bd",opacity:"0",transition:"opacity .6s ease"}}>Waiting</span>
          </div>
        </div>
      </div>
    
      {/*ATLAS CAPTION (center, under core)*/}
      <div ref={el=>setRef('atlasCaption', el)} style={{position:"absolute",left:"50%",top:"50%",transform:"translate(-50%, 118px)",textAlign:"center",pointerEvents:"none",zIndex:"4",transition:"opacity .8s ease"}}>
        <div ref={el=>setRef('capA', el)} style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"10px",letterSpacing:"5px",color:"#6b6660",textTransform:"uppercase",marginBottom:"8px"}}>Atlas</div>
        <div ref={el=>setRef('capB', el)} style={{fontSize:"15px",fontWeight:"400",letterSpacing:".2px",color:"#a49e94",maxWidth:"340px"}}>Ready when you are.</div>
      </div>
    
      {/*AGENT LABELS OVERLAY*/}
      <div ref={el=>setRef('agentLayer', el)} style={{position:"absolute",inset:"0",zIndex:"3",pointerEvents:"none"}}>
        {rv.agents && rv.agents.map((agent, $index) => (
          <ExecutiveLabel key={agent.idx} agent={agent} setRef={setRef} />
        ))}
      </div>
    
      {/*RIGHT CONTEXTUAL PANEL (driven by the conversation controller)*/}
      <div ref={el=>setRef('panelRef', el)} className="cai-panel-scroll" style={{position:"absolute",top:"128px",right:"56px",maxHeight:"calc(100vh - 216px)",width:"372px",zIndex:"6",display:"flex",flexDirection:"column",gap:"22px",padding:"30px 32px",overflowY:"auto",background:"linear-gradient(180deg, rgba(28,26,23,.72), rgba(14,12,9,.72))",border:"1px solid rgba(184,115,51,.16)",borderRadius:"16px",backdropFilter:"blur(18px)",boxShadow:"0 24px 70px -20px rgba(0,0,0,.7)",opacity:"0",transform:"translateX(22px)",transition:"opacity .7s cubic-bezier(.2,.7,.2,1), transform .7s cubic-bezier(.2,.7,.2,1)",pointerEvents:"none"}}>
        {/*Header. Atlas stays the subject of the sentence — "Atlas · delegating
           to Mercer", never "Mercer" alone — so a specialist working never reads
           as switching to a different AI. Atlas delegates, specialists execute,
           Atlas returns.*/}
        <div>
          <div style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"9px",letterSpacing:"4px",color:"#8a5a30",textTransform:"uppercase",marginBottom:"12px"}}>Atlas</div>
          <div ref={el=>setRef('pLead', el)} style={{fontSize:"15px",fontWeight:"400",letterSpacing:"-.1px",color:"#d8d2c8",lineHeight:"1.35"}}></div>
        </div>

        <div style={{height:"1px",background:"linear-gradient(90deg, rgba(184,115,51,.3), transparent)"}}></div>

        {/*The single reasoning stream. Replaces five labelled sections and the
           floating Mission Control panel: Current Objective, Live Reasoning and
           the orchestration read-out all said the same thing in three places.
           Fed by real DecisionTrace events from the backend — the previous
           content cycled three hard-coded sentences per department, identical on
           every turn, under a heading that claimed it was live.*/}
        <div ref={el=>setRef('pStream', el)} style={{display:"flex",flexDirection:"column",gap:"9px"}}></div>
      </div>
    
      {/*HIDDEN DEV MODE — Ctrl+Shift+D. Never visible in production use, purely diagnostic.*/}
      {rv.debugOpen && (
        <div style={{position:"fixed",bottom:"16px",left:"16px",width:"420px",maxHeight:"70vh",overflowY:"auto",zIndex:"9999",background:"rgba(6,5,4,.94)",border:"1px solid rgba(184,115,51,.4)",borderRadius:"10px",padding:"14px 16px",fontFamily:"'IBM Plex Mono', monospace",fontSize:"10.5px",lineHeight:"1.5",color:"#cdc7bd",pointerEvents:"auto"}}>
          <div style={{color:"#e2be96",letterSpacing:"2px",marginBottom:"8px"}}>DEBUG — phase: {rv.debugSnapshot ? rv.debugSnapshot.phase : ''} · sse: {rv.debugSnapshot ? rv.debugSnapshot.connection : ''} · queue: {rv.debugSnapshot ? rv.debugSnapshot.queueDepth : 0}</div>
          <div style={{color:"#8a5a30",marginBottom:"4px"}}>EXECUTIVES</div>
          {rv.debugSnapshot && rv.debugSnapshot.executives.map(e => (
            <div key={e.id} style={{display:"flex",justifyContent:"space-between",gap:"8px"}}>
              <span>{e.name} ({e.owner})</span><span>{e.state}{e.active ? ' •' : ''}</span>
            </div>
          ))}
          <div style={{color:"#8a5a30",margin:"8px 0 4px"}}>TIMELINE</div>
          {rv.debugSnapshot && rv.debugSnapshot.timeline.map(s => (
            <div key={s.id} style={{display:"flex",justifyContent:"space-between",gap:"8px"}}>
              <span>{s.label}</span><span>{s.status}</span>
            </div>
          ))}
          <div style={{color:"#8a5a30",margin:"8px 0 4px"}}>EVENTS (latest first, latency ms)</div>
          {rv.debugSnapshot && rv.debugSnapshot.history.map((h, hi) => (
            <div key={hi} style={{display:"flex",justifyContent:"space-between",gap:"8px",opacity:".85"}}>
              <span>{h.type}</span><span>{Date.now() - h.ts}</span>
            </div>
          ))}
        </div>
      )}

      {/*ACTIVE SPECIALIST STATUS — fades in only while a specialist works.
         The name + role, then the cycling human status line, in CinemaAI's type.*/}
      <div ref={el=>setRef('statusWrap', el)} style={{position:"absolute",left:"50%",top:"22%",transform:"translateX(-50%)",textAlign:"center",pointerEvents:"none",zIndex:"5",opacity:"0",transition:"opacity .6s ease"}}>
        <div ref={el=>setRef('statusName', el)} style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"10px",letterSpacing:"3px",color:"#c98a4b",textTransform:"uppercase",marginBottom:"7px"}}></div>
        <div ref={el=>setRef('statusLine', el)} style={{fontSize:"15px",fontWeight:"400",letterSpacing:".3px",color:"#cdc7bd"}}></div>
      </div>

      {/*CONVERSATION CONSOLE (bottom center) — Atlas's spoken reply is mirrored
         here as text (voiceText). The bar + speaker label are driven by
         updateVoiceDOM during a turn. In the text-first experience the rest
         state shows the "Talk to Atlas" trigger instead of a listening prompt.*/}
      <div style={{position:"absolute",bottom:"44px",left:"50%",transform:"translateX(-50%)",width:"720px",display:"flex",flexDirection:"column",alignItems:"center",gap:"15px",pointerEvents:"none",zIndex:"5"}}>
        <div ref={el=>setRef('voiceBar', el)} style={{width:"220px",height:"2px",borderRadius:"2px",background:"linear-gradient(90deg, transparent, #b87333, transparent)",animation:"cai-breathe 3.4s ease-in-out infinite",transformOrigin:"center",transition:"opacity .6s ease"}}></div>
        <div ref={el=>setRef('voiceSpeaker', el)} style={{fontFamily:"'IBM Plex Mono', monospace",fontSize:"10px",letterSpacing:"5px",color:"#6b6660",textTransform:"uppercase",minHeight:"12px",transition:"opacity .5s ease"}}>{rv.voiceInputEnabled ? 'Speak naturally to Atlas' : ''}</div>
        <div ref={el=>setRef('voiceText', el)} style={{fontSize:"19px",fontWeight:"400",letterSpacing:".2px",color:"#e9e4da",textAlign:"center",lineHeight:"1.4",maxWidth:"680px",minHeight:"27px",textWrap:"balance",transition:"opacity .4s ease"}}></div>
        {!rv.voiceInputEnabled && (
          <div className="cai-talk-halo" style={{pointerEvents:"auto",marginTop:"10px",position:"relative",display:"inline-flex"}}>
            <button
              onClick={rv.onOpenMission}
              className="cai-talk-btn"
              style={{position:"relative",fontFamily:"'IBM Plex Mono', monospace",fontSize:"11px",letterSpacing:"3px",textTransform:"uppercase",fontWeight:"600",color:"#1a1310",border:"none",borderRadius:"14px",padding:"15px 34px",cursor:"pointer"}}
            >
              <span className="cai-talk-dot" />
              Talk to Atlas
            </button>
          </div>
        )}
      </div>

      {/*MISSION BRIEF MODAL — the text-first input surface. Its submitted text
         enters the exact same runtime (endOfTurn) that speech used to feed.*/}
      <MissionBriefModal
        open={rv.missionModalOpen}
        onSubmit={rv.onMissionSubmit}
        onCancel={rv.onMissionCancel}
      />

    </div>
  );
};

export default function AtlasOS(props){
  const merged = {
    autoplay: props.autoplay !== undefined ? props.autoplay : true,
    pace: props.pace !== undefined ? props.pace : 1,
    missionTitle: props.missionTitle || 'Atlas — Live Session',
  };
  return <AtlasLogic {...merged} />;
}
