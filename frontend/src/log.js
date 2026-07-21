// CinemaAI — tiny structured logger
// One source of truth for app logging so a production sink (Sentry breadcrumbs,
// Datadog RUM, …) can be hooked in a single place. `debug` output is dropped in
// production builds; `info`/`error` always emit but as structured records.
const DEV = (typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.DEV) || false;

const emit = (level, tag, data) => {
  if (!DEV && level === 'debug') return;
  const now = (typeof performance !== 'undefined' && performance.now) ? Math.round(performance.now()) : 0;
  const rec = { t: now, lvl: level, tag, ...(data || {}) };
  (level === 'error' ? console.error : console.info)('[cai]', rec);
};

export const log = {
  debug: (tag, data) => emit('debug', tag, data),
  info:  (tag, data) => emit('info',  tag, data),
  error: (tag, data) => emit('error', tag, data),
};

export default log;
