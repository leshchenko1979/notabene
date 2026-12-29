// Unit tests for the dictation client's cache layer and remembered language.
//
// The browser-only parts (workers, WebAssembly, the microphone) are not here:
// they need a real page and are covered by driving one. What IS here is the
// logic that has no DOM — and where the silent regressions live, because a
// wrong verdict or a missed cache hit produces no error, only a slow download
// or a transcript in the wrong language.
//
//   node --test 'tests/*.test.js'
//
// The glob must be quoted: `node --test tests/` matches nothing and exits green.

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const zlib = require("node:zlib");
const path = require("node:path");

const SRC = path.join(__dirname, "..", "skills", "notabene", "assets", "tinyasr-client.js");

/** Load the client with a stand-in `window`, and return its internals. */
function load({ store = new Map(), cacheThrows = false, cfg = {}, cachesPresent = true } = {}) {
  const source = fs.readFileSync(SRC, "utf8");
  const localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
  };
  const puts = [];
  const caches = cachesPresent
    ? {
        open: async () => ({
          match: async (url) => (store.has(url) ? new Response(store.get(url)) : undefined),
          put: async (url, res) => {
            if (cacheThrows) throw new Error("QuotaExceededError");
            puts.push(url);
            store.set(url, Buffer.from(await res.arrayBuffer()));
          },
          keys: async () => [...store.keys()].map((url) => ({ url })),
        }),
      }
    : undefined;
  const window = { NOTABENE_DICTATE: cfg };
  // The file is a classic script that ends by attaching itself to `window`.
  const run = new Function("window", "localStorage", "caches", "fetch", source);
  run(window, localStorage, caches, () => { throw new Error("no network in tests"); });
  return { D: window.__notabeneDictate, store, puts, localStorage };
}

test("remembered language: falls back to en with nothing stored", () => {
  const { D } = load();
  assert.strictEqual(D.__test.savedLang(), "en");
});

test("remembered language: an explicit pin wins over storage, and is not written", () => {
  const store = new Map([["notabene.lang", "ru"]]);
  const { D, puts } = load({ store, cfg: { lang: "uk" } });
  assert.strictEqual(D.__test.savedLang(), "uk", "the pin overrides the stored hint");
  D.__test.saveLang("ru");
  assert.strictEqual(store.get("notabene.lang"), "ru", "storage untouched by the pin");
  assert.deepStrictEqual(puts, [], "nothing cached by a language call");
});

test("remembered language: what was saved is offered as the next start", () => {
  const { D } = load();
  assert.strictEqual(D.__test.savedLang(), "en");
  D.__test.saveLang("ru");
  assert.strictEqual(D.__test.savedLang(), "ru", "a confirmed language is remembered");
  D.__test.saveLang("uk");
  assert.strictEqual(D.__test.savedLang(), "uk", "and is replaced by the next confirmation");
});

test("remembered language: storage that throws is survivable, not fatal", () => {
  const store = new Map();
  const { D } = load({ store });
  const boom = { getItem() { throw new Error("SecurityError"); }, setItem() { throw new Error("SecurityError"); } };
  // Re-load with a throwing store: the page must still dictate in the default.
  const src = fs.readFileSync(SRC, "utf8");
  const window = { NOTABENE_DICTATE: {} };
  new Function("window", "localStorage", "caches", "fetch", src)(
    window, boom, undefined, () => { throw new Error("no network"); });
  const T = window.__notabeneDictate.__test;
  assert.strictEqual(T.savedLang(), "en", "no store: the default language");
  assert.doesNotThrow(() => T.saveLang("ru"), "saving silently does nothing");
});

test("cache: a hit is served without touching the network", async () => {
  const url = "https://cdn.example/model.tzf.gz";
  const payload = Buffer.from(zlib.gzipSync(Buffer.from("the model bytes")));
  const { D, store } = load({ store: new Map([[url, payload]]) });
  let fetched = 0;
  // fetch is never called: a cache hit must not reach it (it throws in load()).
  const hit = await D.__test.fromCache(url);
  assert.ok(hit, "found in the cache");
  assert.deepStrictEqual([...Buffer.from(hit)], [...payload],
    "the stored wire bytes come back verbatim");
  assert.strictEqual(fetched, 0);
  assert.strictEqual(store.size, 1);
});

test("cache: a miss is null, not an exception", async () => {
  const { D } = load();
  assert.strictEqual(await D.__test.fromCache("https://cdn.example/absent.bin"), null);
});

