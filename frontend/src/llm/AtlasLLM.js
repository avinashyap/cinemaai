// CinemaAI — AtlasLLM
// The single gateway to every language model. The Organization Runtime imports
// THIS and nothing else from the LLM layer. It calls AtlasLLM.stream(...) or
// AtlasLLM.complete(...). It never imports a provider SDK and never sees a key —
// every request is forwarded to our own backend (server/index.js), which is the
// only place a vendor API key ever lives. Provider selection (and failover) is
// still driven by VITE_LLM_PROVIDER; the backend executes the chain server-side.
import { BackendProvider } from './providers/BackendProvider.js';
import { AtlasProvider } from './providers/AtlasProvider.js';

// Which orchestrator resolves a turn. Selected by VITE_ORCHESTRATOR:
//
//   local   (default) — the in-browser engine.js composes the prompt and the
//                       backend streams a model. This is the shipped path.
//   backend           — the raw utterance goes to the Python Atlas, which
//                       checks memory first and may answer with no model call.
//
// Default is 'local' so behaviour is unchanged until the flag is set
// deliberately. engine.js remains the fallback implementation and is not
// removed until backend parity is signed off.
function selectProvider() {
  const env = (typeof import.meta !== 'undefined' && import.meta.env) || {};
  const mode = (env.VITE_ORCHESTRATOR || 'local').trim().toLowerCase();
  return mode === 'backend' ? new AtlasProvider() : new BackendProvider();
}

class AtlasLLMGateway {
  constructor() {
    this._provider = selectProvider();
  }

  /** Which orchestrator is active (diagnostics only — never branch on this). */
  get orchestrator() { return this._provider.constructor.id; }

  /**
   * The provider chain from VITE_LLM_PROVIDER. A single name ("openai") is the common
   * case; a comma-separated list ("openai,anthropic") enables automatic failover — the
   * backend tries the next provider only if the previous one errors before any token.
   */
  _chain() {
    const env = (typeof import.meta !== 'undefined' && import.meta.env) || {};
    const chain = (env.VITE_LLM_PROVIDER || 'openai')
      .split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
    return chain.length ? chain : ['openai'];
  }

  /** Which provider is preferred (for diagnostics only — runtime shouldn't branch on it). */
  get provider() { return this._chain()[0]; }

  /**
   * Stream a completion, forwarding tokens straight through as they arrive.
   * @param {import('./interfaces/LLMProvider.js').LLMRequest} request
   * @param {import('./interfaces/LLMProvider.js').StreamHandlers} [handlers]
   * @returns {Promise<string>} the full accumulated text
   */
  async stream(request, handlers = {}) {
    return this._provider.stream({ ...request, providerChain: this._chain() }, handlers);
  }

  /**
   * Non-streaming convenience — resolves with the full text. Accepts a plain string
   * prompt or a full LLMRequest.
   * @param {string|import('./interfaces/LLMProvider.js').LLMRequest} request
   * @returns {Promise<string>}
   */
  async complete(request) {
    const req = typeof request === 'string' ? { prompt: request } : request;
    return this._provider.complete({ ...req, providerChain: this._chain() });
  }

  /** Cancel the in-flight request. AbortController tears down the fetch immediately,
   *  which also closes the backend's SSE connection and aborts its upstream call. */
  cancel() {
    this._provider.cancel();
  }
}

// Single shared gateway instance — the app's one door to every model.
export const AtlasLLM = new AtlasLLMGateway();
export default AtlasLLM;
