// CinemaAI — Session recording architecture
// Subscribes to the engine's existing event bus (engine.on) — no parallel event system.
// Normalizes every event into a flat, persistable record. Playback is intentionally NOT
// implemented here; this only guarantees the shape future features (replay, "Watch Atlas
// Think", analytics, client review, log export) can be built against without touching
// engine.js again.
export function createSessionRecorder(engine, { sessionId, maxEvents = 5000 } = {}) {
  const id = sessionId || (Date.now().toString(36) + Math.random().toString(36).slice(2, 8));
  const records = [];
  const stageStarts = {};   // stage id -> ts, to derive duration on completion
  let sink = null;          // optional external persistence hook, e.g. POST to a log store

  function normalize(evt) {
    const p = evt.payload || {};
    const stage = p.stage || null;
    let duration = null;
    if (evt.type === 'task_started' && stage) stageStarts[stage] = evt.ts;
    if (evt.type === 'task_completed' && stage && stageStarts[stage] != null) {
      duration = evt.ts - stageStarts[stage];
      delete stageStarts[stage];
    }
    return {
      sessionId: id,
      timestamp: evt.ts,
      eventType: evt.type,
      executiveId: p.id || (p.name ? p.name.toLowerCase() : null),
      executiveName: p.name || null,
      executiveRole: p.role || null,
      executiveState: p.state || null,
      currentTask: p.currentTask || null,
      progress: p.progress != null ? p.progress : null,
      confidence: p.confidence != null ? p.confidence : null,
      priority: p.priority != null ? p.priority : null,
      duration,
      missionStage: stage,
      raw: p,
    };
  }

  const unsubscribe = engine.on((evt) => {
    const rec = normalize(evt);
    records.push(rec);
    if (records.length > maxEvents) records.shift();
    if (sink) { try { sink(rec); } catch (_) {} }
  });

  return {
    sessionId: id,
    getRecording: () => records.slice(),
    exportJSON: () => JSON.stringify({ sessionId: id, events: records }, null, 2),
    setSink: (fn) => { sink = fn; },   // e.g. wire to a future POST /api/sessions/:id/events
    clear: () => { records.length = 0; },
    stop: () => unsubscribe(),
  };
}
