// CinemaAI — AtlasSpeech
// The single gateway to every voice/TTS backend. AtlasOS imports THIS and nothing
// else from the voice layer. Provider selection is driven by VITE_SPEECH_PROVIDER
// (mirrors VITE_LLM_PROVIDER / AtlasLLM exactly) — swapping the browser voice for
// ElevenLabs, OpenAI, Azure, or Google later means adding one provider class + one
// entry in PROVIDERS below, and changing the env var. No change to AtlasOS.jsx.
import { BrowserSpeechProvider } from './providers/BrowserSpeechProvider.js';

// Future providers register here, e.g.:
//   import { ElevenLabsSpeechProvider } from './providers/ElevenLabsSpeechProvider.js';
//   const PROVIDERS = { browser: BrowserSpeechProvider, elevenlabs: ElevenLabsSpeechProvider };
const PROVIDERS = { browser: BrowserSpeechProvider };

class AtlasSpeechGateway {
  constructor() {
    const env = (typeof import.meta !== 'undefined' && import.meta.env) || {};
    const name = (env.VITE_SPEECH_PROVIDER || 'browser').trim().toLowerCase();
    const Ctor = PROVIDERS[name] || BrowserSpeechProvider;
    this._provider = new Ctor();
  }

  /** Which provider is active (for diagnostics only — runtime shouldn't branch on it). */
  get provider() { return this._provider.constructor.id; }

  async ready() { return this._provider.ready(); }
  speak(text, style, handlers) { return this._provider.speak(text, style, handlers); }
  streamBegin(style, handlers, turn) { return this._provider.streamBegin(style, handlers, turn); }
  pushSentence(sentence) { return this._provider.pushSentence(sentence); }
  streamEnd(turn) { return this._provider.streamEnd(turn); }
  cancel() { return this._provider.cancel(); }
}

// Single shared gateway instance — the app's one door to Atlas's voice.
export const AtlasSpeech = new AtlasSpeechGateway();
export default AtlasSpeech;
