// Dumps engine.js's orchestration plan for a corpus of utterances as JSON.
// Consumed by verify_atlas_parity.py, which runs the same corpus through the
// Python Atlas and diffs the two. This is the ground truth for the migration:
// the JavaScript engine is what currently ships, so it defines correct.
import { createAtlasEngine } from '../frontend/src/engine.js';

const utterances = JSON.parse(process.argv[2] || '[]');
const engine = createAtlasEngine();

const plans = utterances.map((utterance) => {
  // remember:false — this is a measurement, not a real turn, and it must not
  // mutate the engine's in-tab memory between cases.
  const plan = engine.orchestrate(utterance, { remember: false });
  return {
    userText: plan.userText,
    engaged: plan.engaged,
    primary: plan.primary,
    edges: plan.edges,
    domains: plan.domains,
    sources: plan.sources,
    atlas: plan.atlas,
    briefs: Object.fromEntries(
      Object.entries(plan.briefs).map(([k, v]) => [String(k), v]),
    ),
  };
});

process.stdout.write(JSON.stringify(plans));
