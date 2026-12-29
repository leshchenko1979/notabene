// tinyasr-client.js — on-device dictation for notabene.
//
// Speech recognition from https://github.com/dkaraush/tinyasr, running as
// WebAssembly in the page: audio never leaves the machine, and there is no
// server to run, which is what keeps notabene's "no infrastructure" rule intact.
//
// SINGLE-THREADED, deliberately. tinyasr's multi-thread build needs
// SharedArrayBuffer, which in turn needs COOP/COEP headers and a service worker
// to inject them on a static host — exactly the infrastructure notabene's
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
//
// LANGUAGE: a tinyasr session takes one language, and the model is en-ru-uk.
// tinylid — spoken language ID, same upstream wasm — picks it from the speech
// itself in its own worker; a confident answer that differs from the running
// language drops the session and replays the recording so far in the new one.

const CDN = "https://dkaraush.github.io/tinyasr";
const WASM_URL = CDN + "/web/tinyasr.wasm";
const VAD_URL = CDN + "/models/silero_vad.onnx.gz";
const PARA_URL = CDN + "/models/tinypar.tpar.gz"; // optional paragraph hints
const TINYLID_URL = CDN + "/models/tinylid.bin.gz"; // spoken language ID, 3.9 MB
const modelUrl = (file) => CDN + "/models/" + file + ".gz";

// sha256 of every file this client loads from the dictation origin (a personal
// GitHub Pages account), keyed by its path below CDN. The hash is over the
// bytes the loader CONSUMES — the four .gz files are inflated by ungz() before
// they reach the worker, so their digests are of the DECOMPRESSED bytes;
// tinyasr.wasm is not gzipped and is hashed as served. `size` is the byte count
// of those same consumed bytes. Written by scripts/pin.py; `pin.py --check`
// recomputes them from the origin and exits non-zero on drift.
const EXPECTED = {
  "web/tinyasr.wasm": { size: 885977, sha256: "feaf674f85b66ff80243397f3c10f103d5eef92ffae277490601ea45af2eb0e7" },
  "models/silero_vad.onnx.gz": { size: 2204103, sha256: "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31" },
  "models/tinypar.tpar.gz": { size: 809036, sha256: "0a1d94dd4580a67ba3a38946ff66681e2640bf02e411604410a12b6103896ac9" },
  "models/tinylid.bin.gz": { size: 4443098, sha256: "fd4535843d26625a3267b5ca269e145007c62188da718672930bb409653e64bc" },
  "models/en-ru-uk.tzf.gz": { size: 38257705, sha256: "78ab8bfdf294829dcc804ec9403283bb9ce4e69483ea59812c49ea5934b7ee69" },
};