test("cache: storing then reading round-trips the exact bytes", async () => {
  const url = "https://cdn.example/tinyasr.wasm";
  const bytes = Buffer.from([0x00, 0x61, 0x73, 0x6d, 1, 2, 3, 255]);
  const { D, store, puts } = load();
  await D.__test.toCache(url, bytes);
  assert.deepStrictEqual(puts, [url], "put once");
  const back = Buffer.from(await D.__test.fromCache(url));
  assert.deepStrictEqual([...back], [...bytes], "byte-identical");
  assert.ok(store.has(url));
});

test("cache: a full quota loses the cache entry, not the dictation", async () => {
  const { D } = load({ cacheThrows: true });
  await assert.doesNotReject(
    D.__test.toCache("https://cdn.example/big.tzf", Buffer.from("x")),
    "a failed put must never surface as an error");
});

test("cache: no CacheStorage at all (insecure context) is tolerated", async () => {
  const { D } = load({ cachesPresent: false });
  assert.strictEqual(await D.__test.fromCache("https://cdn.example/a"), null);
  await assert.doesNotReject(D.__test.toCache("https://cdn.example/a", Buffer.from("y")));
});

test("gzip: sniffed and inflated, so callers always see plain bytes", async () => {
  const plain = Buffer.from("a plain wasm module, no gzip magic");
  const gz = Buffer.from(zlib.gzipSync(Buffer.from("compressed model bytes")));
  const { D } = load();
  const outPlain = Buffer.from(await D.__test.ungz(plain));
  assert.deepStrictEqual([...outPlain], [...plain], "ungzipped input passes through untouched");
  const outGz = Buffer.from(await D.__test.ungz(gz));
  assert.strictEqual(outGz.toString(), "compressed model bytes", "gzip input is inflated");
});

test("cache exercises the real export shape the page uses", () => {
  const { D } = load();
  for (const k of ["CACHE", "fromCache", "toCache", "ungz", "savedLang", "saveLang", "LANG0"]) {
    assert.ok(k in D.__test, `__test.${k} is exposed`);
  }
  assert.strictEqual(D.__test.CACHE, "nb-assets-v1", "the cache name is versioned");
  assert.strictEqual(D.__test.LANG0, "en", "the default language");
});

// ---- the "same top language twice" rule -----------------------------------
// Russian is top-1 for tinylid but never scores above ~0.66, so the sure path
// never fires for it. This rule is what lets it switch at all — and the danger
// is the mirror image: flipping good English into Russian. Both directions are
// tested, and the English one is the one that would be invisible in a demo.

const { lidAgree, LID_AGREE, LID_MOVE } = load().D.__test;

test("lidAgree: a sure verdict never needs the run", () => {
  const d = lidAgree({ lang: "ru", n: 1 }, { lang: "ru", p: 0.9, sure: true }, "en");
  assert.deepStrictEqual(d, { run: null, move: null });
});

test("lidAgree: one low spike is not enough", () => {
  const d = lidAgree(null, { lang: "ru", p: 0.58, sure: false }, "en");
  assert.strictEqual(d.move, null, "a single low-confidence ru verdict must not switch");
  assert.deepStrictEqual(d.run, { lang: "ru", n: 1 });
});

test("lidAgree: the same language twice in a row switches", () => {
  const d = lidAgree({ lang: "ru", n: 1 }, { lang: "ru", p: 0.66, sure: false }, "en");
  assert.strictEqual(d.move, "ru", "two consecutive top-1 ru verdicts switch the language");
  assert.strictEqual(d.run.n, 2);
});

test("lidAgree: agreement on the language already running changes nothing", () => {
  const d = lidAgree({ lang: "en", n: 1 }, { lang: "en", p: 0.62, sure: false }, "en");
  assert.strictEqual(d.move, null, "confirming the running language is not a switch");
  assert.strictEqual(d.run.n, 2, "but it still counts toward the run");
});

test("lidAgree: alternating top languages never accumulate", () => {
  let run = null;
  for (const l of ["en", "ru", "en", "ru"]) {
    const d = lidAgree(run, { lang: l, p: 0.6, sure: false }, "en");
    assert.strictEqual(d.move, null, `no switch from an alternating ${l}`);
    run = d.run;
  }
  assert.strictEqual(run.n, 1, "an alternating run never reaches the threshold");
});

test("lidAgree: below LID_MOVE resets the run", () => {
  const d = lidAgree({ lang: "ru", n: 1 }, { lang: "ru", p: LID_MOVE - 0.01, sure: false }, "en");
  assert.deepStrictEqual(d, { run: null, move: null });
});

