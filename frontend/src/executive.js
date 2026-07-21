// CinemaAI — Generic Executive model
// The ring must scale to any number of executives without architectural change.
// specialists.js supplies static identity/config (name, role, owner, phenom, optional
// angDeg/priority); this factory fills in everything runtime/behavioral so AtlasOS.jsx
// never assumes a fixed count of 6, 7, or any other number.
export function createExecutive(cfg, idx, total) {
  const angDeg = cfg.angDeg != null ? cfg.angDeg : Math.round((360 * idx) / Math.max(1, total));
  return {
    // ---- identity / config (from specialists.js) ----
    id: cfg.id || cfg.name.toLowerCase().replace(/\s+/g, '-'),
    name: cfg.name,
    role: cfg.role,
    owner: cfg.owner,
    avatar: cfg.avatar || cfg.phenom || 'default',
    phenom: cfg.phenom || 'arc',
    angDeg,
    priority: cfg.priority != null ? cfg.priority : idx,

    // ---- live state (mutated by AtlasOS's runtime each frame) ----
    state: 'idle',            // idle | listening | thinking | researching | collaborating | speaking | complete
    workload: 0,              // 0-100, live completion estimate
    currentTask: null,        // short human label of what it's doing right now

    // ---- animation state: the physics/visual cluster driving the ring ----
    act: 0, actVel: 0, jitter: 0, ack: 0,
    confNow: null, confTarget: null, confStartAt: 0,
    hoverAmt: 0, seed: idx * 1.7,
    _reached: true, selReadyAt: 0, _helpUntil: 0,

    // ---- per-executive event subscriptions (in addition to the global orchestration bus) ----
    _subs: new Set(),
    on(fn) { this._subs.add(fn); return () => this._subs.delete(fn); },
    emit(evt) { this._subs.forEach((fn) => { try { fn(evt); } catch (_) {} }); },
  };
}
