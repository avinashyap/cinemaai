// CinemaAI — Deliverable Presentation
//
// The end of the value arc: when Atlas produces a real creative deliverable, it
// appears here as a presentation-ready document in CinemaAI's visual language —
// not plain markdown. Sections fill in live as each specialist finishes, so the
// user watches the work assemble.
//
// Additive and self-contained: mounted as a sibling of <AtlasOS/> in main.jsx,
// subscribes to the orchestration bus on its own, and touches no existing
// component. Atlas remains the narrator — the header credits him as director and
// every section is attributed to the specialist who produced it, but the user is
// always watching one project led by Atlas.
import React, { useEffect, useRef, useState } from 'react';
import { subscribeOrchestrationEvents } from './orchestration/bridge.js';

const MONO = "'IBM Plex Mono', monospace";
const COPPER = '#c98a4b';
const COPPER_DIM = '#8a5a30';
const INK = '#e6e1d8';
const INK_SOFT = '#b4aea4';

// Render the section body beautifully — never as raw markdown. Models emit
// headings ("## "), bold ("**x**"), bullets ("- "), and numbered lists; all of
// them are converted to styled elements so the deliverable reads as a designed
// document, not a text file. `sectionTitle` lets us drop a redundant leading
// heading that just repeats the section's own title.
function inline(text) {
  // Split on **bold** spans and render them; strip any stray markdown emphasis.
  const parts = String(text).split(/(\*\*[^*]+\*\*)/g);
  return parts.map((p, i) => {
    const m = p.match(/^\*\*([^*]+)\*\*$/);
    if (m) return <strong key={i} style={{ color: INK, fontWeight: 600 }}>{m[1]}</strong>;
    return <React.Fragment key={i}>{p.replace(/\*\*/g, '')}</React.Fragment>;
  });
}

