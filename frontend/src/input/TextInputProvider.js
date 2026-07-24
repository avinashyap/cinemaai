// CinemaAI — Text Input Provider (the default)
//
// Drives the Mission Brief modal. The modal itself is a React component
// (MissionBriefModal.jsx); this provider is the small, framework-agnostic
// controller that owns the open/close state and forwards the submitted brief
// into the Atlas runtime via `submit(text)` (inherited from InputProvider).
//
// It holds no speech, microphone, or recognition dependency of any kind —
// selecting this provider guarantees no getUserMedia call and no permission
// prompt ever fires.

import { InputProvider } from './InputProvider.js';

export class TextInputProvider extends InputProvider {
  static id = 'text';

  constructor({ onSubmit, onOpenChange } = {}) {
    super({ onSubmit });
    // Notifies the view when the modal should open/close so it can re-render.
    this._onOpenChange = typeof onOpenChange === 'function' ? onOpenChange : () => {};
    this._open = false;
  }

  get enabled() { return true; }
  get isOpen() { return this._open; }

  /** Open the Mission Brief modal. */
  start() {
    if (this._open) return;
    this._open = true;
    this._onOpenChange(true);
  }

  /** Close the Mission Brief modal without submitting. */
  stop() {
    if (!this._open) return;
    this._open = false;
    this._onOpenChange(false);
  }

  /** Submit the brief, then close. Text flows into the unchanged Atlas runtime. */
  submit(text) {
    const ok = super.submit(text);
    if (ok) this.stop();
    return ok;
  }
}

export default TextInputProvider;
