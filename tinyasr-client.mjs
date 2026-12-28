// tinyasr-client.mjs — on-device dictation for mdopen.
//
// Speech recognition from https://github.com/dkaraush/tinyasr, running as
// WebAssembly in the page: audio never leaves the machine, and there is no
// server to run, which is what keeps mdopen's "no infrastructure" rule intact.
//
// SINGLE-THREADED, deliberately. tinyasr's multi-thread build needs
// SharedArrayBuffer, which in turn needs COOP/COEP headers and a service worker
// to inject them on a static host — exactly the infrastructure mdopen's
// CLAUDE.md refuses. One thread costs speed, not correctness, and a dictated
// note is a few seconds of audio.
//
// Models are fetched on first use (~31 MB model, plus WASM and VAD) straight
// from the upstream CDN, which serves them with CORS `*`. Nothing is vendored,
// so no blob enters this repository.

const CDN = "https://dkaraush.github.io/tinyasr";
const WASM_URL = CDN + "/web/tinyasr.wasm";
const VAD_URL = CDN + "/models/silero_vad.onnx.gz";
const PARA_URL = CDN + "/models/tinypar.tpar.gz"; // optional paragraph hints
const modelUrl = (file) => CDN + "/models/" + file + ".gz";

const CFG = (typeof window !== "undefined" && window.MDOPEN_DICTATE) || {};
const MODEL = CFG.model || "en-ru-uk.tzf";
const LANGS = CFG.langs || ["en", "ru", "uk"];

// ---------------------------------------------------------------------------
// The recognition worker. A plain string because it is instantiated from a Blob
// URL: a Worker cannot be constructed from a module's own source.
// ---------------------------------------------------------------------------
const WORKER_SRC = `
let x = null, MEM = null, MODELP = null, VAD = null, PARA = null;
const mem = () => new Uint8Array(MEM.buffer);
function str(p) { if (!p) return null; const m = mem(); let e = p; while (m[e]) e++; return new TextDecoder().decode(m.slice(p, e)); }
function put(bytes) { const p = x.tinyasr_alloc(bytes.length); mem().set(bytes, p); return [p, bytes.length]; }
function del(a) { if (a) x.tinyasr_dealloc(a[0], a[1]); }
function withPcm(a, f) {
  const p = x.tinyasr_alloc(a.length * 4);
  new Float32Array(MEM.buffer, p, a.length).set(a);
  try { return f(p); } finally { x.tinyasr_dealloc(p, a.length * 4); }
}

onmessage = (ev) => {
  const m = ev.data;
  try {
    if (m.type === "init") {
      x = new WebAssembly.Instance(new WebAssembly.Module(m.wasm), { env: { now: () => performance.now() / 1000 } }).exports;
      MEM = x.memory;
      VAD = new Uint8Array(m.vad);
      PARA = m.para ? new Uint8Array(m.para) : null;
      postMessage({ type: "ready" });
    } else if (m.type === "model") {
      const a = put(new Uint8Array(m.buf)), v = put(VAD), err = x.tinyasr_alloc(256);
      mem()[err] = 0;
      const p = x.tinyasr_load(a[0], a[1], v[0], v[1], err, 256);
      const e = str(err);
      x.tinyasr_dealloc(err, 256); del(a); del(v);
      if (!p) throw new Error(e || "could not load the model");
      if (PARA) {
        const pb = put(PARA), pe = x.tinyasr_alloc(256);
        mem()[pe] = 0;
        x.tinyasr_set_para(p, pb[0], pb[1], pe, 256);
        x.tinyasr_dealloc(pe, 256); del(pb);
      }
      MODELP = p;
      postMessage({ type: "loaded", file: m.file });
    } else if (m.type === "file") {
      // Streaming session API, not tinyasr_file_*: in this build the file API
      // consumes the whole recording and commits zero words, while the session
      // API gives the same audio back as committed utterances. It is also the
      // path the upstream live mic uses, so it is the exercised one.
      //
      // BEAM 1 (greedy): the library default is 4, ~20% slower in wasm, and a
      // dictated note is not a transcript anyone grades.
      const l = put(new TextEncoder().encode((m.lang || "en") + "\\0")), err = x.tinyasr_alloc(512);
      mem()[err] = 0;
      const S = x.tinyasr_session_new(MODELP, l[0], x.tinyasr_clock(), 1, 0, err, 512);
      const e = str(err);
      x.tinyasr_dealloc(err, 512); del(l);
      if (!S) throw new Error(e || "could not start recognition");
      const out = [];
      // Event shapes on this build: {type:"partial", open, tail} are in-flight
      // guesses, {type:"commit", words} are settled words, {type:"eou", at, p}
      // closes an utterance and carries only its punctuation. So words come from
      // "commit", never from "eou".
      const take = (raw) => {
        for (const ev of JSON.parse(str(raw))) {
          if (ev.type === "commit" && ev.words) for (const w of ev.words) out.push(w);
        }
      };
      try {
        for (let off = 0; off < m.pcm.length; off += 80000) {
          const ch = m.pcm.subarray(off, Math.min(off + 80000, m.pcm.length));
          take(withPcm(ch, (q) => x.tinyasr_session_push(S, q, ch.length)));
          postMessage({ type: "progress", done: Math.min(1, (off + ch.length) / m.pcm.length) });
        }
        take(x.tinyasr_session_finish(S));
      } finally {
        x.tinyasr_session_free(S);
      }
      postMessage({ type: "done", words: out, lang: m.lang });
    }
  } catch (err) { postMessage({ type: "error", text: String((err && err.stack) || err) }); }
};
`;

