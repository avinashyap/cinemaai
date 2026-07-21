// CinemaAI — Backend Provider
// The ONLY provider the browser talks to. Every request is forwarded to our own
// backend (server/index.js), which holds the vendor API keys server-side. The
// client never imports a vendor SDK, never sets dangerouslyAllowBrowser, and
// never has a key to leak. Streaming is preserved end-to-end via SSE.
import { LLMProvider } from '../interfaces/LLMProvider.js';

export class BackendProvider extends LLMProvider {
  static id = 'backend';

  constructor(opts = {}) {
    super();
    this.endpoint = opts.endpoint || '/api/llm/stream';
    this._controller = null;
  }

  async stream(request, handlers = {}) {
    const { onToken, onDone, onError } = handlers;
    this._controller = new AbortController();
    const signal = request.signal || this._controller.signal;
    let full = '';
    // Hard ceilings so this promise can NEVER hang indefinitely: no token within 8s, or no
    // completion within 30s total, aborts the fetch/SSE and rejects instead of stalling.
    const FIRST_TOKEN_TIMEOUT_MS = 8000, TOTAL_TIMEOUT_MS = 30000;
    let gotFirstToken = false, timedOut = false;
    const totalTimer = setTimeout(() => { timedOut = true; this._controller.abort(); }, TOTAL_TIMEOUT_MS);
    let firstTokenTimer = setTimeout(() => { timedOut = true; this._controller.abort(); }, FIRST_TOKEN_TIMEOUT_MS);
    const clearTimers = () => { clearTimeout(totalTimer); clearTimeout(firstTokenTimer); };
    try {
      const res = await fetch(this.endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          system: request.system,
          prompt: request.prompt,
          temperature: request.temperature,
          maxTokens: request.maxTokens,
          providerChain: request.providerChain,
        }),
        signal,
      });
      if (!res.ok || !res.body) throw new Error(`Backend: request failed (${res.status}).`);
      if (typeof console !== 'undefined') console.debug('[stage.backend_connected]', { status: res.status });
      // Fail loud on a misrouted request: if a proxy/static fallback intercepts the call
      // (e.g. `vite preview` with no matching proxy rule → SPA index.html, HTTP 200), the
      // body is HTML, not SSE. Reading it as SSE would silently resolve with empty text and
      // look like "Atlas didn't respond" with no error anywhere. Catch it here instead.
      const ct = res.headers.get('content-type') || '';
      if (!ct.includes('text/event-stream')) {
        throw new Error(`Backend: expected text/event-stream, got "${ct}" — request was likely not proxied to the backend (check vite.config.js server.proxy / preview.proxy and that \`npm run server\` is running).`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      let sawFirstEvent = false, sawFirstToken = false;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
          const line = chunk.split('\n').find((l) => l.startsWith('data:'));
          if (!line) continue;
          if (!sawFirstEvent) sawFirstEvent = true;
          const evt = JSON.parse(line.slice(5).trim());
          if (evt.token) {
            if (!sawFirstToken) { sawFirstToken = true; clearTimeout(firstTokenTimer); }
            full += evt.token;
            onToken && onToken(evt.token);
          }
          else if (evt.error) throw new Error(evt.error);
          else if (evt.done) { clearTimers(); const out = evt.full ?? full; onDone && onDone(out); return out; }
        }
      }
      clearTimers();
      onDone && onDone(full);
      return full;
    } catch (err) {
      clearTimers();
      const e = timedOut ? Object.assign(new Error('Backend: request timed out (no response in time).'), { code: 'timeout' }) : this._normalize(err);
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

export default BackendProvider;
