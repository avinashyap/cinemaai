// CinemaAI — Voice Input Provider (isolated, ready to reintroduce)
//
// The live speech pipeline — microphone capture, Voice Activity Detection,
// continuous listening, speech recognition, transcription, end-of-turn
// detection — has NOT been deleted. It remains intact inside AtlasOS.jsx and is
// switched off by the `VOICE_INPUT_ENABLED` feature flag (env: VITE_VOICE_INPUT).
//
// It was left in place rather than extracted so that turning it back on is a
// one-line flag change, not a re-integration. This module documents the seam
// and gives a stable class to grow into when voice is reintroduced: point its
// recognition callback at `submit(transcript)` and the rest of the app —
// orchestration, agents, streaming, Atlas's spoken reply — is already wired.
//
// To re-enable today: set VITE_VOICE_INPUT=on and rebuild. AtlasOS then resumes
// calling ensureVoice() on mount and on the first user gesture, exactly as
// before.

import { InputProvider } from './InputProvider.js';

export class VoiceInputProvider extends InputProvider {
  static id = 'voice';

  // Reflects the build-time flag. The concrete recognition implementation lives
  // in AtlasOS (ensureVoice / startRecognition / startMicMeter / onSpeech); this
  // provider is the forward-looking interface, not a second copy of that code.
  get enabled() {
    const env = (typeof import.meta !== 'undefined' && import.meta.env) || {};
    return (env.VITE_VOICE_INPUT || 'off').trim().toLowerCase() === 'on';
  }

  start() {
    // Intentionally inert here. When reintroduced, this is where recognition is
    // started; each final transcript should call `this.submit(transcript)`.
  }

  stop() {}
}

export default VoiceInputProvider;
