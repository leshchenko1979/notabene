// tinyasr-client.mjs — on-device dictation for mdopen.
//
// Speech recognition from https://github.com/dkaraush/tinyasr, running as
// WebAssembly in the page: audio never leaves the machine, and there is no
// server to run, which is what keeps mdopen's "no infrastructure" rule intact.
//
// SINGLE-THREADED, deliberately. tinyasr's multi-thread build needs
// SharedArrayBuffer, which in turn needs COOP/COEP headers and a service worker
// to inject them on a static host — exactly the infrastructure mdopen's
// CLAUDE.md refuses. One thread costs speed, not correctness.
//
// LIVE: the microphone is read at the device's own rate by an AudioWorklet that
// resamples to 16 kHz and posts 40 ms pieces; each piece is pushed into an open
// tinyasr session (the streaming API), which answers with settled words and an
// in-flight partial. So text appears in the composer while you speak, and one
// utterance is one start -> chunks -> stop cycle.
//
// Models are fetched on first use (~33 MB model, plus WASM and VAD) straight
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
let x = null, MEM = null, MODELP = null, VAD = null, PARA = null, S = 0, SID = 0;
const mem = () => new Uint8Array(MEM.buffer);
function str(p) { if (!p) return null; const m = mem(); let e = p; while (m[e]) e++; return new TextDecoder().decode(m.slice(p, e)); }
function put(bytes) { const p = x.tinyasr_alloc(bytes.length); mem().set(bytes, p); return [p, bytes.length]; }
function del(a) { if (a) x.tinyasr_dealloc(a[0], a[1]); }
function withPcm(a, f) {
  const p = x.tinyasr_alloc(a.length * 4);
  new Float32Array(MEM.buffer, p, a.length).set(a);
  try { return f(p); } finally { x.tinyasr_dealloc(p, a.length * 4); }
}
// the library answers with a JSON array of events; a null pointer is an empty one
const evs = (raw) => { const s = str(raw); return s ? JSON.parse(s) : []; };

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
    } else if (m.type === "start") {
      // One session per utterance, on the streaming API. (tinyasr_file_* is
      // not used: in this build it consumes the whole recording and commits
      // zero words; see CLAUDE.md.)
      //
      // BEAM 1 (greedy): the library default is 4, ~20% slower in wasm, and a
      // dictated note is not a transcript anyone grades.
      if (S) { x.tinyasr_session_free(S); S = 0; }
      const l = put(new TextEncoder().encode((m.lang || "en") + "\\0")), err = x.tinyasr_alloc(512);
      mem()[err] = 0;
      S = x.tinyasr_session_new(MODELP, l[0], x.tinyasr_clock(), 1, 0, err, 512);
      const e = str(err);
      x.tinyasr_dealloc(err, 512); del(l);
      if (!S) throw new Error(e || "could not start recognition");
      SID = m.id;
      postMessage({ type: "started", id: SID });
    } else if (m.type === "audio") {
      // Event shapes: {type:"partial", open, tail} is the in-flight guess,
      // {type:"commit", words} settles it, {type:"replace", words} rewrites the
      // utterance so far, {type:"eou", at, p} carries punctuation only.
      if (S) postMessage({ type: "events", id: SID, ev: evs(withPcm(m.x, (p) => x.tinyasr_session_push(S, p, m.x.length))) });
    } else if (m.type === "stop") {
      if (S) {
        postMessage({ type: "events", id: SID, ev: evs(x.tinyasr_session_finish(S)) });
        x.tinyasr_session_free(S); S = 0;
      }
      postMessage({ type: "stopped", id: SID });
      SID = 0;
    }
  } catch (err) { postMessage({ type: "error", id: SID, text: String((err && err.stack) || err) }); }
};
`;

// ---------------------------------------------------------------------------
// Microphone. One AudioContext and one MediaStream for the life of the page:
// calling getUserMedia on every Dictate press is what makes Chrome re-ask.
// Note the grant is per origin — over http://localhost Chrome remembers it
// across opens, over file:// it forgets it every time (and the fake-device
// test only works over http anyway).
// ---------------------------------------------------------------------------
// The worklet resamples the device rate to 16 kHz (3-tap average, then linear
// interpolation) and posts 640-sample (40 ms) pieces. The AudioContext is
// created at the device rate on purpose: a 16 kHz context on a 48 kHz input
// gives silence on some setups.
const MIC_PROC = `
class P extends AudioWorkletProcessor {
  constructor() { super(); this.r = sampleRate / 16000; this.t = 0; this.p = 0; this.q = 0; this.o = []; }
  process(i) {
    const c = i[0][0];
    if (!c) return true;
    const r = this.r, n = c.length, x = new Float32Array(n);
    for (let j = 0; j < n; j++) {
      const a = j > 0 ? c[j - 1] : this.p, b = c[j], d = j + 1 < n ? c[j + 1] : c[j];
      x[j] = r >= 2 ? (a + b + d) / 3 : b;
    }
    let t = this.t;
    while (t < n - 1) {
      const k = Math.floor(t), f = t - k, a = k < 0 ? this.q : x[k];
      this.o.push(a + (x[k + 1] - a) * f);
      t += r;
    }
    this.t = t - n; this.p = c[n - 1]; this.q = x[n - 1];
    if (this.o.length >= 640) { const o = Float32Array.from(this.o); this.o = []; this.port.postMessage(o, [o.buffer]); }
    return true;
  }
}
registerProcessor("mic16k", P);
`;

let mic = null; // { ctx, node, stream, src, sink, raw }

// (Re)acquires the stream and points it at the worklet. `raw` first: the model
// was trained on unprocessed audio; if 2 s of it are silent, micFallback flips
// this and the browser's own gain/noise processing is used instead.
async function micStream() {
  if (mic.stream) mic.stream.getTracks().forEach((t) => t.stop());
  if (mic.src) mic.src.disconnect();
  mic.stream = await navigator.mediaDevices.getUserMedia({
    audio: mic.raw
      ? { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
      : { channelCount: 1 },
  });
  mic.src = mic.ctx.createMediaStreamSource(mic.stream);
  mic.src.connect(mic.node);
}

async function micOpen(sink) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("this page cannot reach a microphone (needs https or localhost)");
  }
  if (!mic) {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const ctx = new Ctx();
    if (!ctx.audioWorklet) throw new Error("this browser has no AudioWorklet, so it cannot stream a microphone");
    // A data: URL, not a blob: — Chromium refuses a blob worklet module over
    // file://, and `md` opens the rendered page that way.
    await ctx.audioWorklet.addModule("data:text/javascript;charset=utf-8," + encodeURIComponent(MIC_PROC));
    const node = new AudioWorkletNode(ctx, "mic16k");
    mic = { ctx, node, stream: null, src: null, sink: null, raw: true, probed: false };
    node.port.onmessage = (ev) => { if (mic && mic.sink) mic.sink(ev.data); };
  }
  mic.sink = sink;
  // A track that ended (device unplugged, or the user stopped it from the
  // browser's toolbar) is the one case where we ask again.
  if (!mic.stream || mic.stream.getAudioTracks().every((t) => t.readyState !== "live")) await micStream();
  if (mic.ctx.state === "suspended") await mic.ctx.resume();
  return mic;
}

// ---------------------------------------------------------------------------
// Main thread
// ---------------------------------------------------------------------------
let worker = null;
let booting = null;
let modelLoading = null;
let modelLoaded = false;
let live = null; // the utterance in progress
let liveSeq = 0;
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
// "engine" | "model"; the model phase carries download progress in wire bytes
// once Content-Length is known.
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
      if (!live) return;
      // Replies carry the session id so a "stopped" from the utterance that just
      // ended cannot resolve the one that replaced it.
      if (m.id !== undefined && m.id !== live.id) return;
      if (m.type === "events") live.events(m.ev);
      else if (m.type === "stopped") live.stopped();
      else if (m.type === "error") live.fail(new Error(m.text));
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
      say({ phase: "model", text: "Downloading the speech model (~33 MB)…", done: 0, total: 0 });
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

/**
 * Listen on the microphone and transcribe as it is spoken.
 *
 * Resolves (once the mic is open) to { stop() -> Promise<string> } — `stop`
 * ends the utterance, flushes what tinyasr is still holding back, and resolves
 * with the final text. `onText(text)` is called on every update, with the
 * settled words followed by the in-flight guess.
 *
 * Audio spoken before the model has finished downloading is queued (40 ms
 * chunks) and pushed into the session the moment it is ready, so the first
 * seconds of an utterance are not lost while ~33 MB arrives — the fetch starts
 * on the press, in parallel with the permission prompt.
 */
export async function listen(lang, onText) {
  // One utterance at a time. A previous one can still be unwinding (its
  // composer was closed mid-flight, so its stop() was fired and the worker has
  // not answered yet): end it and wait, rather than refusing the new press.
  if (live) await live.stopNow().catch(() => {});
  const ready = loadModel(); // started before the prompt: it is the slow step
  ready.catch(() => {}); // awaited below; the error is reported then

  let resolve, reject;
  const done = new Promise((res, rej) => { resolve = res; reject = rej; });
  done.catch(() => {});

  const L = {
    id: ++liveSeq,
    words: [], // settled by `commit` / `replace`
    open: [], // in-flight guess: the tail of what the model thinks it hears
    tail: [],
    dead: false,
    text: "",
    events(ev) {
      for (const e of ev) {
        if (e.type === "commit" && e.words) { L.words.push(...e.words); L.open = []; L.tail = []; }
        else if (e.type === "replace" && e.words) { L.words.splice(0, L.words.length, ...e.words); L.open = []; L.tail = []; }
        else if (e.type === "partial") { L.open = e.open || []; L.tail = e.tail || []; }
      }
      L.text = wordsToText(L.words.concat(L.open, L.tail));
      if (onText) onText(L.text);
    },
    stopped() {
      if (L.dead) return;
      L.dead = true;
      if (live === L) live = null;
      resolve(L.text);
    },
    fail(err) {
      if (L.dead) return;
      L.dead = true;
      if (live === L) live = null;
      reject(err);
    },
  };
  live = L;

  const q = []; // chunks heard before the session exists
  let w = null;
  function push(chunk) {
    if (w) w.postMessage({ type: "audio", x: chunk }, [chunk.buffer]);
    else q.push(chunk);
  }
  // 2 s of (near) silence out of the raw microphone: some setups only deliver
  // sound with the browser's own processing. Ask again that way — once per
  // page, not per utterance: re-acquiring the stream mid-note would cost a
  // second getUserMedia for a mic that was working all along.
  let heard = 0, peak = 0;
  function sink(chunk) {
    if (mic.raw && !mic.probed) {
      for (const v of chunk) peak = Math.max(peak, Math.abs(v));
      heard += chunk.length;
      if (heard >= 32000) {
        mic.probed = true;
        if (peak < 0.001) {
          mic.raw = false;
          micStream().catch(() => {});
        }
      }
    }
    push(chunk);
  }

  let begin = null;
  async function stop() {
    if (mic) mic.sink = null; // stop feeding; the track stays open for the next press
    if (begin) await begin.catch(() => {}); // flush what was queued before finishing
    if (!L.dead && L.wk) L.wk.postMessage({ type: "stop" });
    return done;
  }
  L.stopNow = stop;

  try {
    await micOpen(sink);
  } catch (err) {
    L.fail(err);
    throw err;
  }

  begin = (async () => {
    const wk = await boot();
    await ready;
    if (L.dead) return;
    L.wk = wk;
    wk.postMessage({ type: "start", id: L.id, lang: lang || "en" });
    for (const c of q) wk.postMessage({ type: "audio", x: c }, [c.buffer]);
    q.length = 0;
    w = wk;
  })();
  begin.catch((err) => L.fail(err));

  return { stop };
}

export const dictate = {
  MODEL,
  LANGS,
  boot,
  loadModel,
  listen,
  wordsToText,
  ready: () => ({ worker: !!worker, model: modelLoaded, mic: !!(mic && mic.stream) }),
  onState: (fn) => { onState = fn; },
};

if (typeof window !== "undefined") window.__mdopenDictate = dictate;
