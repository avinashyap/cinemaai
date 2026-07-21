// CinemaAI — LLM backend
// The ONLY place in this project that ever holds a vendor API key. The browser
// bundle talks exclusively to POST /api/llm/stream (see src/llm/providers/BackendProvider.js);
// it never imports an SDK, never sets dangerouslyAllowBrowser, and never sees a secret.
// Requires Node 18+ (global fetch). No dependencies.
import http from 'node:http';
import dotenv from 'dotenv';
import MemoryManager from './memory/store.js';

dotenv.config();

const PORT = process.env.PORT || 8787;

const OPENAI_KEY = process.env.OPENAI_API_KEY || '';
const OPENAI_MODEL = process.env.OPENAI_MODEL || 'gpt-4o-mini';
const ANTHROPIC_KEY = process.env.ANTHROPIC_API_KEY || '';
const ANTHROPIC_MODEL = process.env.ANTHROPIC_MODEL || 'claude-3-5-sonnet-latest';

function sse(res, obj) {
  res.write(`data: ${JSON.stringify(obj)}\n\n`);
}

// ---- OpenAI (Responses API, streaming) ----
async function streamOpenAI({ system, prompt, temperature, maxTokens, signal }, onToken) {
  if (!OPENAI_KEY) throw Object.assign(new Error('OpenAI: missing OPENAI_API_KEY on server.'), { code: 'config' });
  const r = await fetch('https://api.openai.com/v1/responses', {
    method: 'POST',
    headers: { Authorization: `Bearer ${OPENAI_KEY}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model: OPENAI_MODEL,
      input: prompt,
      instructions: system,
      ...(temperature !== undefined ? { temperature } : {}),
      ...(maxTokens ? { max_output_tokens: maxTokens } : {}),
      stream: true,
    }),
    signal,
  });
  if (!r.ok || !r.body) {
    const status = r.status;
    if (status === 401) throw new Error('OpenAI: invalid or missing API key.');
    if (status === 429) throw new Error('OpenAI: rate limit or quota exceeded.');
    if (status >= 500) throw new Error('OpenAI: provider unavailable, try again.');
    throw new Error(`OpenAI: request failed (${status}).`);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = '', full = '';
  let sawFirstChunk = false, sawFirstToken = false;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (!sawFirstChunk) sawFirstChunk = true;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const line = chunk.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const data = line.slice(5).trim();
      if (data === '[DONE]') continue;
      try {
        const evt = JSON.parse(data);
        if (evt.type === 'response.output_text.delta' && evt.delta) {
          if (!sawFirstToken) sawFirstToken = true;
          full += evt.delta; onToken(evt.delta);
        }
        else if (evt.type === 'response.error') throw new Error(evt.error?.message || 'OpenAI stream error');
      } catch (_) { /* ignore non-JSON keepalive lines */ }
    }
  }
  return full;
}

// ---- Anthropic (Messages API, streaming) ----
async function streamAnthropic({ system, prompt, temperature, maxTokens, signal }, onToken) {
  if (!ANTHROPIC_KEY) throw Object.assign(new Error('Anthropic: missing ANTHROPIC_API_KEY on server.'), { code: 'config' });
  const r = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: {
      'x-api-key': ANTHROPIC_KEY,
      'anthropic-version': '2023-06-01',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      model: ANTHROPIC_MODEL,
      max_tokens: maxTokens ?? 1024,
      temperature: temperature ?? 0.7,
      // Ephemeral prompt cache on the stable persona/system block — cheap repeat turns.
      system: system ? [{ type: 'text', text: system, cache_control: { type: 'ephemeral' } }] : undefined,
      messages: [{ role: 'user', content: prompt }],
      stream: true,
    }),
    signal,
  });
  if (!r.ok || !r.body) {
    const status = r.status;
    if (status === 401) throw new Error('Anthropic: invalid or missing API key.');
    if (status === 429) throw new Error('Anthropic: rate limit or overloaded.');
    if (status >= 500) throw new Error('Anthropic: provider unavailable, try again.');
    throw new Error(`Anthropic: request failed (${status}).`);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = '', full = '';
  let sawFirstChunk = false, sawFirstToken = false;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (!sawFirstChunk) sawFirstChunk = true;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const line = chunk.split('\n').find((l) => l.startsWith('data:'));
      if (!line) continue;
      const data = line.slice(5).trim();
      try {
        const evt = JSON.parse(data);
        if (evt.type === 'content_block_delta' && evt.delta?.text) {
          if (!sawFirstToken) sawFirstToken = true;
          full += evt.delta.text; onToken(evt.delta.text);
        }
      } catch (_) { /* ignore non-JSON keepalive lines */ }
    }
  }
  return full;
}

const PROVIDERS = { openai: streamOpenAI, anthropic: streamAnthropic };

// ---- Orchestration event bus (SSE fan-out) ----
// The UI's engine emits structured orchestration events (task_started, agent_active, etc);
// AtlasOS posts them here and every connected client receives them over SSE — a real,
// event-driven channel rather than polling, ready for a future multi-viewer dashboard.
const sseClients = new Set();
function broadcast(evt) {
  const line = `data: ${JSON.stringify(evt)}\n\n`;
  for (const res of sseClients) { try { res.write(line); } catch (_) {} }
}

// ---- Debug logging (env-gated; off by default in production) ----
// Set DEBUG_LLM=1 in the server environment to trace the full request path:
// request receipt → parsed payload → provider chain → per-token emission →
// exceptions (with stack) → completion → abort. Leave unset/0 for quiet prod logs.
const DEBUG = process.env.DEBUG_LLM === '1' || process.env.DEBUG_LLM === 'true';
const dbg = (...args) => { if (DEBUG) console.log('[cai-debug]', new Date().toISOString(), ...args); };

const server = http.createServer((req, res) => {
  if (req.method === 'OPTIONS') { res.writeHead(204); res.end(); return; }
  if (req.url === '/api/llm/stream' && req.method === 'POST') {
    dbg('REQUEST received', { method: req.method, url: req.url, headers: req.headers });
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', async () => {
      let payload;
      try { payload = JSON.parse(body || '{}'); } catch (e) { dbg('BODY parse failed', { body, error: e.stack }); res.writeHead(400); res.end('bad json'); return; }
      dbg('PAYLOAD parsed', payload);
      const chain = (payload.providerChain && payload.providerChain.length) ? payload.providerChain : ['openai'];
      dbg('CHAIN selected', chain);
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
      // Disable Nagle's algorithm: without this, small SSE token writes can sit buffered
      // in the TCP stack for up to ~40ms waiting to coalesce, adding latency to every token.
      if (res.socket) res.socket.setNoDelay(true);
      if (res.flushHeaders) res.flushHeaders();
      const controller = new AbortController();
      // res.on('close') fires only when the response's underlying connection actually
      // terminates (real client disconnect) — unlike req.on('close'), which fires as soon
      // as the request body finishes being read and would abort every request spuriously.
      res.on('close', () => {
        if (res.writableEnded) return; // response already finished normally — not a disconnect
        dbg('ABORT: client closed connection');
        controller.abort();
      });
      let lastErr;
      for (let i = 0; i < chain.length; i++) {
        const fn = PROVIDERS[chain[i]];
        dbg('PROVIDER invoking', { name: chain[i], registered: !!fn });
        if (!fn) { lastErr = new Error(`Unknown provider "${chain[i]}"`); dbg('PROVIDER unknown', chain[i]); continue; }
        let sawToken = false;
        let tokenCount = 0;
        try {
          const full = await fn(
            { system: payload.system, prompt: payload.prompt, temperature: payload.temperature, maxTokens: payload.maxTokens, signal: controller.signal },
            (t) => {
              sawToken = true; tokenCount++;
              dbg('TOKEN', { provider: chain[i], n: tokenCount, token: t });
              sse(res, { token: t });
            },
          );
          dbg('PROVIDER completed', { provider: chain[i], tokenCount, sawToken, fullLength: full ? full.length : 0 });
          sse(res, { done: true, full });
          res.end();
          dbg('RESPONSE ended (success)');
          return;
        } catch (e) {
          lastErr = e;
          dbg('PROVIDER exception', { provider: chain[i], tokenCount, sawToken, message: e && e.message, code: e && e.code, stack: e && e.stack });
          if (controller.signal.aborted) { dbg('RESPONSE ended (aborted mid-stream)'); res.end(); return; }
          if (sawToken) { dbg('STOPPING chain: token already sent, will not fail over'); break; }
        }
      }
      dbg('CHAIN exhausted, sending error event', { message: (lastErr && lastErr.message) || 'All providers failed.', stack: lastErr && lastErr.stack });
      sse(res, { error: (lastErr && lastErr.message) || 'All providers failed.' });
      res.end();
      dbg('RESPONSE ended (error)');
    });
    return;
  }
  if (req.url === '/api/orchestrate/stream' && req.method === 'GET') {
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
    if (res.socket) res.socket.setNoDelay(true);
    if (res.flushHeaders) res.flushHeaders();
    res.write(': connected\n\n');
    sseClients.add(res);
    req.on('close', () => sseClients.delete(res));
    return;
  }
  if (req.url === '/api/orchestrate/emit' && req.method === 'POST') {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      let evt;
      try { evt = JSON.parse(body || '{}'); } catch (e) { res.writeHead(400); res.end('bad json'); return; }
      dbg('ORCH EVENT', evt);
      broadcast(evt);
      res.writeHead(204); res.end();
    });
    return;
  }
  if (req.url === '/api/memory/save' && req.method === 'POST') {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', async () => {
      let payload; try { payload = JSON.parse(body || '{}'); } catch (e) { res.writeHead(400); res.end('bad json'); return; }
      try {
        const out = await MemoryManager.saveConversation(payload);
        res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(out));
      } catch (e) { dbg('MEMORY save failed', e.stack); res.writeHead(500); res.end('memory save failed'); }
    });
    return;
  }
  if (req.url.startsWith('/api/memory/search') && req.method === 'GET') {
    (async () => {
      const u = new URL(req.url, `http://localhost:${PORT}`);
      const q = u.searchParams.get('q') || '';
      const filters = {
        project: u.searchParams.get('project') || undefined,
        executive: u.searchParams.get('executive') || undefined,
        from: u.searchParams.get('from') ? Number(u.searchParams.get('from')) : undefined,
        to: u.searchParams.get('to') ? Number(u.searchParams.get('to')) : undefined,
        limit: u.searchParams.get('limit') ? Number(u.searchParams.get('limit')) : undefined,
      };
      try {
        const results = await MemoryManager.search(q, filters);
        res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ results }));
      } catch (e) { dbg('MEMORY search failed', e.stack); res.writeHead(500); res.end('memory search failed'); }
    })();
    return;
  }
  if (req.url === '/api/memory/facts' && req.method === 'GET') {
    MemoryManager.listFacts().then((facts) => { res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ facts })); });
    return;
  }
  if (req.url === '/api/memory/facts' && req.method === 'POST') {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', async () => {
      let payload; try { payload = JSON.parse(body || '{}'); } catch (e) { res.writeHead(400); res.end('bad json'); return; }
      const fact = await MemoryManager.addFact(payload.text, payload.tags || []);
      res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(fact));
    });
    return;
  }
  res.writeHead(404); res.end('not found');
});

server.listen(PORT, () => {
  console.log(`[cinemaai-backend] listening on http://localhost:${PORT}`);
});
