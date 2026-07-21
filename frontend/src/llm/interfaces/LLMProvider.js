// CinemaAI — LLM Provider Interface
// Every provider (OpenAI, Anthropic, Gemini, Ollama, Local, …) implements EXACTLY
// this contract. The Organization Runtime never sees anything below this line —
// it talks only to AtlasLLM, which talks only to something shaped like this.
//
// A provider is a thin, stateless adapter over one vendor SDK. It knows how to:
//   • stream(request, handlers)  → forward tokens as they arrive, return final text
//   • complete(request)          → convenience: run stream() and resolve full text
//   • cancel()                   → abort the in-flight request
//
// It must NOT know about Atlas, the runtime, the UI, or any other provider.

/**
 * @typedef {Object} LLMRequest
 * @property {string}  prompt        The composed prompt text.
 * @property {string} [system]       Optional system instruction.
 * @property {number} [maxTokens]    Optional token cap.
 * @property {number} [temperature]  Optional sampling temperature.
 * @property {AbortSignal} [signal]  Optional external abort signal.
 */

/**
 * @typedef {Object} StreamHandlers
 * @property {(token: string) => void} [onToken]  Called for each streamed text delta.
 * @property {(fullText: string) => void} [onDone] Called once with the final text.
 * @property {(error: Error) => void} [onError]   Called if the request fails.
 */

export class LLMProvider {
  /** Human-readable id, e.g. "openai" / "anthropic". Set by subclass. */
  static id = 'base';

  /**
   * Stream a completion. Implementations MUST forward tokens via
   * handlers.onToken as they arrive (no full-response buffering) and resolve
   * with the accumulated text.
   * @param {LLMRequest} _request
   * @param {StreamHandlers} [_handlers]
   * @returns {Promise<string>}
   */
  async stream(_request, _handlers = {}) {
    throw new Error('LLMProvider.stream() must be implemented by a provider.');
  }

  /**
   * Convenience non-streaming call. Default implementation is built ON TOP of
   * stream() so no provider has to buffer twice — subclasses rarely override.
   * @param {LLMRequest} request
   * @returns {Promise<string>}
   */
  async complete(request) {
    return this.stream(request, {});
  }

  /** Abort the current in-flight request, if any. */
  cancel() {
    throw new Error('LLMProvider.cancel() must be implemented by a provider.');
  }
}

export default LLMProvider;
