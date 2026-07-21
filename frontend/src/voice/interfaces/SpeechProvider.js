// CinemaAI — Speech Provider Interface
// Every TTS provider (Browser SpeechSynthesis, ElevenLabs, OpenAI, Azure, Google, …)
// implements EXACTLY this contract. Atlas (AtlasOS.jsx) never sees anything below
// this line — it talks only to AtlasSpeech, which talks only to something shaped
// like this. Mirrors the LLMProvider / AtlasLLM pattern (src/llm/) deliberately.
//
// A provider is a thin, stateless-from-the-outside adapter over one synthesis
// backend. It knows how to:
//   • speak(text, style, handlers)                 → one-shot: speak full text
//   • streamBegin/pushSentence/streamEnd(handlers)  → speak sentences as they
//     arrive, back-to-back, without cancelling between them (streaming synthesis)
//   • cancel()                                      → stop everything immediately
//     (barge-in / interrupt) and invalidate any in-flight callbacks
//
// It must NOT know about Atlas, the runtime, the UI, or any other provider — it
// receives plain style objects ({rate, pitch, volume}) and reports back only
// through the handlers it's given (onCaption for word-synced captions, onDone,
// onFirstAudio for perf marking). It never touches the DOM directly.

/**
 * @typedef {Object} SpeechStyle
 * @property {number} rate      Speaking rate multiplier.
 * @property {number} pitch     Pitch multiplier.
 * @property {number} [volume]  0..1, defaults to 1.
 */

/**
 * @typedef {Object} SpeechHandlers
 * @property {(shownText: string) => void} [onCaption]   Running transcript so far, for UI captions + ARIA live region.
 * @property {() => void} [onDone]                       Called once when all queued speech has finished.
 * @property {() => void} [onFirstAudio]                 Called once, at the first audible utterance (perf marking).
 */

export class SpeechProvider {
  /** Human-readable id, e.g. "browser" / "elevenlabs" / "openai" / "azure" / "google". */
  static id = 'base';

  /** Warm up (load voices / auth / connect) ahead of first use. Safe to call repeatedly. */
  async ready() {
    return null;
  }

  /**
   * One-shot: speak the full text and report captions/completion via handlers.
   * @param {string} _text
   * @param {SpeechStyle} _style
   * @param {SpeechHandlers} [_handlers]
   */
  speak(_text, _style, _handlers = {}) {
    throw new Error('SpeechProvider.speak() must be implemented by a provider.');
  }

  /**
   * Begin a streaming speech session for one turn. Sentences arrive later via
   * pushSentence() as an LLM stream produces them; the provider speaks them
   * back-to-back without cancelling between sentences.
   * @param {SpeechStyle} _style
   * @param {SpeechHandlers} [_handlers]
   * @param {*} _turn  Opaque token identifying this turn (for the caller's own bookkeeping).
   */
  streamBegin(_style, _handlers = {}, _turn) {
    throw new Error('SpeechProvider.streamBegin() must be implemented by a provider.');
  }

  /** Queue one more sentence for the current streaming session. */
  pushSentence(_sentence) {
    throw new Error('SpeechProvider.pushSentence() must be implemented by a provider.');
  }

  /** Mark the streaming session's input as complete; onDone fires once the queue drains. */
  streamEnd(_turn) {
    throw new Error('SpeechProvider.streamEnd() must be implemented by a provider.');
  }

  /** Stop everything immediately (barge-in / interrupt) and invalidate in-flight callbacks. */
  cancel() {
    throw new Error('SpeechProvider.cancel() must be implemented by a provider.');
  }
}

export default SpeechProvider;