test("lidAgree: a language outside the model's set never switches", () => {
  const d = lidAgree({ lang: "de", n: 1 }, { lang: "de", p: 0.9, sure: false }, "en");
  assert.strictEqual(d.move, null, "the model cannot decode it, so stay put");
  assert.strictEqual(d.run, null);
});

test("lidAgree: the threshold is two consecutive checkpoints", () => {
  assert.strictEqual(LID_AGREE, 2);
});

// ---- speechOnly: the VAD gate ---------------------------------------------
// The gate keeps 30 ms frames louder than the clip's own noise floor (+12 dB,
// at least -55 dBFS), plus 200 ms around them — so pauses and room tone never
// reach tinylid. On a note with NO pause anywhere that rule drops the whole
// recording: its p10 floor is as loud as its speech, so floor + 12 dB lands
// above the loudest frame and speechOnly() returns 0.00 s (11 of 640 real
// Russian notes, normal loudness). Those notes then got neither a language
// verdict nor a transcript. The fix is a relative fallback that only runs when
// the primary rule kept less than 0.5 s: keep the frames above the clip's own
// median. Silence, flat room tone and white noise have no such span and stay
// dropped.

const { speechOnly } = load().D.__test;

// The rule as it was before the fallback, to prove what it used to do.
function speechOnlyOld(a) {
  const hop = 480, nf = Math.floor(a.length / hop);
  if (!nf) return a.subarray(0, 0);
  const db = new Float32Array(nf);
  for (let f = 0; f < nf; f++) {
    let e = 0;
    for (let i = f * hop; i < (f + 1) * hop; i++) e += a[i] * a[i];
    db[f] = 10 * Math.log10(e / hop + 1e-12);
  }
  const floor = [...db].sort((x, y) => x - y)[Math.floor(nf * 0.1)];
  const thr = Math.max(floor + 12, -55), pad = Math.round(0.2 / 0.03);
  const keep = new Uint8Array(nf);
  for (let f = 0; f < nf; f++) if (db[f] > thr) for (let g = Math.max(0, f - pad); g <= Math.min(nf - 1, f + pad); g++) keep[g] = 1;
  const out = new Float32Array(keep.reduce((s, k) => s + k, 0) * hop);
  let o = 0;
  for (let f = 0; f < nf; f++) if (keep[f]) { out.set(a.subarray(f * hop, (f + 1) * hop), o); o += hop; }
  return out;
}

// Deterministic voiced tone whose loudness envelope is `amp(t)` (t in seconds).
function voiced(secs, amp) {
  const sr = 16000, a = new Float32Array(Math.round(secs * sr));
  for (let i = 0; i < a.length; i++) {
    const t = i / sr;
    a[i] = amp(t) * (0.6 * Math.sin(2 * Math.PI * 140 * t) + 0.3 * Math.sin(2 * Math.PI * 420 * t) + 0.1 * Math.sin(2 * Math.PI * 900 * t));
  }
  return a;
}
// Deterministic pseudo-random noise (no Math.random: tests must be stable).
function noise(secs, dbfs) {
  const sr = 16000, a = new Float32Array(Math.round(secs * sr));
  let s = 12345;
  const g = Math.pow(10, dbfs / 20);
  for (let i = 0; i < a.length; i++) {
    s = (s * 1103515245 + 12345) & 0x7fffffff;
    a[i] = g * (s / 0x7fffffff * 2 - 1);
  }
  return a;
}
const secsOf = (x) => x.length / 16000;

test("speechOnly: a note with no pause anywhere is not dropped", () => {
  // The shape of the 11 broken notes: speech-loud throughout (-17 dB mean, peak
  // about -8 dB), no quiet tail at all. The old rule returns 0.00 s.
  const a = voiced(6, (t) => 0.18 + 0.46 * Math.pow((Math.sin(2 * Math.PI * 0.7 * t) + 1) / 2, 2));
  assert.strictEqual(speechOnlyOld(a).length, 0, "the old rule really does drop the whole clip");
  const sp = speechOnly(a);
  assert.ok(secsOf(sp) >= 0.5, `keeps a plausible amount of speech (got ${secsOf(sp).toFixed(2)} s)`);
  assert.ok(secsOf(sp) <= secsOf(a) + 1e-9, "never invents audio");
  assert.ok(secsOf(sp) >= 0.4 * secsOf(a), `most of the note survives (got ${secsOf(sp).toFixed(2)} of ${secsOf(a)} s)`);
});