const CFG = (typeof window !== "undefined" && window.NOTABENE_DICTATE) || {};
// Integrity checking is on by default: every fetched dictation asset is hashed
// and compared against EXPECTED before it is loaded, and a mismatch throws
// instead of running unverified wasm/weights. window.NOTABENE_DICTATE.integrity
// === false disables it (the same object as {lang, auto, model}); a file with
// no entry in EXPECTED — a CFG.model this release has not pinned — is passed
// through unchecked, because there is nothing to compare it against.
const INTEGRITY_ON = CFG.integrity !== false;
const MODEL = CFG.model || "en-ru-uk.tzf";
const LANGS = CFG.langs || ["en", "ru", "uk"];
// Auto-detect is the default. CFG.lang pins a language (no detection);
// CFG.auto === false turns detection off without naming one.
const AUTO = CFG.auto !== false && !CFG.lang;
const LANG0 = CFG.lang || "en";
// The last CONFIRMED language, remembered per document and used only as the
// language the next recording STARTS in. It is a hint, never a lock: auto-detect
// still runs, so an utterance in the other language switches back on its own —
// which is what makes alternating between languages work. Not written when the
// pin is explicit (`CFG.lang`). The unsure fallback DOES write it: for a
// language the model under-scores that is the only path that ever settles, and
// a wrong hint costs one replay, not a wrong transcript.
const LANGKEY = "notabene.lang";
function savedLang() {
  if (CFG.lang) return CFG.lang;
  try { return localStorage.getItem(LANGKEY) || LANG0; }
  catch (e) { return LANG0; } // storage disabled: behave as before
}
function saveLang(l) {
  if (CFG.lang) return;
  try { localStorage.setItem(LANGKEY, l); } catch (e) { /* nothing to do */ }
}
// Detect once the speech heard so far (pauses not counted) is this long, and
// take the top language when it is this sure. Later checks hear more and can
// still correct an earlier verdict.
const LID_AT = [[1, 0.85], [2, 0.75], [5, 0.6], [10, 0.6], [20, 0.6]];
// A confirmed language moves only on a clearly surer answer (no ru/uk flip-flop).
const LID_SURE = 0.8;
// At Stop an unsure answer replaces the running language only from this
// probability: upstream measured the top language right in 15-34% below it.
const LID_MOVE = 0.4;
// ...and a language the model never scores that high (Russian: 0.54-0.66 at
// every window, measured) is taken when the SAME top language holds for this
// many consecutive checkpoints, each at least LID_MOVE. One low spike is noise;
// two in a row on the same language is not — every English clip measured for
// this either stayed on English or changed its top language between checks.
const LID_AGREE = 2;

/** Fold one verdict into the "same top language twice" run.
 *  Returns {run, move} — `run` is the new state to keep on L, `move` the
 *  language to switch to (or null). Kept pure so the rule can be tested
 *  without a worker, a microphone or a real tinylid. */
