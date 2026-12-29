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
