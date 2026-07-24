// CinemaAI — Input Provider interface
//
// One clean seam for how a user's request reaches the Atlas runtime. Everything
// downstream of `submit(text)` — orchestration, the specialist agents,
// research, the timeline, and Atlas's spoken response — is unchanged and does
// not know or care which provider produced the text.
//
//     [ InputProvider ]  ──submit(text)──▶  Atlas runtime (endOfTurn)
//
// Two implementations share this contract:
//   • TextInputProvider  — the Mission Brief modal (the default, active today).
//   • VoiceInputProvider  — live speech recognition (isolated behind a flag in
//                           AtlasOS, ready to be reintroduced without a rewrite).
//
// The provider's only job is to CAPTURE a request and hand the final text to
// `onSubmit`. It never touches Atlas's decision logic, prompts, or streaming.

export class InputProvider {
  /** Stable identifier for diagnostics ("text" | "voice"). */
  static id = 'base';

  /**
   * @param {object} opts
   * @param {(text: string) => void} opts.onSubmit  Called with the final,
   *   trimmed request text. This is the single hand-off into the Atlas runtime.
   */
  constructor({ onSubmit } = {}) {
    this.onSubmit = typeof onSubmit === 'function' ? onSubmit : () => {};
  }

  /** Whether this provider is currently the active input method. */
  get enabled() { return false; }

  /** Begin capturing input (open the modal, start listening, …). */
  start() { throw new Error('InputProvider.start() must be implemented.'); }

  /** Stop capturing input (close the modal, stop listening, …). */
  stop() {}

  /**
   * Deliver a completed request into the Atlas runtime. Shared by every
   * provider so the hand-off is identical no matter how the text was captured.
   */
  submit(text) {
    const clean = String(text || '').trim();
    if (!clean) return false;
    this.onSubmit(clean);
    return true;
  }
}

export default InputProvider;
