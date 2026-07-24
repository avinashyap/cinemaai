// CinemaAI — Atlas Provider
// Routes the turn through the backend Atlas orchestrator (/api/atlas/turn)
// instead of straight to a model (/api/llm/stream).
//
// The difference is where the thinking happens. BackendProvider sends a prompt
// the browser already composed and gets tokens back. AtlasProvider sends the
// raw utterance and lets Atlas decide what to do with it — check memory first,
// reuse a previous answer, or call a model only if nothing cheaper works.
//
// The SSE contract is deliberately identical to BackendProvider's, so nothing
// upstream changes: same frames, same {token}/{done,full}/{error} shape, same
// timeouts, same abort behaviour. The `done` frame carries extra fields
// (route, trace, project) — route/trace are surfaced for diagnostics only;
// `project` (present whenever this turn touched the Phase 6 agency workflow)
// is passed as onDone's second argument so callers can act on it directly,
// without depending on the separate orchestration SSE stream to also deliver
// the same information.
import { LLMProvider } from '../interfaces/LLMProvider.js';

export class AtlasProvider extends LLMProvider {
  static id = 'atlas';

  constructor(opts = {}) {
    super();
    this.endpoint = opts.endpoint || '/api/atlas/turn';
    this._controller = null;
    // Diagnostics from the most recent turn: which route Atlas took and the
    // full decision trace. Read by the debug overlay; never drives rendering.
    this.lastRoute = null;
    this.lastTrace = null;
  }

  async stream(request, handlers = {}) {
    const { onToken, onDone, onError } = handlers;
    this._controller = new AbortController();
    const signal = request.signal || this._controller.signal;
    let full = '';
    // FIRST_TOKEN_TIMEOUT_MS matches BackendProvider — a memory-answered turn
    // (or the immediate "Got it..." ack of a new mission) returns almost
    // instantly, so 8s is still a real hang if nothing arrives by then.
    //
    // TOTAL_TIMEOUT_MS does NOT match BackendProvider anymore. The Phase 6
    // agency workflow runs multiple real, SEQUENTIAL model calls inside one
    // request — Discovery (Mercer + Ines) then Concept (Nova) for a new
    // brief; Production + Review + Delivery on approval; a human-response +
    // research + Nova-revision chain on a revision — and unlike the
    // orchestration event stream, this per-request stream has no heartbeat
    // during the silent gaps between those calls. The old 30s ceiling was
    // sized for a single-call flow and was firing mid-generation on real
    // provider latency, silently aborting the request while the workspace
    // sat on "in progress" forever with no error ever shown.
    const FIRST_TOKEN_TIMEOUT_MS = 8000, TOTAL_TIMEOUT_MS = 120000;
    let timedOut = false;
    const totalTimer = setTimeout(() => { timedOut = true; this._controller.abort(); }, TOTAL_TIMEOUT_MS);
    let firstTokenTimer = setTimeout(() => { timedOut = true; this._controller.abort(); }, FIRST_TOKEN_TIMEOUT_MS);
    const clearTimers = () => { clearTimeout(totalTimer); clearTimeout(firstTokenTimer); };

    try {
      const res = await fetch(this.endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          utterance: request.utterance || request.prompt,
          sessionId: request.sessionId,
          project: request.project,
          providerChain: request.providerChain,
        }),
        signal,
      });
      if (!res.ok || !res.body) throw new Error(`Atlas: request failed (${res.status}).`);
      const ct = res.headers.get('content-type') || '';
      if (!ct.includes('text/event-stream')) {
        throw new Error(`Atlas: expected text/event-stream, got "${ct}" — request was likely not proxied to the backend.`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      let sawFirstToken = false;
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
          if (evt.token) {
            if (!sawFirstToken) { sawFirstToken = true; clearTimeout(firstTokenTimer); }
            full += evt.token;
            onToken && onToken(evt.token);
          }
          else if (evt.error) throw new Error(evt.error);
          else if (evt.plan) { /* mission plan — the local engine already has it */ }
          else if (evt.done) {
            clearTimers();
            this.lastRoute = evt.route || null;
            this.lastTrace = evt.trace || null;
            if (typeof console !== 'undefined' && evt.route) {
              console.debug('[atlas.route]', evt.route, evt.trace ? `${evt.trace.llmCalls} llm call(s), ${evt.trace.llmCallsAvoided} avoided` : '');
            }
            const out = evt.full ?? full;
            onDone && onDone(out, { project: evt.project || null,
                                    route: evt.route || null,
                                    trace: evt.trace || null });
            return out;
          }
        }
      }
      clearTimers();
      onDone && onDone(full);
      return full;
    } catch (err) {
      clearTimers();
      const e = timedOut
        ? Object.assign(new Error('Atlas: request timed out (no response in time).'), { code: 'timeout' })
        : this._normalize(err);
      onError && onError(e);
      throw e;
    } finally {
      clearTimers();
      this._controller = null;
    }
  }

  cancel() {
    if (this._controller) this._controller.abort();
  }

  _normalize(err) {
    if (err?.name === 'AbortError') return Object.assign(new Error('Request cancelled.'), { code: 'cancelled' });
    return err instanceof Error ? err : new Error(String(err));
  }
}

export default AtlasProvider;