function lidAgree(run, r, lang) {
  if (r.sure) return { run: null, move: null };
  const n = run && run.lang === r.lang ? run.n + 1 : 1;
  if (!LANGS.includes(r.lang) || r.p < LID_MOVE) return { run: null, move: null };
  const next = { lang: r.lang, n };
  if (n < LID_AGREE || r.lang === lang) return { run: next, move: null };
  return { run: next, move: r.lang };
}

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
// One session per utterance, on the streaming API. (tinyasr_file_* is not
// used: in this build it consumes the whole recording and commits zero words;
// see CLAUDE.md.) BEAM 1 (greedy): the library default is 4, ~20% slower in
// wasm, and a dictated note is not a transcript anyone grades.
function sess(lang) {
  const l = put(new TextEncoder().encode((lang || "en") + "\\0")), err = x.tinyasr_alloc(512);
  mem()[err] = 0;
  const s = x.tinyasr_session_new(MODELP, l[0], x.tinyasr_clock(), 1, 0, err, 512);
  const e = str(err);
  x.tinyasr_dealloc(err, 512); del(l);
  if (!s) throw new Error(e || "could not start recognition");
  return s;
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
    } else if (m.type === "start") {
      if (S) { x.tinyasr_session_free(S); S = 0; }
      S = sess(m.lang);
      SID = m.id;
      postMessage({ type: "started", id: SID });
    } else if (m.type === "replay") {
      // Auto-detect switched the language: the old session is dropped without
      // being finished, a new one is opened in the new language and hears the
      // recording so far. The events come back with reset: true so the live
      // text is replaced rather than appended to.
      if (S) { x.tinyasr_session_free(S); S = 0; }
      S = sess(m.lang);
      SID = m.id;
      const ev = [];
      for (const c of m.chunks) ev.push(...evs(withPcm(c, (p) => x.tinyasr_session_push(S, p, c.length))));
      postMessage({ type: "events", id: SID, reset: true, ev });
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
// The language-ID worker: tinylid lives in the SAME wasm the recognizer loads,
// but is its own instance with its own model blob. One thread, one predict at
// a time — the demo's helper-thread path is dropped (no SharedArrayBuffer).
// ---------------------------------------------------------------------------
const LID_WORKER_SRC = `
let x = null, MEM = null, H = 0, N = 0;
const mem = () => new Uint8Array(MEM.buffer);
function str(p) { if (!p) return null; const m = mem(); let e = p; while (m[e]) e++; return new TextDecoder().decode(m.slice(p, e)); }

onmessage = (ev) => {
  const m = ev.data;
  try {
    if (m.type === "init") {
      x = new WebAssembly.Instance(new WebAssembly.Module(m.wasm), { env: { now: () => performance.now() / 1000 } }).exports;
      MEM = x.memory;
      const b = new Uint8Array(m.model), p = x.tinylid_alloc(b.length);
      mem().set(b, p);
      H = x.tinylid_load(p, b.length);
      x.tinylid_dealloc(p, b.length);
      if (!H) throw new Error("could not load the language model");
      N = x.tinylid_num_languages(H);
      const langs = [];
      for (let i = 0; i < N; i++) langs.push(str(x.tinylid_language(H, i)));
      postMessage({ type: "ready", langs });
    } else if (m.type === "predict") {
      // 16 kHz mono; answers one probability per language (the order of
      // tinylid_language), null when the model refused the audio.
      const a = x.tinylid_alloc(m.x.length * 4), o = x.tinylid_alloc(N * 4);
      new Float32Array(MEM.buffer, a, m.x.length).set(m.x);
      const rc = x.tinylid_predict(H, a, m.x.length, 16000, 0, o);
      const probs = new Float32Array(MEM.buffer, o, N).slice();
      x.tinylid_dealloc(a, m.x.length * 4); x.tinylid_dealloc(o, N * 4);
      postMessage({ type: "probs", id: m.id, probs: rc === 0 ? probs : null });
    }
  } catch (err) { postMessage({ type: "error", text: String((err && err.stack) || err) }); }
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
let lidWasm = null; // a private copy of the wasm for the tinylid worker
let lid = null, lidLangs = null, lidLoading = null, lidSeq = 0;
const lidWait = {};

// The engine, VAD and models are 30+ MB and identical on every open. An HTTP
// cache entry that size is revalidated or evicted, so each `nb` call used to
// download them again; CacheStorage is not, and it survives across opens of
// different rendered files (one `file://` origin) in the user's own profile.
const CACHE = "nb-assets-v1";
const HAVE_CACHE = typeof caches !== "undefined";

async function fromCache(url) {
  if (!HAVE_CACHE) return null;
  try {
    const c = await caches.open(CACHE);
    const hit = await c.match(url);
    return hit ? await hit.arrayBuffer() : null;
  } catch (e) { return null; } // an opaque or read-only store: just download it
}

async function toCache(url, buf) {
  if (!HAVE_CACHE) return;
  try {
    const c = await caches.open(CACHE);
    await c.put(url, new Response(buf));
  } catch (e) { /* out of quota: the next open downloads again, nothing breaks */ }
}

/** Sniff the gzip magic and inflate, so callers see plain bytes either way. */
function ungz(b) {
  const t = new Uint8Array(b, 0, Math.min(2, b.byteLength));
  if (t[0] !== 0x1f || t[1] !== 0x8b) return Promise.resolve(b);
  return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
}

/** hex sha256 of a buffer, via WebCrypto (crypto.subtle needs a secure context). */
async function sha256hex(buf) {
  if (typeof crypto === "undefined" || !crypto.subtle) {
    var err = new Error("dictation asset integrity check needs crypto.subtle (a secure context); refusing the unverified load — set window.NOTABENE_DICTATE = {integrity: false} to disable the check");
    err.integrity = true;
    throw err;
  }
  const d = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * Refuse bytes whose size or sha256 differs from EXPECTED (the bytes the loader
 * consumes — decompressed, for the .gz files). Also fails closed when
 * crypto.subtle is missing and the check is on. A URL with no EXPECTED entry is
 * returned untouched: that is a CFG.model this release has not pinned.
 */
async function verifyDigest(rel, buf, want) {
  const size = buf.byteLength;
  const actual = await sha256hex(buf);
  if (size !== want.size || actual !== want.sha256) {
    const err = new Error(
      "integrity check failed after fetch for " + rel +
      ": expected sha256 " + want.sha256 + " (" + want.size + " bytes), got " +
      actual + " (" + size + " bytes). Refusing to load it. Set " +
      "window.NOTABENE_DICTATE = {integrity: false} to disable this check, or " +
      "re-pin the hashes with skills/notabene/scripts/pin.py."
    );
    err.integrity = true;
    throw err;
  }
  return buf;
}

async function verifyAsset(url, buf) {
  if (!INTEGRITY_ON) return buf;
  const rel = url.startsWith(CDN + "/") ? url.slice(CDN.length + 1) : url;
  const want = Object.prototype.hasOwnProperty.call(EXPECTED, rel) ? EXPECTED[rel] : null;
  if (!want) return buf;
  return verifyDigest(rel, buf, want);
}

/** Drop a cache entry whose bytes failed verification, so the next load re-downloads. */
async function evictCache(url) {
  if (!HAVE_CACHE) return;
  try {
    const c = await caches.open(CACHE);
    if (c.delete) await c.delete(url);
  } catch (e) { /* nothing to do: verification still failed, and threw */ }
}

/** Read `url` through CacheStorage; progress fires once, instantly, on a hit. */
async function fetchMaybeGz(url, onProgress) {
  const hit = await fromCache(url);
  if (hit) {
    if (onProgress) onProgress(hit.byteLength, hit.byteLength);
    const plain = await ungz(hit);
    try {
      return await verifyAsset(url, plain);
    } catch (e) {
      // A cached copy that fails its sha256 is stale, not fatal: evict it and
      // fall through to the network below rather than throwing. After a re-pin
      // or an origin move the FIRST press would otherwise fail and the user
      // would have to press again for no reason they can see.
      await evictCache(url);
    }
  }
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
  const plain = await ungz(b);
  // Verify BEFORE caching: unverified bytes must never enter CacheStorage, or a
  // failed check would poison every later load.
  await verifyAsset(url, plain);
  await toCache(url, b);
  return plain;
}

// State messages are objects: { phase, text, done?, total? }. `phase` is
// "engine" | "model"; the model phase carries download progress in wire bytes
// once Content-Length is known.
function say(msg) { if (onState) onState(msg); }

// ---- language auto-detect (tinylid) --------------------------------------
// The model blob is fetched lazily, in the background, after the engine has
// booted: it is not part of the download progress and never blocks a first
// dictation. Until it is loaded detect() answers null and the language stays
// what it was.
function lidBoot() {
  if (lidLoading) return lidLoading;
  lidLoading = (async () => {
    if (!lidWasm) throw new Error("no wasm to give the language-ID worker");
    // Fetch first, so a failed download leaves the wasm copy in place for the
    // retry the next press makes; the worker gets a copy of it as well.
    const model = await fetchMaybeGz(TINYLID_URL);
    const src = URL.createObjectURL(new Blob([LID_WORKER_SRC], { type: "text/javascript" }));
    const w = new Worker(src);
    URL.revokeObjectURL(src);
    await new Promise((res, rej) => {
      w.onerror = (e) => rej(new Error(e.message || "the language-ID worker failed"));
      w.onmessage = (ev) => {
        const m = ev.data;
        if (m.type === "ready") { lidLangs = m.langs; res(); }
        else if (m.type === "probs") { const f = lidWait[m.id]; if (f) { delete lidWait[m.id]; f(m.probs); } }
        else if (m.type === "error") {
          // a failed predict must not leave a verdict pending forever
          for (const k in lidWait) { const f = lidWait[k]; delete lidWait[k]; f(null); }
          rej(new Error(m.text));
        }
      };
      w.postMessage({ type: "init", wasm: lidWasm.slice(0), model }, [model]);
    });
    lid = w;
    return w;
  })().catch((err) => { lidLoading = null; throw err; });
  return lidLoading;
}

// Top language and its probability for 16 kHz audio, or null (not loaded yet,
// or the model refused the audio).
function detect(x) {
  if (!lid || !lidLangs) return Promise.resolve(null);
  const id = ++lidSeq;
  return new Promise((res) => {
    lidWait[id] = (probs) => {
      if (!probs) return res(null);
      const top = [...probs].map((p, i) => ({ lang: lidLangs[i], p })).sort((a, b) => b.p - a.p).slice(0, 5);
      res({ lang: top[0].lang, p: top[0].p, top });
    };
    lid.postMessage({ type: "predict", id, x }, [x.buffer]);
  });
}

// Only the speech, as upstream's demo does it: 30 ms frames louder than the
// mic's own noise floor (+12 dB, at least -55 dBFS), plus 200 ms around them.
// Pauses and room noise never reach tinylid.
//
// A recording with no pause anywhere breaks that rule: its p10 floor is as loud
// as its speech, so `floor + 12 dB` sits above the LOUDEST frame and every frame
// is dropped — 11 of 640 real Russian notes came out as 0.00 s of speech this
// way, which costs them both the language verdict and any audio at all. Only
// when the primary rule keeps less than MIN_SPEECH, the clip is speech-loud and
// not flat, fall back to the same idea measured against the clip itself: the
// frames above its own median. Silence, steady room tone and white noise have
// no such span (`peak - p10` under SPAN_MIN) and stay dropped.
const ABOVE_FLOOR = 12; // dB over the clip's p10 floor
const FLOOR_MIN = -55; // dBFS: never call anything below this speech
const SPAN_MIN = 6; // dB between p10 and the loudest frame: less is a flat clip
const PEAK_MIN = -45; // dBFS: the loudest frame must be speech-loud
const MIN_SPEECH = 0.5 * 16000; // samples: under this there is nothing to measure
function speechOnly(a) {
  const hop = 480, nf = Math.floor(a.length / hop);
  if (!nf) return a.subarray(0, 0);
  const db = new Float32Array(nf);
  for (let f = 0; f < nf; f++) {
    let e = 0;
    for (let i = f * hop; i < (f + 1) * hop; i++) e += a[i] * a[i];
    db[f] = 10 * Math.log10(e / hop + 1e-12);
  }
  const sorted = [...db].sort((x, y) => x - y);
  const floor = sorted[Math.floor(nf * 0.1)], pad = Math.round(0.2 / 0.03);
  // A frame above `thr` is speech, plus 200 ms of context around it.
  const mark = (thr) => {
    const k = new Uint8Array(nf);
    for (let f = 0; f < nf; f++) if (db[f] > thr) for (let g = Math.max(0, f - pad); g <= Math.min(nf - 1, f + pad); g++) k[g] = 1;
    let n = 0;
    for (let f = 0; f < nf; f++) n += k[f];
    return { k, n };
  };
  let { k: keep, n: kept } = mark(Math.max(floor + ABOVE_FLOOR, FLOOR_MIN));
  // No quiet region anywhere (see above): measure the clip against itself.
  if (kept * hop < MIN_SPEECH && sorted[nf - 1] > PEAK_MIN && sorted[nf - 1] - floor >= SPAN_MIN) {
    ({ k: keep, n: kept } = mark(sorted[nf >> 1]));
  }
  const out = new Float32Array(kept * hop);
  let o = 0;
  for (let f = 0; f < nf; f++) if (keep[f]) { out.set(a.subarray(f * hop, (f + 1) * hop), o); o += hop; }
  return out;
}

// tinylid on the first `sec` s of speech of x: {lang, p, sure} when it is that
// sure (and not "other"), null when it is not sure, undefined when there is
// not that much speech yet.
async function verdict(x, sec, minP) {
  const sp = speechOnly(x);
  if (sp.length < sec * 16000) return undefined;
  return score(sp.slice(0, sec * 16000), minP);
}

// The same, on audio that is already speech-only (and already windowed).
async function score(sp, minP) {
  const r = await detect(sp);
  if (r) r.sure = r.p >= minP && r.lang !== "other";
  return r;
}

/** Boot the engine (WASM + VAD). Idempotent; safe to call concurrently. */
function boot() {
  if (booting) return booting;
  booting = (async () => {
    say({ phase: "engine", text: "Loading the speech engine…" });
    const [wasm, vad, para] = await Promise.all([
      fetchMaybeGz(WASM_URL), // not gzipped: the sniffer passes it through
      fetchMaybeGz(VAD_URL),
      fetchMaybeGz(PARA_URL).catch((err) => {
        // The paragraph hints are optional, but a hash mismatch is not: let an
        // integrity failure out instead of silently loading unverified bytes.
        if (err && err.integrity) throw err;
        return null;
      }),
    ]);
    // postMessage transfers the buffer to the recognizer's worker; tinylid
    // needs its own instance of the same module, so keep a copy for it.
    if (AUTO) lidWasm = wasm.slice(0);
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
      if (m.type === "events") live.events(m.ev, !!m.reset);
      else if (m.type === "stopped") live.stopped();
      else if (m.type === "error") live.fail(new Error(m.text));
    };
    worker = w;
    if (AUTO) lidBoot().catch((err) => console.warn("tinylid: " + (err && err.message ? err.message : err)));
    return w;
  })().catch((err) => { booting = null; throw err; });
  return booting;
}

/** Download + load the model. Idempotent; concurrent callers share one download. */
function loadModel() {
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
function wordsToText(words) {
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
async function listen(lang, onText) {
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
    lang: lang || savedLang(), // the running language: tinylid may switch it
    rec: [], // every 16 kHz chunk heard, so a switch can replay the utterance
    step: 0, // next LID_AT threshold, by speech heard
    busy: false, // a verdict is in flight
    confirmed: false, // tinylid already confirmed the running language
    switching: false, // a replay is in flight: the next reset replaces the text
    ready: false, // the session exists in the worker
    words: [], // settled by `commit` / `replace`
    open: [], // in-flight guess: the tail of what the model thinks it hears
    tail: [],
    dead: false,
    text: "",
    events(ev, reset) {
      // A replay into a new session answers with reset: the words so far were
      // recognized in the old language and are replaced wholesale.
      if (reset) { L.words = []; L.open = []; L.tail = []; L.switching = false; }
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
    L.rec.push(chunk.slice()); // kept for replay; push transfers the original
    push(chunk);
    autoStep();
  }

  // ---- auto-detect (tinylid) ---------------------------------------------
  // One verdict at a time, at the LID_AT points of SPEECH heard. A confident
  // answer that differs from the running language drops the session and
  // replays the recording so far into a new one in that language.
  function joinRec() {
    const x = new Float32Array(L.rec.reduce((a, c) => a + c.length, 0));
    let k = 0;
    for (const c of L.rec) { x.set(c, k); k += c.length; }
    return x;
  }
  let lidAt = 0; // recording length when a verdict was last computed
  function autoStep() {
    if (!AUTO || !L.ready || L.busy || L.switching || L.step >= LID_AT.length) return;
    if (!lid || !lidLangs) return; // tinylid still loading: keep the default, keep checking
    const [sec, minP] = LID_AT[L.step];
    const n = L.rec.reduce((a, c) => a + c.length, 0);
    if (n < sec * 16000 || n - lidAt < 1600) return; // 100 ms granularity
    lidAt = n;
    L.busy = true;
    const x = joinRec();
    verdict(x, sec, minP).then((r) => {
      L.busy = false;
      if (L.dead) return;
      // Not that much speech yet (pauses do not count): look again once half a
      // second more has been heard, rather than on every chunk.
      if (r === undefined) { lidAt = n + 8000; return; }
      if (!r) return; // the model refused the audio: try again next time
      L.step++;
      if (!r.sure) {
        // Russian never is, so a language that keeps coming top is also taken
        // — see LID_AGREE. Anything else resets the run.
        const d = lidAgree(L.lidRun, r, L.lang);
        L.lidRun = d.run;
        if (!d.move) return;
        L.confirmed = true;
        saveLang(d.move);
        switchLang(d.move);
        return;
      }
      L.lidRun = null;
      if (!LANGS.includes(r.lang)) return; // the model cannot decode it: stay put
      if (r.lang === L.lang) { L.confirmed = true; saveLang(r.lang); return; }
      if (L.confirmed && r.p < LID_SURE) return;
      L.confirmed = true;
      saveLang(r.lang);
      switchLang(r.lang);
    }).catch(() => { L.busy = false; });
  }
  function switchLang(l) {
    if (L.dead || !L.wk || l === L.lang) return;
    L.lidRun = null;
    L.lang = l;
    L.switching = true;
    const chunks = L.rec.map((c) => c.slice());
    L.wk.postMessage({ type: "replay", id: L.id, lang: l, chunks }, chunks.map((c) => c.buffer));
  }
  // At Stop: tinylid on all the speech heard (0.5-30 s), unless a check while
  // recording already confirmed the language.
  async function finalCheck() {
    if (!AUTO || L.confirmed || !L.rec.length || !lid || !lidLangs) return;
    // Only the last 30 s of speech: tinylid's window is finite, so a dictation
    // longer than that scores its tail instead of giving up (upstream returns
    // here, which leaves any long Russian utterance untranslated forever).
    const sp = speechOnly(joinRec());
    const sec = sp.length / 16000;
    if (sec < 0.5) return;
    const r = await score(sec > 30 ? sp.slice(sp.length - 30 * 16000) : sp, 0.6);
    if (!r) return;
    if (r.sure) {
      if (!LANGS.includes(r.lang) || r.lang === L.lang) { if (LANGS.includes(r.lang)) saveLang(r.lang); return; }
      L.confirmed = true;
      saveLang(r.lang);
      switchLang(r.lang);
      return;
    }
    // Not sure (a short phrase, or noise): the likeliest language, unless that
    // is little more than a guess (LID_MOVE); then the recording stays in the
    // language it was recognized in.
    const t = r.top.find((t) => LANGS.includes(t.lang) && t.p >= LID_MOVE);
    if (t && t.lang !== L.lang) { L.confirmed = true; saveLang(t.lang); switchLang(t.lang); }
  }

  let begin = null;
  async function stop() {
    if (mic) mic.sink = null; // stop feeding; the track stays open for the next press
    if (begin) await begin.catch(() => {}); // flush what was queued before finishing
    if (!L.dead) await finalCheck().catch(() => {});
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
    if (AUTO && !lid && !lidLoading) lidBoot().catch(() => {}); // a failed background boot retries here
    wk.postMessage({ type: "start", id: L.id, lang: L.lang });
    for (const c of q) wk.postMessage({ type: "audio", x: c }, [c.buffer]);
    q.length = 0;
    w = wk;
    L.ready = true;
    autoStep();
  })();
  begin.catch((err) => L.fail(err));

  return { stop };
}

const dictate = {
  MODEL,
  LANGS,
  AUTO,
  LID_AT,
  boot,
  loadModel,
  listen,
  wordsToText,
  ready: () => ({
    worker: !!worker,
    model: modelLoaded,
    mic: !!(mic && mic.stream),
    lid: !!lidLangs,
    lang: live ? live.lang : null,
  }),
  onState: (fn) => { onState = fn; },
  // Internals the node tests drive directly (no DOM, no worker, no network):
  // the cache layer and the remembered language. Not used by the page.
  __test: { CACHE, fromCache, toCache, fetchMaybeGz, ungz, savedLang, saveLang, LANG0, lidAgree, LID_AGREE, LID_MOVE, LANGS, speechOnly, EXPECTED, INTEGRITY_ON, sha256hex, verifyDigest, verifyAsset },
};
window.__notabeneDictate = dictate;
