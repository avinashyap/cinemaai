// CinemaAI — Persistent filesystem memory (server-side; the ONLY place that touches disk).
// Interface-first: everything below is exposed as `MemoryManager`. A future swap to
// SQLite/Postgres/cloud sync means rewriting THIS file only — server/index.js and the
// browser client never see the storage details.
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';

const ROOT = path.join(process.cwd(), 'CinemaAI');
const DIRS = {
  conversations: path.join(ROOT, 'Memory', 'Conversations'),
  knowledge: path.join(ROOT, 'Memory', 'Knowledge'),
  facts: path.join(ROOT, 'Memory', 'Facts'),
  projects: path.join(ROOT, 'Memory', 'Projects'),
  index: path.join(ROOT, 'Memory', 'Index'),
  logs: path.join(ROOT, 'Logs'),
  config: path.join(ROOT, 'Config'),
};
const INDEX_FILE = path.join(DIRS.index, 'index.json');
const FACTS_FILE = path.join(DIRS.facts, 'facts.json');

function ensureDirs() {
  for (const d of Object.values(DIRS)) fs.mkdirSync(d, { recursive: true });
  if (!fs.existsSync(INDEX_FILE)) fs.writeFileSync(INDEX_FILE, '[]');
  if (!fs.existsSync(FACTS_FILE)) fs.writeFileSync(FACTS_FILE, '[]');
}
ensureDirs();

function ts() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}_${pad(d.getHours())}-${pad(d.getMinutes())}-${pad(d.getSeconds())}`;
}

// ---- Lightweight local "semantic" retrieval ----
// NOTE (honest scope flag): a real embeddings/vector DB (sqlite-vec, LanceDB, Chroma) needs
// a new dependency this environment doesn't have installed. This is a TF-weighted lexical
// scorer behind the exact same search() interface — swapping in true vector embeddings later
// means replacing `score()` and `loadIndex()`'s internals only; every caller is unaffected.
function tokenize(s) {
  return String(s || '').toLowerCase().match(/[a-z0-9']+/g) || [];
}
function score(queryTerms, entryTerms) {
  if (!entryTerms.length) return 0;
  const set = new Set(entryTerms);
  let hits = 0;
  for (const t of queryTerms) if (set.has(t)) hits++;
  return hits / Math.sqrt(entryTerms.length);   // TF-ish, length-normalized overlap
}

async function loadIndex() {
  try { return JSON.parse(await fsp.readFile(INDEX_FILE, 'utf8')); } catch (_) { return []; }
}
async function saveIndex(idx) {
  await fsp.writeFile(INDEX_FILE, JSON.stringify(idx.slice(-10000)));   // hard ceiling, still fast at 10k
}

// Extractive fallback summarizer — first + most keyword-dense sentence. Callers may later
// swap this for an LLM-generated summary without changing the stored record shape.
function summarize(userText, atlasText) {
  const s = String(atlasText || userText || '').split(/(?<=[.!?])\s+/).slice(0, 2).join(' ');
  return s.slice(0, 240);
}

const MemoryManager = {
  paths: DIRS,

  // ---- Conversations: one timestamped JSON file per turn, plus an index row ----
  async saveConversation({ sessionId, userText, atlasText, executives = [], project = null, tags = [] }) {
    const now = new Date();
    const year = String(now.getFullYear());
    const dir = path.join(DIRS.conversations, year);
    await fsp.mkdir(dir, { recursive: true });
    const file = path.join(dir, `${ts()}.json`);
    const summary = summarize(userText, atlasText);
    const record = {
      sessionId, timestamp: now.toISOString(), userText, atlasText, executives, project,
      tags: tags.length ? tags : executives, summary,
    };
    await fsp.writeFile(file, JSON.stringify(record, null, 2));

    const idx = await loadIndex();
    idx.push({
      file: path.relative(ROOT, file), ts: now.getTime(), sessionId, project,
      executives, tags: record.tags, summary,
      terms: tokenize(`${userText} ${atlasText} ${summary}`),
    });
    await saveIndex(idx);
    return { file: record ? path.relative(ROOT, file) : null, summary };
  },

  // ---- Retrieval: memory-first, runs before every LLM call ----
  // filters: { project, executive, from (ms), to (ms), limit, tokenBudget }
  async search(query, filters = {}) {
    const idx = await loadIndex();
    const qTerms = tokenize(query);
    const limit = filters.limit || 5;
    const tokenBudget = filters.tokenBudget || 600;   // rough char budget per result, keeps prompts small
    let candidates = idx;
    if (filters.project) candidates = candidates.filter(e => e.project === filters.project);
    if (filters.executive) candidates = candidates.filter(e => (e.executives || []).indexOf(filters.executive) >= 0);
    if (filters.from) candidates = candidates.filter(e => e.ts >= filters.from);
    if (filters.to) candidates = candidates.filter(e => e.ts <= filters.to);
    const ranked = candidates
      .map(e => ({ e, s: score(qTerms, e.terms) + (qTerms.length ? 0 : 0.001 * e.ts / Date.now()) }))
      .filter(r => qTerms.length === 0 || r.s > 0)
      .sort((a, b) => b.s - a.s || b.e.ts - a.e.ts)
      .slice(0, limit)
      .map(r => ({ ...r.e, summary: (r.e.summary || '').slice(0, tokenBudget) }));
    return ranked;
  },

  // ---- Facts: stable long-term user preferences ----
  async addFact(text, tags = []) {
    const facts = JSON.parse(await fsp.readFile(FACTS_FILE, 'utf8').catch(() => '[]'));
    facts.push({ id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, text, tags, ts: Date.now() });
    await fsp.writeFile(FACTS_FILE, JSON.stringify(facts, null, 2));
    return facts[facts.length - 1];
  },
  async listFacts() {
    try { return JSON.parse(await fsp.readFile(FACTS_FILE, 'utf8')); } catch (_) { return []; }
  },

  // ---- Projects: append-only decision/history log per project ----
  async saveProjectEvent(project, event) {
    const file = path.join(DIRS.projects, `${project}.json`);
    let log = [];
    try { log = JSON.parse(await fsp.readFile(file, 'utf8')); } catch (_) {}
    log.push({ ...event, ts: Date.now() });
    await fsp.writeFile(file, JSON.stringify(log, null, 2));
  },
  async getProjectHistory(project) {
    const file = path.join(DIRS.projects, `${project}.json`);
    try { return JSON.parse(await fsp.readFile(file, 'utf8')); } catch (_) { return []; }
  },
};

export default MemoryManager;
