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
// timeouts, same abort behaviour. The `done` frame carries two extra fields
// (route, trace) which are surfaced for diagnostics and otherwise ignored.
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
    // Same ceilings as BackendProvider — a memory-answered turn returns almost
    // instantly, but a model-backed one must not hang any longer than before.
    const FIRST_TOKEN_TIMEOUT_MS = 8000, TOTAL_TIMEOUT_MS = 30000;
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
            onDone && onDone(out);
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
