// CinemaAI — shared session id
//
// One stable id per browser tab, generated once and reused for every turn.
// Memory continuity and the Phase 6 agency workflow (which project is
// awaiting approval) are both keyed off this on the backend, so every piece
// of the app that talks to Atlas must send the same id.
let _id = null;

export function getSessionId() {
  if (_id) return _id;
  try {
    _id = window.sessionStorage.getItem('cinemaai_session_id') || null;
  } catch (_) { /* sessionStorage unavailable — fall through */ }
  if (!_id) {
    _id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    try { window.sessionStorage.setItem('cinemaai_session_id', _id); } catch (_) {}
  }
  return _id;
}
