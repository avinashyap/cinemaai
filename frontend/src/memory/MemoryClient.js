// CinemaAI — Persistent memory client (browser side)
// Thin fetch wrapper over the backend's filesystem MemoryManager (server/memory/store.js).
// This — not localStorage — is the primary durable memory store. Same swappable-interface
// principle: AtlasOS/engine only ever call these three functions; the backend can swap its
// storage engine freely with zero change here.
async function post(path, body) {
  try {
    const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    return res.ok ? res.json() : null;
  } catch (_) { return null; }
}
async function get(path) {
  try {
    const res = await fetch(path);
    return res.ok ? res.json() : null;
  } catch (_) { return null; }
}

export const MemoryClient = {
  // Retrieval-before-LLM: called at the start of every turn, in parallel with delegation.
  async search(query, filters = {}) {
    const qs = new URLSearchParams({ q: query, ...filters }).toString();
    const out = await get(`/api/memory/search?${qs}`);
    return (out && out.results) || [];
  },
  // Fire-and-forget save after a turn completes — never blocks the response.
  save(record) { post('/api/memory/save', record); },
  addFact(text, tags) { post('/api/memory/facts', { text, tags }); },
  async listFacts() { const out = await get('/api/memory/facts'); return (out && out.facts) || []; },
};

export default MemoryClient;