// ---------------------------------------------------------------------------
// Main thread
// ---------------------------------------------------------------------------
let worker = null;
let booting = null;
let modelLoading = null;
let modelLoaded = false;
let pending = null; // { resolve }
let onState = null;

// Reads `url` to completion, reporting byte progress when it can be observed
// (needs Content-Length — the CDN sends it). Gzip bodies are sniffed and
// inflated afterwards, so `done` counts WIRE bytes, not the inflated size.
async function fetchMaybeGz(url, onProgress) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(url.replace(CDN, "tinyasr") + ": HTTP " + r.status);
  const total = Number(r.headers.get("content-length")) || 0;
  let b;
  if (r.body && onProgress) {
    const reader = r.body.getReader();
    const chunks = [];
    let got = 0, lastPct = -1;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      got += value.length;
      const pct = total ? Math.floor((got / total) * 100) : -1;
      if (pct !== lastPct) { lastPct = pct; onProgress(got, total); }
    }
    b = await new Blob(chunks).arrayBuffer();
  } else {
    b = await r.arrayBuffer();
  }
  const t = new Uint8Array(b, 0, Math.min(2, b.byteLength));
  if (t[0] !== 0x1f || t[1] !== 0x8b) return b;
  return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}

// State messages are objects: { phase, text, done?, total? }. `phase` is
// "engine" | "model" | "audio"; the model phase carries download progress in
// wire bytes once Content-Length is known.
function say(msg) { if (onState) onState(msg); }

/** Boot the engine (WASM + VAD). Idempotent; safe to call concurrently. */
export function boot() {
  if (booting) return booting;
  booting = (async () => {
    say({ phase: "engine", text: "Loading the speech engine…" });
    const [wasm, vad, para] = await Promise.all([
      fetch(WASM_URL).then((r) => {
        if (!r.ok) throw new Error("speech engine: HTTP " + r.status);
        return r.arrayBuffer();
      }),
      fetchMaybeGz(VAD_URL),
      fetchMaybeGz(PARA_URL).catch(() => null),
    ]);
    const src = URL.createObjectURL(new Blob([WORKER_SRC], { type: "text/javascript" }));
    const w = new Worker(src);
    URL.revokeObjectURL(src);
    const ready = new Promise((res, rej) => {
      w.onmessage = (ev) => {
        const m = ev.data;
        if (m.type === "ready") return res();
        if (m.type === "error") return rej(new Error(m.text));
      };
      w.onerror = (e) => rej(new Error(e.message || "the speech worker failed"));
    });
    w.postMessage({ type: "init", wasm, vad, para }, [wasm, vad].concat(para ? [para] : []));
    await ready;
    w.onmessage = (ev) => {
      const m = ev.data;
      if (m.type === "progress") return void (pending && pending.onProgress && pending.onProgress(m.done));
      if (m.type === "done") {
        const p = pending; pending = null;
        if (p) p.resolve({ words: m.words, lang: m.lang });
      }
    };
    worker = w;
    return w;
  })().catch((err) => { booting = null; throw err; });
  return booting;
}

