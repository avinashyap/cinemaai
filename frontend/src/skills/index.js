// CinemaAI — Specialist skill loader
// The six specialist skill files (uploads/Skills/...) are the canonical, permanent
// knowledge base for each executive — copied verbatim into public/skills/ so the
// running app can fetch them; never rewritten, duplicated, or paraphrased here.
// Keyed by the engine's stable department key (specialists.js `owner`), not by name,
// so a future rename of the executive identity never breaks the skill assignment.
export const SKILL_FILES = {
  Strategy:         '/skills/strategy-director.md',
  Marketing:        '/skills/marketing-director.md',
  'Client Success': '/skills/client-success.md',
  Production:       '/skills/production-supervisor.md',
  Sales:            '/skills/sales-director.md',
  Creative:         '/skills/creative-director.md',
};

const cache = new Map();
let preloadPromise = null;

async function fetchSkill(owner) {
  const path = SKILL_FILES[owner];
  if (!path) return '';
  try {
    const res = await fetch(path);
    if (!res.ok) throw new Error(`skill fetch failed: ${path} (${res.status})`);
    return await res.text();
  } catch (e) {
    return '';   // missing skill never blocks orchestration — specialist falls back to its brief
  }
}

// Call once at startup (fire-and-forget is fine — getSkill() falls back gracefully
// before the cache is warm). Idempotent: concurrent/duplicate calls share one fetch pass.
export function preloadSkills() {
  if (preloadPromise) return preloadPromise;
  preloadPromise = Promise.all(Object.keys(SKILL_FILES).map(async (owner) => {
    cache.set(owner, await fetchSkill(owner));
  }));
  return preloadPromise;
}

export function getSkill(owner) { return cache.get(owner) || ''; }
export function skillsReady() { return cache.size >= Object.keys(SKILL_FILES).length; }
