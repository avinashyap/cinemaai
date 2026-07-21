// CinemaAI — Specialist roster (single source of truth)
// Both the view (AtlasOS.jsx ring) and the orchestration engine (engine.js) import
// THIS module. Index = ring agent index; OWNER_IDX maps a department name back to
// that index. Keeping one definition means the visual ring and the engine's
// selection logic can never silently drift apart.
//
// Three independent concepts, never merged:
//   name   — executive identity (who they are)
//   role   — organisational responsibility within CinemaAI
//   skill  — the permanently-assigned specialist knowledge base (see uploads/Skills/)
//   owner  — the internal department key the engine uses for routing (Selection/
//            Retrieval/Affinity in engine.js); stable even if role copy changes.
export const SPECIALISTS = [
  { name: 'Mercer', role: 'Strategy Director',            owner: 'Strategy',       skill: 'Marketing Strategy & Positioning',        phenom: 'ribbon',   angDeg: 232 },
  { name: 'Ines',   role: 'Premium Digital Marketing Director', owner: 'Marketing', skill: 'Premium Digital Marketing Director',      phenom: 'aperture', angDeg: 168 },
  { name: 'Vale',   role: 'Agency CEO & Client Success',   owner: 'Client Success', skill: 'Agency CEO and Client',                   phenom: 'rings',    angDeg: 304 },
  { name: 'Koto',   role: 'AI Production Supervisor',      owner: 'Production',    skill: 'AI PRODUCTION SUPERVISOR',                phenom: 'shards',   angDeg: 36  },
  { name: 'Orion',  role: 'Enterprise Sales & Business Development', owner: 'Sales', skill: 'Enterprise Sales & Business Development', phenom: 'vortex',   angDeg: 0   },
  { name: 'Nova',   role: 'Executive Creative Director',   owner: 'Creative',       skill: 'Executive Creative Director',             phenom: 'arc',      angDeg: 144 },
];

// Derived, not hand-maintained — adding/removing a specialist above never requires
// touching this map. Index is purely "position in the roster array".
export const OWNER_IDX = Object.fromEntries(SPECIALISTS.map((s, i) => [s.owner, i]));

export default SPECIALISTS;