/** Download + load the model. Idempotent; concurrent callers share one download. */
export function loadModel() {
  if (modelLoaded) return Promise.resolve();
  if (modelLoading) return modelLoading;
  modelLoading = (async () => {
    try {
      const w = await boot();
      say({ phase: "model", text: "Downloading the speech model (~32 MB)…", done: 0, total: 0 });
      const buf = await fetchMaybeGz(modelUrl(MODEL), (done, total) => {
        say({ phase: "model", text: "Downloading the speech model", done, total });
      });
      say({ phase: "model", text: "Starting the model…" });
      await new Promise((res) => {
        const prev = w.onmessage;
        w.onmessage = (ev) => {
          const m = ev.data;
          if (m.type === "loaded") { w.onmessage = prev; return res(); }
          prev(ev);
        };
        w.postMessage({ type: "model", buf, file: MODEL }, [buf]);
      });
      modelLoaded = true;
    } finally {
      modelLoading = null;
    }
  })();
  return modelLoading;
}

/** Decode any browser-readable recording into 16 kHz mono Float32. */
export async function to16k(arrayBuffer) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  let audio;
  try {
    audio = await ctx.decodeAudioData(arrayBuffer.slice(0));
  } finally {
    ctx.close();
  }
  const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(audio.duration * 16000)), 16000);
  const src = off.createBufferSource();
  src.buffer = audio;
  src.connect(off.destination);
  src.start();
  const out = await off.startRendering();
  return out.getChannelData(0);
}

/** tinyasr word tokens -> plain text, honouring its `join` flag. */
export function wordsToText(words) {
  let s = "";
  words.forEach((w, i) => {
    const t = w.text;
    if (t === "\n" || t === "\n\n") { s += " "; return; }
    if (i && !w.join) s += " ";
    s += t;
  });
  return s.replace(/\s+/g, " ").trim();
}

/** Transcribe 16 kHz mono PCM. Resolves { text, lang }. */
export async function transcribe(pcm, lang, onProgress) {
  await loadModel();
  const r = await new Promise((resolve) => {
    pending = { resolve, onProgress };
    worker.postMessage({ type: "file", pcm, lang: lang || "en" });
  });
  return { text: wordsToText(r.words), lang: r.lang };
}

/** Start recording. Returns { mime, stop() -> Promise<Float32Array@16k> }. */
export async function record() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("this page cannot reach a microphone (needs https or localhost)");
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  });
  const types = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm", "audio/mp4"];
  const mime = types.filter((t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t))[0];
  const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
  const stopped = new Promise((res) => { rec.onstop = () => res(new Blob(chunks, { type: mime || "audio/webm" })); });
  rec.start();
  return {
    mime,
    async stop() {
      if (rec.state !== "inactive") rec.stop();
      stream.getTracks().forEach((t) => t.stop());
      const blob = await stopped;
      say({ phase: "audio", text: "Preparing the recording…" });
      return to16k(await blob.arrayBuffer());
    },
  };
}

export const dictate = {
  MODEL,
  LANGS,
  boot,
  loadModel,
  record,
  transcribe,
  to16k,
  wordsToText,
  ready: () => ({ worker: !!worker, model: modelLoaded }),
  onState: (fn) => { onState = fn; },
};

if (typeof window !== "undefined") window.__mdopenDictate = dictate;
