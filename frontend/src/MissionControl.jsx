// CinemaAI — Mission Control panel
//
// A floating, additive read-out of Atlas's real orchestration. It renders
// ONLY events published by the backend (see backend/src/cinemaai/atlas/
// narration.py) — there is no timer, no simulated progress, no artificial
// delay, and no line that isn't a report of something that already happened.
//
// Deliberately self-contained: mounted as a sibling of <AtlasOS/> in main.jsx
// so it can be added and removed without touching a single existing component.
// It shares the app's design language (IBM Plex Mono labels, copper accents,
// near-black ground) but defines its own scoped styles and imports nothing
// from the existing UI.
//
// Lifetime is governed by real events, not a clock: it opens on
// atlas_received and closes once the response is genuinely under way
// (atlas_responding) or the turn is finished (atlas_complete). If Atlas plans
// in 2ms, the panel is visible for 2ms plus the fade — that is the truth, and
// padding it out would be exactly the fake progress we refuse to ship.
import React, { useEffect, useRef, useState } from 'react';
import { subscribeOrchestrationEvents } from './orchestration/bridge.js';

// Event types Atlas publishes. Anything else on the bus (the browser engine's
// own timeline/agent events) is ignored here.
const ATLAS_EVENTS = new Set([
  'atlas_received',
  'atlas_knowledge_consulted',
  'atlas_specialists_selected',
  'atlas_memory_searched',
  'atlas_memory_hit',
  'atlas_plan_ready',
  'atlas_model_called',
  'atlas_responding',
  'atlas_complete',
]);

// Events that mean the panel's job is done. The response is streaming into the
// existing UI at this point, so Mission Control gets out of the way.
const TERMINAL = new Set(['atlas_responding', 'atlas_complete']);

// How long the fade-out lasts. This is a CSS transition on an element that has
// already stopped being useful — it is not a delay applied to any work.
const FADE_MS = 420;

// A completed turn stays readable for a moment so a fast, memory-answered turn
// doesn't vanish before it can be read. This delays only the panel's removal,
// never Atlas, never the response, never a token.
const LINGER_MS = 900;

const MONO = "'IBM Plex Mono', monospace";

export default function MissionControl() {
  const [steps, setSteps] = useState([]);
  const [visible, setVisible] = useState(false);
  const [closing, setClosing] = useState(false);
  // Which execution mode this turn is running in. Reasoning and execution both
  // warrant the panel; conversation never reaches here at all.
  const [mode, setMode] = useState('reasoning');
  const timers = useRef([]);
  // The turn currently being displayed. Events carry a turnId, and anything
  // from a different turn is ignored: with two turns in flight the lines would
  // otherwise interleave into a sequence that reads as nonsense even though
  // every individual line is true.
  const turnRef = useRef(null);

  const clearTimers = () => {
    timers.current.forEach(clearTimeout);
    timers.current = [];
  };

  useEffect(() => {
    const unsubscribe = subscribeOrchestrationEvents((evt) => {
      if (!evt || !ATLAS_EVENTS.has(evt.type)) return;
      const line = evt.payload && evt.payload.line;
      if (!line) return;

      const turnId = (evt.payload && evt.payload.turnId) || null;

      // Conversational turns publish nothing at all — Atlas answers directly
      // with no orchestration behind it, so there is nothing to report and the
      // panel never opens. That is why there is no 'conversation' case here.
      if (evt.type === 'atlas_received') {
        setMode((evt.payload && evt.payload.mode) || 'reasoning');
        // New turn: reset rather than append, so the panel always shows the
        // request in flight and never a mix of two.
        clearTimers();
        turnRef.current = turnId;
        setSteps([{ type: evt.type, line, ts: evt.ts }]);
        setClosing(false);
        setVisible(true);
        return;
      }

      // Belongs to a different turn (or arrived before we saw its start).
      if (turnId && turnRef.current && turnId !== turnRef.current) return;

      setSteps((prev) => (prev.length ? [...prev, { type: evt.type, line, ts: evt.ts }] : prev));

      if (TERMINAL.has(evt.type)) {
        timers.current.push(setTimeout(() => setClosing(true), LINGER_MS));
        timers.current.push(setTimeout(() => {
          setVisible(false);
          setSteps([]);
        }, LINGER_MS + FADE_MS));
      }
    });
    return () => { clearTimers(); unsubscribe && unsubscribe(); };
  }, []);

  if (!visible) return null;

  return (
    <div
      aria-live="polite"
      style={{
        position: 'fixed',
        left: '28px',
        bottom: '28px',
        zIndex: 40,
        width: '312px',
        maxWidth: 'calc(100vw - 56px)',
        padding: '14px 16px 13px',
        borderRadius: '3px',
        border: '1px solid rgba(200,138,75,.16)',
        background: 'rgba(9,7,6,.82)',
        backdropFilter: 'blur(14px)',
        WebkitBackdropFilter: 'blur(14px)',
        boxShadow: '0 18px 48px rgba(0,0,0,.55)',
        opacity: closing ? 0 : 1,
        transform: closing ? 'translateY(6px)' : 'translateY(0)',
        transition: `opacity ${FADE_MS}ms ease, transform ${FADE_MS}ms ease`,
        pointerEvents: 'none',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '7px', marginBottom: '11px' }}>
        <span
          style={{
            width: '4px', height: '4px', borderRadius: '50%',
            background: '#c98a4b', flexShrink: 0,
          }}
          className="cai-mc-pulse"
        />
        <span style={{
          fontFamily: MONO, fontSize: '9px', letterSpacing: '3px',
          color: '#6b6660', textTransform: 'uppercase',
        }}>
          Mission Control
        </span>
        {/* The mode Atlas selected for this turn. Execution is called out in
            copper because it means the full specialist team is engaged. */}
        <span style={{
          fontFamily: MONO, fontSize: '8px', letterSpacing: '2px',
          color: mode === 'execution' ? '#c98a4b' : '#5c5751',
          textTransform: 'uppercase', marginLeft: 'auto',
        }}>
          {mode}
        </span>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '7px' }}>
        {steps.map((step, i) => {
          const isLatest = i === steps.length - 1;
          return (
            <div
              key={`${step.ts}-${i}`}
              className="cai-mc-line"
              style={{
                display: 'flex', alignItems: 'flex-start', gap: '8px',
                // Earlier steps recede so the eye lands on what just happened.
                opacity: isLatest ? 1 : 0.42,
                transition: 'opacity .3s ease',
              }}
            >
              <span style={{
                fontFamily: MONO, fontSize: '9px', lineHeight: '15px',
                color: '#c98a4b', flexShrink: 0,
              }}>
                ✓
              </span>
              <span style={{
                fontSize: '11.5px', lineHeight: '15px', letterSpacing: '.2px',
                color: isLatest ? '#e6e1d8' : '#9c968c',
              }}>
                {step.line}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
