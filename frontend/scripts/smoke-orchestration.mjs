// CinemaAI — Orchestration smoke test
// Drives engine.transitionPhase() through the full mission sequence and asserts the
// canonical event stream is well-formed. Run with: node scripts/smoke-orchestration.mjs
// Fails loudly (non-zero exit) if a future change breaks phase/event sequencing.
import { createAtlasEngine, EVENT_TYPES } from '../src/engine.js';

function assert(cond, msg) {
  if (!cond) { console.error('✗ FAIL:', msg); process.exitCode = 1; }
  else console.log('✓', msg);
}

const engine = createAtlasEngine();
const seen = [];
engine.on((evt) => seen.push(evt.type));

const plan = engine.orchestrate('Plan the launch campaign for our new cinematic brand film.', { remember: false });

const SEQUENCE = ['Sleep', 'Listening', 'Understanding', 'Collaborating', 'Validation', 'Response', 'Settling'];
for (const phase of SEQUENCE) engine.transitionPhase(phase, plan);

assert(seen.includes(EVENT_TYPES.TIMELINE_UPDATED), 'emits timeline_updated at least once');
assert(seen.includes(EVENT_TYPES.AGENT_STATE_CHANGED), 'emits agent_state_changed for engaged executives');
assert(seen.includes(EVENT_TYPES.SYNTHESIS_STARTED), 'emits synthesis_started entering Response');
assert(seen.includes(EVENT_TYPES.SYNTHESIS_COMPLETED), 'emits synthesis_completed entering Settling');

const timeline = engine.getTimeline();
assert(timeline.length === 7, 'timeline has exactly 7 stages');
assert(timeline.every(s => s.status === 'done' || plan.owners.indexOf(s.dept) < 0 || s.status === 'done'), 'engaged stages reach done by Settling');

const execs = engine.getExecutives();
assert(execs.length === engine.SPECIALISTS.length, 'one executive record per roster entry');
assert(execs.some(e => e.confidence != null), 'at least one executive received a confidence value from the plan');

const history = engine.getHistory();
assert(history.length > 0 && history.length <= 500, 'event history is bounded and non-empty');

// response/voice lifecycle are caller-invoked (UI-driven), but should still be typed correctly
engine.responseStarted({ turn: 1 });
engine.voiceStarted({ turn: 1 });
engine.voiceFinished({ turn: 1 });
engine.responseFinished({ turn: 1 });
assert(seen.slice(-4).join(',') === [EVENT_TYPES.RESPONSE_STARTED, EVENT_TYPES.VOICE_STARTED, EVENT_TYPES.VOICE_FINISHED, EVENT_TYPES.RESPONSE_FINISHED].join(','),
  'response/voice lifecycle events fire in order');

if (process.exitCode === 1) { console.error('\nSMOKE TEST FAILED'); } else { console.log('\nAll orchestration smoke checks passed.'); }