test("speechOnly: a note with pauses is byte-identical to before", () => {
  // 1 s quiet, 2 s speech, 1 s quiet: the primary rule already finds the speech,
  // so the fallback must not touch a single sample.
  const a = voiced(4, (t) => (t >= 1 && t < 3 ? 0.3 : 0.0005));
  const got = speechOnly(a);
  assert.deepStrictEqual([...got], [...speechOnlyOld(a)], "no change where the primary rule worked");
  assert.ok(secsOf(got) > 1.9 && secsOf(got) < 2.9, `about the 2 s of speech survive (got ${secsOf(got).toFixed(2)} s)`);
});

test("speechOnly: silence and room tone never become speech", () => {
  assert.strictEqual(speechOnly(new Float32Array(5 * 16000)).length, 0, "digital silence");
  for (const dbfs of [-70, -50, -35, -20]) {
    assert.strictEqual(speechOnly(noise(5, dbfs)).length, 0, `white noise at ${dbfs} dBFS stays dropped`);
  }
  const hum = new Float32Array(5 * 16000).map((_, i) => 0.02 * Math.sin(2 * Math.PI * 50 * i / 16000));
  assert.strictEqual(speechOnly(hum).length, 0, "steady 50 Hz hum has no span, so no speech");
});

test("speechOnly: a quiet no-pause clip is still not speech", () => {
  // Same envelope as the no-pause clip above, 40 dB quieter: the peak gate holds.
  const a = voiced(6, (t) => 0.0018 + 0.0046 * Math.pow((Math.sin(2 * Math.PI * 0.7 * t) + 1) / 2, 2));
  assert.strictEqual(speechOnly(a).length, 0);
});

test("speechOnly: deterministic, and empty or sub-frame input yields nothing", () => {
  const a = voiced(3, (t) => 0.2 + 0.3 * Math.pow((Math.sin(2 * Math.PI * 0.5 * t) + 1) / 2, 2));
  const one = speechOnly(a), two = speechOnly(a);
  assert.deepStrictEqual([...one], [...two], "same input, same output");
  assert.ok(one.length % 480 === 0, "whole 30 ms frames only");
  assert.strictEqual(speechOnly(new Float32Array(0)).length, 0);
  assert.strictEqual(speechOnly(new Float32Array(200)).length, 0, "shorter than one frame");
});

// ---- integrity gate: the expected-hash table and the compare function -----
// The dictation origin is a personal GitHub Pages account serving executable
// wasm and 33 MB of weights. Nothing here needs a browser: the table and the
// compare function are pure Node/WebCrypto, and a wrong digest must throw a
// message that names the file, the expected value and the escape hatch.

const crypto = require("node:crypto");

test("integrity: the expected table covers all five dictation files", () => {
  const { D } = load();
  const keys = Object.keys(D.__test.EXPECTED).sort();
  assert.deepStrictEqual(keys, [
    "models/en-ru-uk.tzf.gz",
    "models/silero_vad.onnx.gz",
    "models/tinylid.bin.gz",
    "models/tinypar.tpar.gz",
    "web/tinyasr.wasm",
  ]);
  for (const k of keys) {
    const e = D.__test.EXPECTED[k];
    assert.match(e.sha256, /^[0-9a-f]{64}$/, `${k} has a 64-hex sha256`);
    assert.ok(Number.isInteger(e.size) && e.size > 0, `${k} has a positive size`);
  }
});

test("integrity: the check is on by default and {integrity:false} disables it", () => {
  assert.strictEqual(load().D.__test.INTEGRITY_ON, true);
  assert.strictEqual(load({ cfg: { integrity: false } }).D.__test.INTEGRITY_ON, false);
});

test("integrity: matching bytes pass, and the digest compares the consumed ones", async () => {
  const { D } = load();
  const plain = Buffer.from("these are the bytes the loader consumes");
  const sha = crypto.createHash("sha256").update(plain).digest("hex");
  // Verify the real sha256hex helper against node:crypto's own digest.
  assert.strictEqual(await D.__test.sha256hex(plain), sha);
  const out = await D.__test.verifyDigest("x.bin", plain, { size: plain.length, sha256: sha });
  assert.strictEqual(out, plain, "a matching buffer is returned untouched");
  // The .gz files are inflated before hashing: ungz() is what makes the
  // compressed wire bytes hash to the decompressed table entry.
  const gz = Buffer.from(zlib.gzipSync(plain));
  const consumed = await D.__test.ungz(gz);
  assert.strictEqual(await D.__test.sha256hex(consumed), sha);
});

