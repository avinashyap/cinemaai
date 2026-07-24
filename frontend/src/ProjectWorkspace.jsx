// CinemaAI — Project Workspace (Phase 6)
//
// The product transition: from "watching Atlas think" to a Creative Operating
// System. The galaxy stays the living background; this workspace is the
// foreground for actual creative work — a single persistent panel that guides
// the user through six stages, one always active, each replacing the last:
//
//   Strategy → Concept → Approval → Production → Quality Review → Final Deliverable
//
// The user should never wonder "what is Atlas doing" — the stage stepper at
// the top always answers "what stage is my project in." Approve / Request
// Changes gates Production exactly as before; nothing about the backend
// orchestration changes here, only how it's presented.
//
// Subscribes to the same orchestration bus every other surface already uses.
// atlas_specialist_active tells us which stage is IN PROGRESS (no project
// payload yet); atlas_project_awaiting_approval and atlas_project_delivered
// carry the real project data once a stage completes.
import React, { useEffect, useRef, useState } from 'react';
import { subscribeOrchestrationEvents } from './orchestration/bridge.js';
import { getSessionId } from './session.js';
import { MONO, COPPER, COPPER_DIM, INK, INK_SOFT, Body } from './DeliverablePresentation.jsx';
import { rankVoice } from './voice/AtlasVoice.js';

const STAGES = [
  { id: 'strategy', label: 'Strategy' },
  { id: 'concept', label: 'Concept' },
  { id: 'approval', label: 'Approval' },
  { id: 'production', label: 'Production' },
  { id: 'quality_review', label: 'Quality Review' },
  { id: 'final', label: 'Final Deliverable' },
];
const STAGE_INDEX = Object.fromEntries(STAGES.map((s, i) => [s.id, i]));

// Which UI stage a specialist's work belongs to.
const DOMAIN_STAGE = {
  Strategy: 'strategy', Marketing: 'strategy',
  Creative: 'concept',
  Production: 'production',
  'Client Success': 'quality_review',
};

// Same voice Atlas uses everywhere else (AtlasVoice.rankVoice) — this used to
// construct a bare utterance with no voice assigned, so it silently fell back
// to the browser/OS default voice (male on Windows) instead of Atlas's own.
let _cachedVoice = null;
function _pickVoice() {
  if (_cachedVoice) return _cachedVoice;
  const voices = window.speechSynthesis.getVoices();
  if (!voices || !voices.length) return null;
  let stored = null;
  try { stored = localStorage.getItem('atlas_voice_name_v2'); } catch (_) {}
  const match = stored && voices.find((v) => v.name === stored);
  _cachedVoice = match || rankVoice(voices, 'en-US');
  return _cachedVoice;
}

function speak(text) {
  if (!text || typeof window === 'undefined' || !window.speechSynthesis) return;
  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    const voice = _pickVoice();
    if (voice) utterance.voice = voice;
    window.speechSynthesis.speak(utterance);
  } catch (_) { /* best-effort narration only */ }
}

// Downloads the deliverable PDF for the current session directly — no server
// round-trip needed beyond the fetch itself; the browser handles the save.
async function downloadDeliverablePdf() {
  const res = await fetch('/api/project/deliverable/pdf', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sessionId: getSessionId() }),
  });
  if (!res.ok) throw new Error(`PDF download failed (${res.status})`);
  const blob = await res.blob();
  const disposition = res.headers.get('content-disposition') || '';
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : 'CinemaAI-Deliverable.pdf';
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}

// Emails the same PDF. Returns { sent, reason } — a `false` sent is a normal,
// expected outcome (e.g. no SMTP configured), never thrown as an error.
async function emailDeliverablePdf(email) {
  const res = await fetch('/api/project/deliverable/email', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sessionId: getSessionId(), email }),
  });
  return res.json();
}