function Body({ text, sectionTitle }) {
  const blocks = [];
  let bullets = null;
  const flushBullets = () => { if (bullets) { blocks.push({ type: 'ul', items: bullets }); bullets = null; } };
  const norm = (s) => s.replace(/[*_#]/g, '').trim().toLowerCase();

  const lines = String(text || '').split('\n');
  let first = true;
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) { flushBullets(); continue; }

    const heading = line.match(/^#{1,4}\s+(.*)/);
    if (heading) {
      flushBullets();
      // Skip a leading heading that just repeats the section title.
      if (first && sectionTitle && norm(heading[1]) === norm(sectionTitle)) { first = false; continue; }
      blocks.push({ type: 'h', text: heading[1] });
      first = false;
      continue;
    }
    const bullet = line.match(/^([-*•]|\d+\.)\s+(.*)/);
    if (bullet) { (bullets = bullets || []).push(bullet[2]); first = false; continue; }
    flushBullets();
    blocks.push({ type: 'p', text: line });
    first = false;
  }
  flushBullets();

  return (
    <>
      {blocks.map((b, i) => {
        if (b.type === 'ul') return (
          <ul key={i} style={{ margin: '0 0 14px', padding: 0, listStyle: 'none' }}>
            {b.items.map((it, j) => (
              <li key={j} style={{ position: 'relative', paddingLeft: '16px', marginBottom: '8px', fontSize: '14px', lineHeight: '1.6', color: INK_SOFT, letterSpacing: '.1px' }}>
                <span style={{ position: 'absolute', left: 0, top: '1px', color: COPPER }}>·</span>
                {inline(it)}
              </li>
            ))}
          </ul>
        );
        if (b.type === 'h') return (
          <div key={i} style={{ fontFamily: MONO, fontSize: '10px', letterSpacing: '2px', color: COPPER_DIM, textTransform: 'uppercase', margin: '18px 0 10px' }}>{inline(b.text)}</div>
        );
        return <p key={i} style={{ margin: '0 0 12px', fontSize: '14.5px', lineHeight: '1.65', color: INK_SOFT, letterSpacing: '.1px' }}>{inline(b.text)}</p>;
      })}
    </>
  );
}

export default function DeliverablePresentation() {
  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState(false);
  const [doc, setDoc] = useState(null);        // { title, subtitle, brief, sections: [] }
  const [sections, setSections] = useState([]); // filled progressively
  const [summary, setSummary] = useState('');
  const [ready, setReady] = useState(false);
  const turnRef = useRef(null);

  useEffect(() => {
    const unsubscribe = subscribeOrchestrationEvents((evt) => {
      if (!evt || !evt.type || !String(evt.type).startsWith('atlas_deliverable')) return;
      const p = evt.payload || {};
      const turnId = p.turnId || null;

      if (evt.type === 'atlas_deliverable_started') {
        turnRef.current = turnId;
        setDoc({ title: p.title, subtitle: p.subtitle, brief: p.brief });
        // Seed the section shells so they appear as "in progress" placeholders.
        setSections((p.sections || []).map((s) => ({ ...s, body: '', done: false })));
        setSummary('');
        setReady(false);
        setClosing(false);
        setOpen(true);
        return;
      }
      if (turnId && turnRef.current && turnId !== turnRef.current) return;

      if (evt.type === 'atlas_deliverable_section') {
        setSections((prev) => prev.map((s) => s.id === p.id
          ? { ...s, body: p.body, fallback: p.fallback, done: true } : s));
      } else if (evt.type === 'atlas_deliverable_complete') {
        setSummary(p.summary || '');
        setReady(true);
      }
    });
    return () => unsubscribe && unsubscribe();
  }, []);

  const dismiss = () => {
    setClosing(true);
    setTimeout(() => { setOpen(false); setDoc(null); setSections([]); setSummary(''); setReady(false); }, 480);
  };

  if (!open || !doc) return null;

  return (
    <div
      style={{
        position: 'fixed', inset: 0, zIndex: 60,
        display: 'flex', justifyContent: 'center',
        overflowY: 'auto',
        background: 'radial-gradient(1200px 800px at 50% -10%, rgba(30,22,14,.55), rgba(5,4,3,.86))',
        backdropFilter: 'blur(10px)', WebkitBackdropFilter: 'blur(10px)',
        opacity: closing ? 0 : 1,
        transition: 'opacity .48s cubic-bezier(.2,.7,.2,1)',
      }}
      onClick={(e) => { if (e.target === e.currentTarget) dismiss(); }}
    >
      <div
        className="cai-deliverable-in"
        style={{
          width: 'min(880px, 92vw)', margin: '64px 0 96px',
          padding: '52px 60px 60px',
          background: 'linear-gradient(180deg, rgba(24,21,18,.92), rgba(12,10,8,.94))',
          border: '1px solid rgba(200,138,75,.18)', borderRadius: '18px',
          boxShadow: '0 40px 120px -30px rgba(0,0,0,.8)',
        }}
      >
        {/* Header — the project, and Atlas as director */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '9px', marginBottom: '22px' }}>
          <span style={{ width: '5px', height: '5px', borderRadius: '50%', background: COPPER, boxShadow: `0 0 10px 1px ${COPPER}` }} />
          <span style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3.5px', color: COPPER_DIM, textTransform: 'uppercase' }}>
            CinemaAI Deliverable
          </span>
          <span style={{ marginLeft: 'auto', fontFamily: MONO, fontSize: '9px', letterSpacing: '2px', color: '#5c5751', textTransform: 'uppercase' }}>
            {ready ? 'Presented' : 'In production'}
          </span>
        </div>

        <h1 style={{ margin: '0 0 8px', fontSize: '34px', fontWeight: 700, letterSpacing: '-.6px', lineHeight: '1.1', color: '#f4f1eb' }}>
          {doc.title}
        </h1>
        <div style={{ fontSize: '13px', color: INK_SOFT, letterSpacing: '.3px', marginBottom: '34px' }}>
          {doc.subtitle}
        </div>

        {/* Sections — each attributed to the specialist who produced it */}
        {sections.map((s) => (
          <section key={s.id} style={{ marginBottom: '34px', opacity: s.done ? 1 : 0.5, transition: 'opacity .5s ease' }}>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: '10px', marginBottom: '12px', paddingBottom: '9px', borderBottom: '1px solid rgba(200,138,75,.14)' }}>
              <span style={{ fontSize: '17px', fontWeight: 600, letterSpacing: '-.2px', color: INK }}>{s.title}</span>
              <span style={{ marginLeft: 'auto', fontFamily: MONO, fontSize: '9px', letterSpacing: '2px', color: COPPER_DIM, textTransform: 'uppercase', whiteSpace: 'nowrap' }}>
                {s.owner} · {s.role}
              </span>
            </div>
            {s.done ? <Body text={s.body} sectionTitle={s.title} /> : (
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontFamily: MONO, fontSize: '11px', letterSpacing: '1.5px', color: COPPER_DIM, textTransform: 'uppercase' }}>
                <span className="cai-deliverable-pulse" style={{ width: '4px', height: '4px', borderRadius: '50%', background: COPPER }} />
                {s.owner} is working
              </div>
            )}
          </section>
        ))}

        {/* Atlas's closing — the director's word over the finished piece */}
        {ready && summary && (
          <div className="cai-deliverable-in" style={{ marginTop: '10px', padding: '22px 24px', borderRadius: '12px', background: 'rgba(200,138,75,.06)', border: '1px solid rgba(200,138,75,.16)' }}>
            <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '10px' }}>Atlas</div>
            <p style={{ margin: 0, fontSize: '15px', lineHeight: '1.6', color: INK, letterSpacing: '.1px', fontStyle: 'italic' }}>{summary}</p>
          </div>
        )}

        {ready && (
          <div style={{ marginTop: '30px', textAlign: 'center' }}>
            <button
              onClick={dismiss}
              style={{ fontFamily: MONO, fontSize: '10px', letterSpacing: '2.5px', textTransform: 'uppercase', color: COPPER_DIM, background: 'transparent', border: '1px solid rgba(200,138,75,.3)', borderRadius: '7px', padding: '10px 22px', cursor: 'pointer', pointerEvents: 'auto' }}
            >
              Close
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