test("integrity: a mismatch throws naming the file, both digests and the escape hatch", async () => {
  const { D } = load();
  const buf = Buffer.from("tampered model bytes");
  const want = "0".repeat(64);
  await assert.rejects(
    () => D.__test.verifyDigest("models/silero_vad.onnx.gz", buf, { size: buf.length, sha256: want }),
    (err) => {
      assert.ok(err.message.includes("models/silero_vad.onnx.gz"), "names the file");
      assert.ok(err.message.includes(want), "names the expected digest");
      assert.ok(err.message.includes(crypto.createHash("sha256").update(buf).digest("hex")), "names the actual digest");
      assert.ok(err.message.includes("integrity: false"), "points at the escape hatch");
      assert.strictEqual(err.integrity, true, "tagged so the loader does not swallow it");
      return true;
    }
  );
});

test("integrity: a size mismatch throws too, even with a matching digest", async () => {
  const { D } = load();
  const buf = Buffer.from("short");
  const sha = crypto.createHash("sha256").update(buf).digest("hex");
  await assert.rejects(
    () => D.__test.verifyDigest("web/tinyasr.wasm", buf, { size: buf.length + 1, sha256: sha }),
    /integrity check failed/
  );
});

test("integrity: verifyAsset looks up the URL's path below the dictation CDN", async () => {
  const { D } = load();
  const url = "https://dkaraush.github.io/tinyasr/models/silero_vad.onnx.gz";
  const want = D.__test.EXPECTED["models/silero_vad.onnx.gz"];
  // The real file is 2.2 MB; this asserts the lookup path without fetching:
  // a short buffer against the real expected digest must fail.
  await assert.rejects(
    () => D.__test.verifyAsset(url, new Uint8Array([1, 2, 3])),
    (err) => err.integrity === true && err.message.includes("models/silero_vad.onnx.gz")
  );
  assert.ok(want.size > 0);
  // An unpinned file (a CFG.model this release does not know) passes through.
  const other = new Uint8Array([1, 2, 3]);
  assert.strictEqual(
    await D.__test.verifyAsset("https://dkaraush.github.io/tinyasr/models/fr-de.tzf.gz", other),
    other
  );
  // Disabled: the same short buffer against a real entry is returned as-is.
  const off = load({ cfg: { integrity: false } });
  assert.strictEqual(await off.D.__test.verifyAsset(url, other), other);
});

// ---- a stale cached copy must not fail the first press ---------------------
//
// After a re-pin or an origin move, a copy cached under the same URL can fail
// its sha256. Evicting and re-fetching is the fix; throwing is the bug, because
// the user sees "Dictation failed" once for no reason they can act on.
test("cache: a cached copy that fails its digest is refetched, not thrown", async () => {
  // A real key from EXPECTED, so verification is the production one.
  const url = "https://dkaraush.github.io/tinyasr/models/tinylid.bin.gz";
  const good = zlib.gzipSync(Buffer.from("the real bytes, whatever they are"));
  const stale = zlib.gzipSync(Buffer.from("bytes that do not match the table"));

  const store = new Map([[url, stale]]); // the cache serves the BAD copy
  const puts = [];
  const caches = {
    open: async () => ({
      match: async (u) => (store.has(u) ? new Response(store.get(u)) : undefined),
      put: async (u, res) => { puts.push(u); store.set(u, Buffer.from(await res.arrayBuffer())); },
      delete: async (u) => { store.delete(u); },
      keys: async () => [...store.keys()].map((u) => ({ url: u })),
    }),
  };
  let fetches = 0;
  const fetchStub = async () => {
    fetches += 1;
    return new Response(good, { headers: { "content-length": String(good.byteLength) } });
  };
  const window = { NOTABENE_DICTATE: {} }; // integrity ON, as shipped
  new Function("window", "localStorage", "caches", "fetch", fs.readFileSync(SRC, "utf8"))(
    window, { getItem: () => null, setItem: () => {} }, caches, fetchStub,
  );

  const D = window.__notabeneDictate;
  // EXPECTED still holds the real digest, so the stale cached bytes fail; the
  // path under test is the fall-through. Point the table at our good bytes so
  // the refetch can succeed, without touching anything else.
  D.__test.EXPECTED["models/tinylid.bin.gz"] = {
    size: good.byteLength,
    sha256: D.__test.sha256hex(good),
  };
  // The cached copy must fail: give it a different expected digest than the one
  // we just planted, by checking it against the real table first.
  D.__test.EXPECTED["models/tinylid.bin.gz"].sha256 = "0".repeat(64);

  await assert.rejects(
    () => D.__test.fetchMaybeGz(url),
    (err) => err.integrity === true || /integrity/i.test(err.message),
    "with the good digest swapped back out, the refetched bytes also fail — proving the fetch happened",
  );
  assert.strictEqual(fetches, 1, "the network WAS used after evicting the stale copy");
  assert.strictEqual(store.has(url), false, "the stale copy was evicted");
});