async function sendProjectAction(action, feedback) {
  const res = await fetch('/api/atlas/turn', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      utterance: feedback || '',
      sessionId: getSessionId(),
      projectAction: action,
    }),
  });
  if (!res.ok || !res.body) throw new Error(`Atlas project action failed (${res.status})`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '', full = '';
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const line = chunk.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const evt = JSON.parse(line.slice(5).trim());
      if (evt.done) { full = evt.full || full; return full; }
    }
  }
  return full;
}

// ---------------------------------------------------------------- stepper

function StageStepper({ currentId }) {
  const currentIdx = STAGE_INDEX[currentId] ?? -1;
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '0', marginBottom: '38px', flexWrap: 'wrap' }}>
      {STAGES.map((s, i) => {
        const done = i < currentIdx;
        const active = i === currentIdx;
        const color = done || active ? COPPER : '#5c5751';
        return (
          <React.Fragment key={s.id}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{
                width: active ? '8px' : '6px', height: active ? '8px' : '6px', borderRadius: '50%',
                background: done ? COPPER : active ? COPPER : 'rgba(255,255,255,.16)',
                boxShadow: active ? `0 0 0 4px rgba(200,138,75,.16), 0 0 12px 1px ${COPPER}` : 'none',
                transition: 'all .4s cubic-bezier(.2,.7,.2,1)', flexShrink: 0,
              }} />
              <span style={{
                fontFamily: MONO, fontSize: '10px', letterSpacing: '2px', textTransform: 'uppercase',
                color, fontWeight: active ? 700 : 400,
                whiteSpace: 'nowrap', transition: 'color .4s ease',
              }}>
                {s.label}
              </span>
            </div>
            {i < STAGES.length - 1 && (
              <div style={{
                width: '20px', height: '1px', margin: '0 10px',
                background: done ? COPPER : 'rgba(255,255,255,.1)',
                transition: 'background .4s ease',
              }} />
            )}
          </React.Fragment>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------ in-progress

function InProgressCard({ owner, role, statuses }) {
  const [statusIdx, setStatusIdx] = useState(0);
  useEffect(() => {
    if (!statuses || statuses.length < 2) return;
    const t = setInterval(() => setStatusIdx((i) => (i + 1) % statuses.length), 2200);
    return () => clearInterval(t);
  }, [statuses]);
  const line = (statuses && statuses[statusIdx]) || 'Working';
  return (
    <div style={{ padding: '64px 20px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '18px', textAlign: 'center' }}>
      <div style={{ position: 'relative', width: '54px', height: '54px' }}>
        <span className="cai-workspace-pulse-ring" style={{ position: 'absolute', inset: 0, borderRadius: '50%', border: `1px solid ${COPPER}` }} />
        <span style={{ position: 'absolute', inset: '18px', borderRadius: '50%', background: COPPER, boxShadow: `0 0 24px 4px rgba(200,138,75,.5)` }} />
      </div>
      <div style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2.5px', color: COPPER, textTransform: 'uppercase' }}>
        {owner}{role ? ` · ${role}` : ''}
      </div>
      <div key={statusIdx} className="cai-workspace-fade" style={{ fontSize: '15px', color: INK_SOFT, letterSpacing: '.2px', maxWidth: '380px' }}>
        {line}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ fields

function Field({ label, children }) {
  if (!children || (Array.isArray(children) && !children.length)) return null;
  return (
    <div style={{ marginBottom: '18px' }}>
      <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '2.5px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '6px' }}>{label}</div>
      {Array.isArray(children) ? (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
          {children.map((c, i) => (
            <span key={i} style={{ fontSize: '12px', color: INK_SOFT, border: '1px solid rgba(200,138,75,.22)', borderRadius: '20px', padding: '4px 12px' }}>{c}</span>
          ))}
        </div>
      ) : (
        <p style={{ margin: 0, fontSize: '14.5px', lineHeight: '1.65', color: INK_SOFT }}>{children}</p>
      )}
    </div>
  );
}

function ShotCard({ shot }) {
  return (
    <div style={{ marginBottom: '22px', padding: '18px 20px', borderRadius: '12px', background: 'rgba(255,255,255,.02)', border: '1px solid rgba(200,138,75,.12)' }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: '10px', marginBottom: '10px' }}>
        <span style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', color: COPPER }}>SCENE {shot.number}</span>
        <span style={{ fontSize: '13px', color: INK_SOFT }}>{shot.purpose}</span>
      </div>
      <p style={{ margin: '0 0 12px', fontSize: '14px', lineHeight: '1.6', color: INK }}>{shot.description}</p>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: '8px', marginBottom: '14px', fontSize: '11.5px', color: INK_SOFT }}>
        <div><b style={{ color: COPPER_DIM }}>Angle</b> {shot.cameraAngle || '—'}</div>
        <div><b style={{ color: COPPER_DIM }}>Lens</b> {shot.lens || '—'}</div>
        <div><b style={{ color: COPPER_DIM }}>Movement</b> {shot.movement || '—'}</div>
        <div><b style={{ color: COPPER_DIM }}>Lighting</b> {shot.lighting || '—'}</div>
        <div><b style={{ color: COPPER_DIM }}>Transition</b> {shot.transition || '—'}</div>
      </div>
      {shot.performanceNotes && <p style={{ margin: '0 0 12px', fontSize: '12.5px', fontStyle: 'italic', color: INK_SOFT }}>{shot.performanceNotes}</p>}
      <div style={{ marginBottom: '10px' }}>
        <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '2px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '4px' }}>Image Prompt</div>
        <p style={{ margin: 0, fontSize: '12.5px', lineHeight: '1.5', color: INK_SOFT, fontFamily: MONO }}>{shot.imagePrompt}</p>
      </div>
      <div>
        <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '2px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '4px' }}>Video Prompt</div>
        <p style={{ margin: 0, fontSize: '12.5px', lineHeight: '1.5', color: INK_SOFT, fontFamily: MONO }}>{shot.videoPrompt}</p>
      </div>
    </div>
  );
}

// -------------------------------------------------------------------- panel

export default function ProjectWorkspace() {
  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState(false);
  const [uiStage, setUiStage] = useState('strategy');
  const [project, setProject] = useState(null);       // full project.to_dict(), once known
  const [inProgress, setInProgress] = useState(null); // { owner, role, statuses } — live specialist
  const [busy, setBusy] = useState(false);
  const [askingFeedback, setAskingFeedback] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [reply, setReply] = useState('');
  const feedbackRef = useRef(null);

  // Deliverable PDF: download is always available once the package exists;
  // email is opt-in — the user types an address and we either send it or
  // tell them plainly why not (e.g. no SMTP configured on this server).
  const [pdfBusy, setPdfBusy] = useState(false);
  const [pdfError, setPdfError] = useState('');
  const [showEmailField, setShowEmailField] = useState(false);
  const [email, setEmail] = useState('');
  const [emailStatus, setEmailStatus] = useState(null); // { sent, reason } | null
  const [emailBusy, setEmailBusy] = useState(false);
  const emailRef = useRef(null);

  useEffect(() => {
    const unsubscribe = subscribeOrchestrationEvents((evt) => {
      if (!evt) return;

      if (evt.type === 'atlas_specialist_active') {
        const p = evt.payload || {};
        const stage = DOMAIN_STAGE[p.domain];
        if (!stage) return;
        setOpen(true); setClosing(false);
        setUiStage(stage);
        setInProgress({ owner: p.owner, role: p.role, statuses: p.statuses || [] });
        return;
      }
      if (evt.type === 'atlas_returning') {
        setInProgress(null);
        return;
      }
      if (evt.type === 'atlas_project_awaiting_approval') {
        const p = evt.payload && evt.payload.project;
        if (!p) return;
        setProject(p);
        setInProgress(null);
        setUiStage('approval');
        setAskingFeedback(false); setFeedback(''); setReply('');
        setOpen(true); setClosing(false);
        return;
      }
      if (evt.type === 'atlas_project_delivered') {
        const p = evt.payload && evt.payload.project;
        if (!p) return;
        setProject(p);
        setInProgress(null);
        setUiStage('final');
        setOpen(true); setClosing(false);
        return;
      }
    });
    return () => unsubscribe && unsubscribe();
  }, []);

  useEffect(() => {
    if (askingFeedback && feedbackRef.current) feedbackRef.current.focus();
  }, [askingFeedback]);

  useEffect(() => {
    if (showEmailField && emailRef.current) emailRef.current.focus();
  }, [showEmailField]);

  const dismiss = () => {
    setClosing(true);
    setTimeout(() => {
      setOpen(false); setProject(null); setInProgress(null);
      setReply(''); setAskingFeedback(false); setUiStage('strategy');
      setPdfBusy(false); setPdfError(''); setShowEmailField(false);
      setEmail(''); setEmailStatus(null); setEmailBusy(false);
    }, 420);
  };

  const downloadPdf = async () => {
    if (pdfBusy) return;
    setPdfBusy(true); setPdfError('');
    try {
      await downloadDeliverablePdf();
    } catch (e) {
      setPdfError("Couldn't generate the PDF — try again in a moment.");
    } finally { setPdfBusy(false); }
  };

  const sendEmail = async (e) => {
    e.preventDefault();
    if (emailBusy || !email.trim()) return;
    setEmailBusy(true); setEmailStatus(null);
    try {
      const result = await emailDeliverablePdf(email.trim());
      setEmailStatus(result);
    } catch (e) {
      setEmailStatus({ sent: false, reason: "Couldn't reach the server — try again in a moment." });
    } finally { setEmailBusy(false); }
  };

  const approve = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const text = await sendProjectAction('approve');
      setReply(text); speak(text);
    } catch (e) {
      setReply("I couldn't reach the backend to approve this — try again in a moment.");
    } finally { setBusy(false); }
  };

  const requestChanges = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const text = await sendProjectAction('request_changes');
      setReply(text); speak(text);
      setAskingFeedback(true);
    } catch (e) {
      setReply("I couldn't reach the backend to request changes — try again in a moment.");
    } finally { setBusy(false); }
  };

  const submitFeedback = async (e) => {
    e.preventDefault();
    if (busy || !feedback.trim()) return;
    setBusy(true);
    try {
      const text = await sendProjectAction(null, feedback.trim());
      setReply(text); speak(text);
      setAskingFeedback(false); setFeedback('');
    } catch (_) {
      setReply("I couldn't reach the backend with that feedback — try again.");
    } finally { setBusy(false); }
  };

  if (!open) return null;

  const concept = (project && project.concept) || {};
  const production = project && project.production;
  const inApprovalGate = uiStage === 'approval' && !!project;
  const isLiveStage = !project || (uiStage !== 'approval' && uiStage !== 'final');

  return (
    <div
      style={{
        position: 'fixed', inset: 0, zIndex: 60,
        display: 'flex', justifyContent: 'center', alignItems: 'flex-start',
        overflowY: 'auto', padding: '48px 24px 80px',
        // Lighter than a modal scrim — the galaxy keeps breathing behind the
        // workspace instead of being blacked out. This is a foreground panel
        // over a living background, not a dialog interrupting it.
        background: 'radial-gradient(1400px 900px at 50% -10%, rgba(20,15,10,.28), rgba(4,3,2,.52))',
        backdropFilter: 'blur(6px)', WebkitBackdropFilter: 'blur(6px)',
        opacity: closing ? 0 : 1,
        transform: closing ? 'scale(.985)' : 'scale(1)',
        transition: 'opacity .42s cubic-bezier(.2,.7,.2,1), transform .42s cubic-bezier(.2,.7,.2,1)',
        pointerEvents: 'none',
      }}
    >
      <style>{`
        @keyframes cai-workspace-ring { 0% { transform: scale(.85); opacity: .9; } 100% { transform: scale(1.6); opacity: 0; } }
        .cai-workspace-pulse-ring { animation: cai-workspace-ring 2.2s cubic-bezier(.2,.7,.2,1) infinite; }
        @keyframes cai-workspace-fade-kf { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
        .cai-workspace-fade { animation: cai-workspace-fade-kf .5s ease both; }
        @keyframes cai-workspace-in-kf { from { opacity: 0; transform: translateY(14px) scale(.98); } to { opacity: 1; transform: translateY(0) scale(1); } }
        .cai-workspace-in { animation: cai-workspace-in-kf .5s cubic-bezier(.2,.7,.2,1) both; }
      `}</style>

      <div
        className="cai-workspace-in"
        style={{
          width: 'min(760px, 100%)', margin: '0 auto',
          padding: '48px 52px 52px',
          background: 'linear-gradient(180deg, rgba(22,19,16,.90), rgba(11,9,7,.94))',
          border: '1px solid rgba(200,138,75,.16)', borderRadius: '22px',
          boxShadow: '0 50px 140px -30px rgba(0,0,0,.75)',
          backdropFilter: 'blur(28px)', WebkitBackdropFilter: 'blur(28px)',
          pointerEvents: 'auto',
        }}
      >
        {/* header */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '9px', marginBottom: '14px' }}>
          <span style={{ width: '5px', height: '5px', borderRadius: '50%', background: COPPER, boxShadow: `0 0 10px 1px ${COPPER}` }} />
          <span style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3.5px', color: COPPER_DIM, textTransform: 'uppercase' }}>
            Project Workspace
          </span>
        </div>

        <StageStepper currentId={uiStage} />

        {project ? (
          <>
            <h1 style={{ margin: '0 0 6px', fontSize: '30px', fontWeight: 700, letterSpacing: '-.5px', lineHeight: '1.1', color: '#f4f1eb' }}>
              {project.title}
            </h1>
            <div style={{ fontSize: '13px', color: INK_SOFT, letterSpacing: '.3px', marginBottom: '30px' }}>
              {project.subtitle}
            </div>
          </>
        ) : (
          <div style={{ fontSize: '13px', color: INK_SOFT, letterSpacing: '.3px', marginBottom: '10px' }}>
            Atlas has assembled the team and work is underway.
          </div>
        )}

        {/* live in-progress stages: strategy / concept (pre-approval) / production / quality review */}
        {isLiveStage && inProgress && (
          <InProgressCard owner={inProgress.owner} role={inProgress.role} statuses={inProgress.statuses} />
        )}

        {/* APPROVAL: the concept, presented field by field, gated on a decision */}
        {inApprovalGate && (
          <>
            {project.strategy && project.strategy.length > 0 && (
              <section style={{ marginBottom: '30px' }}>
                <div style={{ fontSize: '15px', fontWeight: 600, color: INK, marginBottom: '12px', paddingBottom: '9px', borderBottom: '1px solid rgba(200,138,75,.14)' }}>
                  Creative Strategy
                </div>
                {project.strategy.map((s, i) => (
                  <div key={i} style={{ marginBottom: '16px' }}>
                    <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '2px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '6px' }}>
                      {s.owner} · {s.role}
                    </div>
                    <Body text={s.body} />
                  </div>
                ))}
              </section>
            )}

            <section style={{ marginBottom: '10px' }}>
              <div style={{ fontSize: '15px', fontWeight: 600, color: INK, marginBottom: '12px', paddingBottom: '9px', borderBottom: '1px solid rgba(200,138,75,.14)' }}>
                Creative Concept{concept.revision ? ` · Revision ${concept.revision}` : ''}
              </div>
              <div style={{ fontSize: '20px', fontWeight: 600, color: '#f4f1eb', marginBottom: '14px' }}>{concept.title}</div>
              <Field label="Summary">{concept.summary}</Field>
              <Field label="Story">{concept.story}</Field>
              <Field label="Why It Works">{concept.whyItWorks}</Field>
              <Field label="Audience">{concept.audience}</Field>
              <Field label="Key Message">{concept.keyMessage}</Field>
              <Field label="Emotional Direction">{concept.emotionalDirection}</Field>
              <Field label="Visual Direction">{concept.visualDirection}</Field>
              <Field label="Mood">{concept.mood}</Field>
              <Field label="Palette">{concept.palette}</Field>
              <Field label="References">{concept.references}</Field>
            </section>
          </>
        )}

        {/* FINAL DELIVERABLE: the complete package */}
        {uiStage === 'final' && project && (
          <>
            <section style={{ marginBottom: '30px' }}>
              <div style={{ fontSize: '15px', fontWeight: 600, color: INK, marginBottom: '12px', paddingBottom: '9px', borderBottom: '1px solid rgba(200,138,75,.14)' }}>
                Approved Concept
              </div>
              <div style={{ fontSize: '18px', fontWeight: 600, color: '#f4f1eb', marginBottom: '10px' }}>{concept.title}</div>
              <p style={{ margin: 0, fontSize: '14px', lineHeight: '1.6', color: INK_SOFT }}>{concept.summary}</p>
            </section>

            {production && (
              <section style={{ marginBottom: '30px' }}>
                <div style={{ fontSize: '15px', fontWeight: 600, color: INK, marginBottom: '12px', paddingBottom: '9px', borderBottom: '1px solid rgba(200,138,75,.14)' }}>
                  Storyboard &amp; Shot List
                </div>
                {production.shots.map((shot) => <ShotCard key={shot.number} shot={shot} />)}
                {production.productionNotes && (
                  <div style={{ marginTop: '10px' }}>
                    <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '2.5px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '6px' }}>Production Notes</div>
                    <p style={{ margin: 0, fontSize: '13.5px', lineHeight: '1.6', color: INK_SOFT }}>{production.productionNotes}</p>
                  </div>
                )}
              </section>
            )}

            {project.reviewNotes && (
              <div style={{ marginBottom: '10px', padding: '22px 24px', borderRadius: '12px', background: 'rgba(200,138,75,.06)', border: '1px solid rgba(200,138,75,.16)' }}>
                <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '10px' }}>Vale · Quality Review</div>
                <p style={{ margin: 0, fontSize: '14px', lineHeight: '1.6', color: INK, letterSpacing: '.1px' }}>{project.reviewNotes}</p>
              </div>
            )}
          </>
        )}

        {/* Atlas's spoken reply from an approve/revise action */}
        {reply && (
          <div style={{ margin: '10px 0 24px', padding: '18px 20px', borderRadius: '12px', background: 'rgba(255,255,255,.02)', border: '1px solid rgba(200,138,75,.1)' }}>
            <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '8px' }}>Atlas</div>
            <p style={{ margin: 0, fontSize: '14px', lineHeight: '1.6', color: INK, fontStyle: 'italic' }}>{reply}</p>
          </div>
        )}

        {/* Approve / Request Changes — the only gate before Production begins */}
        {inApprovalGate && !askingFeedback && (
          <div style={{ marginTop: '10px', display: 'flex', gap: '14px', justifyContent: 'center' }}>
            <button
              onClick={approve}
              disabled={busy}
              style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2.5px', textTransform: 'uppercase', color: '#12100d', background: COPPER, border: 'none', borderRadius: '8px', padding: '13px 28px', cursor: busy ? 'default' : 'pointer', opacity: busy ? .6 : 1 }}
            >
              Approve
            </button>
            <button
              onClick={requestChanges}
              disabled={busy}
              style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2.5px', textTransform: 'uppercase', color: COPPER_DIM, background: 'transparent', border: '1px solid rgba(200,138,75,.35)', borderRadius: '8px', padding: '13px 28px', cursor: busy ? 'default' : 'pointer', opacity: busy ? .6 : 1 }}
            >
              Request Changes
            </button>
          </div>
        )}

        {inApprovalGate && askingFeedback && (
          <form onSubmit={submitFeedback} style={{ marginTop: '10px', display: 'flex', gap: '10px' }}>
            <input
              ref={feedbackRef}
              value={feedback}
              onChange={(e) => setFeedback(e.target.value)}
              placeholder="What would you like changed?"
              style={{ flex: 1, fontFamily: MONO, fontSize: '13px', color: INK, background: 'rgba(255,255,255,.03)', border: '1px solid rgba(200,138,75,.25)', borderRadius: '8px', padding: '13px 16px', outline: 'none' }}
            />
            <button
              type="submit"
              disabled={busy || !feedback.trim()}
              style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', textTransform: 'uppercase', color: '#12100d', background: COPPER, border: 'none', borderRadius: '8px', padding: '0 22px', cursor: 'pointer', opacity: (busy || !feedback.trim()) ? .6 : 1 }}
            >
              Send
            </button>
          </form>
        )}

        {/* Receive the full deliverable — strategy, concept, shot list and
           prompts, and the review — as a premium PDF, downloaded directly or
           emailed to an address the user enters. */}
        {uiStage === 'final' && (
          <div style={{ marginTop: '18px', padding: '22px 24px', borderRadius: '14px', background: 'rgba(255,255,255,.02)', border: '1px solid rgba(200,138,75,.14)' }}>
            <div style={{ fontFamily: MONO, fontSize: '9px', letterSpacing: '3px', color: COPPER_DIM, textTransform: 'uppercase', marginBottom: '14px' }}>
              Receive This Deliverable
            </div>
            <div style={{ display: 'flex', gap: '12px', flexWrap: 'wrap' }}>
              <button
                onClick={downloadPdf}
                disabled={pdfBusy}
                style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', textTransform: 'uppercase', color: '#12100d', background: COPPER, border: 'none', borderRadius: '8px', padding: '12px 24px', cursor: pdfBusy ? 'default' : 'pointer', opacity: pdfBusy ? .6 : 1 }}
              >
                {pdfBusy ? 'Preparing…' : 'Download PDF'}
              </button>
              {!showEmailField && (
                <button
                  onClick={() => setShowEmailField(true)}
                  style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', textTransform: 'uppercase', color: COPPER_DIM, background: 'transparent', border: '1px solid rgba(200,138,75,.35)', borderRadius: '8px', padding: '12px 24px', cursor: 'pointer' }}
                >
                  Email Me the PDF
                </button>
              )}
            </div>

            {pdfError && (
              <p style={{ margin: '12px 0 0', fontSize: '12.5px', color: '#d99a56' }}>{pdfError}</p>
            )}

            {showEmailField && (
              <form onSubmit={sendEmail} style={{ marginTop: '16px', display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
                <input
                  ref={emailRef}
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@company.com"
                  style={{ flex: '1 1 220px', fontFamily: MONO, fontSize: '13px', color: INK, background: 'rgba(255,255,255,.03)', border: '1px solid rgba(200,138,75,.25)', borderRadius: '8px', padding: '12px 16px', outline: 'none' }}
                />
                <button
                  type="submit"
                  disabled={emailBusy || !email.trim()}
                  style={{ fontFamily: MONO, fontSize: '11px', letterSpacing: '2px', textTransform: 'uppercase', color: '#12100d', background: COPPER, border: 'none', borderRadius: '8px', padding: '0 22px', cursor: 'pointer', opacity: (emailBusy || !email.trim()) ? .6 : 1 }}
                >
                  {emailBusy ? 'Sending…' : 'Send'}
                </button>
              </form>
            )}

            {emailStatus && (
              <p style={{ margin: '12px 0 0', fontSize: '12.5px', color: emailStatus.sent ? '#8fd99a' : '#d99a56' }}>
                {emailStatus.sent
                  ? `Sent — check ${email} for the PDF.`
                  : emailStatus.reason}
              </p>
            )}
          </div>
        )}

        {uiStage === 'final' && (
          <div style={{ marginTop: '20px', textAlign: 'center' }}>
            <button
              onClick={dismiss}
              style={{ fontFamily: MONO, fontSize: '10px', letterSpacing: '2.5px', textTransform: 'uppercase', color: COPPER_DIM, background: 'transparent', border: '1px solid rgba(200,138,75,.3)', borderRadius: '7px', padding: '10px 22px', cursor: 'pointer' }}
            >
              Close
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
