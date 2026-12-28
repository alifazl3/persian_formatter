/* Read-aloud engine (tts.js talks to it). Runs Hezardastan's Persian voice in Pyodide, off the page's thread, entirely
   in the browser: the text never leaves the device. Messages in: {type:"load"}, {type:"speak", id, text, speed},
   {type:"stop"}. Messages out: progress while loading, ready, then per piece {type:"piece"} with its samples, and done. */

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.28.3/full/";
const ROOT = "/hz";
let engine = null;          // Promise of the Python Reader
let current = 0;            // id of the reading in progress; a stop or a new speak changes it

/** Fetches with progress reports; the service worker answers from its voice cache after the first time. */
async function fetchBytes(url, report) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
  if (!res.body) return new Uint8Array(await res.arrayBuffer());
  const reader = res.body.getReader();
  const chunks = [];
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    report(value.length);
  }
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let at = 0;
  for (const c of chunks) { out.set(c, at); at += c.length; }
  return out;
}

async function start() {
  const manifest = await (await fetch("/tts/py/manifest.json", { cache: "no-cache" })).json();
  const files = Object.entries(manifest.files);
  const total = files.reduce((n, [, f]) => n + f.bytes, 0);
  let loaded = 0;
  const report = n => { loaded += n; postMessage({ type: "progress", loaded, total }); };
  postMessage({ type: "progress", loaded: 0, total, stage: "runtime" });

  importScripts(`${PYODIDE}pyodide.js`);
  const runtime = (async () => {
    const py = await loadPyodide({ indexURL: PYODIDE });
    await py.loadPackage(["numpy", "scipy"]);
    return py;
  })();
  // The voice downloads while Python starts.
  const contents = await Promise.all(files.map(async ([path, f]) => [path, await fetchBytes(`/tts/py/${path}?h=${f.hash}`, report)]));
  const py = await runtime;
  for (const [path, bytes] of contents) {
    const target = `${ROOT}/${path}`;
    py.FS.mkdirTree(target.slice(0, target.lastIndexOf("/")));
    py.FS.writeFile(target, bytes);
  }
  postMessage({ type: "progress", loaded: total, total, stage: "model" });
  py.runPython(`
import sys
sys.path[:0] = ["${ROOT}", "${ROOT}/vendor"]
from hezar.web import Reader
reader = Reader("${ROOT}/weights")
`);
  return py;
}

/** Lets a waiting stop or speak message run between two pieces. */
const breathe = () => new Promise(resolve => setTimeout(resolve, 0));

async function speak(id, text, speed) {
  const py = await engine;
  if (id !== current) return;
  const reader = py.globals.get("reader");
  const count = reader.start(text, speed);
  postMessage({ type: "plan", id, count });
  for (let k = 0; k < count; k++) {
    await breathe();
    if (id !== current) return;
    const result = reader.render(k);
    const [wave, before, words] = result.toJs();
    result.destroy();
    const samples = new Float32Array(wave);        // a copy outside Python's memory, so it can be handed over
    postMessage({ type: "piece", id, index: k, count, samples, before, words }, [samples.buffer]);
  }
  reader.destroy();
  postMessage({ type: "done", id });
}

onmessage = async event => {
  const message = event.data;
  try {
    if (message.type === "load" || message.type === "speak") {
      if (!engine) {
        engine = start();
        engine.then(() => postMessage({ type: "ready" }), () => { engine = null; });
      }
      if (message.type === "load") { await engine; return; }
      current = message.id;
      await speak(message.id, message.text, message.speed || 1);
    } else if (message.type === "stop") {
      current = 0;
    }
  } catch (error) {
    postMessage({ type: "error", id: message.id, message: String(error?.message || error) });
  }
};
