// CinemaAI — Mission Brief Modal
//
// The premium, text-first entry point that replaces live voice input. The user
// types a brief; on submit the text flows into the EXACT same Atlas runtime that
// speech transcription used to feed (AtlasOS.endOfTurn). Nothing downstream —
// orchestration, agents, research, streaming, or Atlas's spoken reply — changes.
//
// Self-contained: CinemaAI branding, glassmorphism, copper accents, fade + scale
// motion, mobile responsive. Rendered by AtlasOS's view; controlled via props.
import React, { useEffect, useRef, useState } from 'react';

const MONO = "'IBM Plex Mono', monospace";
const COPPER = '#c98a4b';
const COPPER_DIM = '#8a5a30';

const PLACEHOLDER = `Create a cinematic product launch for my AI startup.
Research Revolut and build a campaign.
Help me create a brand strategy for my SaaS.
Generate a luxury commercial concept.`;

export default function MissionBriefModal({ open, onSubmit, onCancel }) {
  const [text, setText] = useState('');
  const [closing, setClosing] = useState(false);
  const areaRef = useRef(null);

  // Autofocus the textarea whenever the modal opens, on the next frame so the
  // entrance transition has begun (focusing a still-hidden element is a no-op).
  useEffect(() => {
    if (!open) return;
    setClosing(false);
    setText('');
    const t = setTimeout(() => { if (areaRef.current) areaRef.current.focus(); }, 60);
    return () => clearTimeout(t);
  }, [open]);

  // Escape closes, mirroring the Cancel button.
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => { if (e.key === 'Escape') close(onCancel); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const close = (after) => {
    setClosing(true);
    setTimeout(() => { setClosing(false); if (after) after(); }, 240);
  };

  const submit = () => {
    const clean = text.trim();
    if (!clean) { if (areaRef.current) areaRef.current.focus(); return; }
    // Close first (spec: "Immediately close the modal"), then hand off.
    close(() => onSubmit && onSubmit(clean));
  };

  // Enter submits; Shift+Enter inserts a newline.
  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
  };

  if (!open) return null;

  const anim = closing ? 'cai-mb-out' : 'cai-mb-in';

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Mission Brief"
      onClick={(e) => { if (e.target === e.currentTarget) close(onCancel); }}
      style={{
        position: 'fixed', inset: 0, zIndex: 80,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: '24px',
        background: 'radial-gradient(1200px 800px at 50% -10%, rgba(30,22,14,.5), rgba(4,3,2,.82))',
        backdropFilter: 'blur(12px)', WebkitBackdropFilter: 'blur(12px)',
        opacity: closing ? 0 : 1,
        transition: 'opacity .24s cubic-bezier(.2,.7,.2,1)',
      }}
    >
      <style>{`
        @keyframes cai-mb-in-kf { from { opacity: 0; transform: translateY(10px) scale(.965); } to { opacity: 1; transform: translateY(0) scale(1); } }
        @keyframes cai-mb-out-kf { from { opacity: 1; transform: translateY(0) scale(1); } to { opacity: 0; transform: translateY(6px) scale(.975); } }
        @keyframes cai-mb-glow { 0%,100% { opacity: .5; } 50% { opacity: .9; } }
        .cai-mb-in { animation: cai-mb-in-kf .34s cubic-bezier(.2,.7,.2,1) both; }
        .cai-mb-out { animation: cai-mb-out-kf .22s cubic-bezier(.4,0,.6,1) both; }
        .cai-mb-area::placeholder { color: #6b6660; }
        .cai-mb-area:focus { border-color: rgba(200,138,75,.55); box-shadow: 0 0 0 3px rgba(200,138,75,.10); }
        .cai-mb-primary:hover { background: #d8965a; box-shadow: 0 10px 30px -8px rgba(200,138,75,.5); }
        .cai-mb-secondary:hover { border-color: rgba(200,138,75,.5); color: #cdc7bd; }
      `}</style>

      <div
        className={anim}
        style={{
          position: 'relative',
          width: 'min(680px, 100%)',
          padding: '40px 40px 32px',
          borderRadius: '24px',
          background: 'linear-gradient(180deg, rgba(30,27,23,.86), rgba(15,12,9,.9))',
          border: '1px solid rgba(200,138,75,.22)',
          boxShadow: '0 40px 120px -24px rgba(0,0,0,.85), inset 0 1px 0 rgba(255,255,255,.04)',
          backdropFilter: 'blur(24px)', WebkitBackdropFilter: 'blur(24px)',
        }}
      >
        {/* subtle animated glow along the top edge */}
        <div style={{
          position: 'absolute', top: 0, left: '10%', right: '10%', height: '1px',
          background: `linear-gradient(90deg, transparent, ${COPPER}, transparent)`,
          animation: 'cai-mb-glow 3.6s ease-in-out infinite', pointerEvents: 'none',
        }} />

        {/* header */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '9px', marginBottom: '18px' }}>
          <span style={{ width: '5px', height: '5px', borderRadius: '50%', background: COPPER, boxShadow: `0 0 10px 1px ${COPPER}` }} />
          <span style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3.5px', color: COPPER_DIM, textTransform: 'uppercase' }}>CinemaAI</span>
        </div>

        <h2 style={{ margin: '0 0 8px', fontSize: '30px', fontWeight: 700, letterSpacing: '-.5px', color: '#f4f1eb' }}>
          Mission Brief
        </h2>
        <p style={{ margin: '0 0 22px', fontSize: '14.5px', color: '#a49e94', letterSpacing: '.2px' }}>
          Tell Atlas what you want to create.
        </p>

        <textarea
          ref={areaRef}
          className="cai-mb-area"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          rows={5}
          placeholder={PLACEHOLDER}
          style={{
            width: '100%', boxSizing: 'border-box', resize: 'vertical',
            minHeight: '132px', padding: '18px 20px',
            fontFamily: "'Hanken Grotesk', sans-serif", fontSize: '16px', lineHeight: '1.5',
            color: '#f2efe9', background: 'rgba(0,0,0,.28)',
            border: '1px solid rgba(200,138,75,.22)', borderRadius: '14px',
            outline: 'none', transition: 'border-color .2s ease, box-shadow .2s ease',
          }}
        />

        {/* actions */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '14px', marginTop: '22px', flexWrap: 'wrap' }}>
          <span style={{ fontFamily: MONO, fontSize: '10px', letterSpacing: '1.5px', color: '#6b6660', textTransform: 'uppercase' }}>
            Enter to launch · Shift + Enter for a new line
          </span>
          <div style={{ display: 'flex', gap: '12px', marginLeft: 'auto' }}>
            <button
              className="cai-mb-secondary"
              onClick={() => close(onCancel)}
              style={{
                fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', textTransform: 'uppercase',
                color: COPPER_DIM, background: 'transparent', border: '1px solid rgba(200,138,75,.3)',
                borderRadius: '10px', padding: '12px 22px', cursor: 'pointer', transition: 'all .2s ease',
              }}
            >
              Cancel
            </button>
            <button
              className="cai-mb-primary"
              onClick={submit}
              style={{
                fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', textTransform: 'uppercase',
                color: '#12100d', background: COPPER, border: 'none',
                borderRadius: '10px', padding: '12px 26px', cursor: 'pointer',
                fontWeight: 600, transition: 'all .2s ease',
              }}
            >
              Launch Mission →
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
