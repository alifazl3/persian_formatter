/* Text out of an image (ocr.js talks to it), entirely in the browser: the image never leaves the device.
   Ketab OCR's own Python (ocr/py) runs in Pyodide; its three networks run in onnxruntime-web.
   In: {type:"read", id, image: ArrayBuffer}. Out: progress while loading, then {type:"result", id, text, lines}. */

const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.28.3/full/";
const ORT = "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/";
const ROOT = "/ocr";
const MODELS = { lines: "models/lines.onnx", reader: "models/v10.onnx", english: "models/english.onnx" };
let engine = null;
const sessions = {};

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

/** Called from Python: runs one network. items: [[input name, dtype, shape, bytes], ...]. */
self.ocrRun = async (name, items) => {
  const feeds = {};
  for (const [key, dtype, shape, bytes] of items) {
    const buffer = bytes.slice().buffer;
    feeds[key] = new ort.Tensor(dtype === "int64" ? "int64" : "float32", dtype === "int64" ? new BigInt64Array(buffer) : new Float32Array(buffer), shape);
  }
  const session = sessions[name];
  const out = await session.run(feeds);
  return session.outputNames.map(n => ({ dtype: out[n].type, dims: out[n].dims, bytes: new Uint8Array(out[n].data.buffer, out[n].data.byteOffset, out[n].data.byteLength) }));
};

async function start() {
  const manifest = await (await fetch("/ocr/manifest.json", { cache: "no-cache" })).json();
  const files = Object.entries(manifest.files);
  const total = files.reduce((n, [, f]) => n + f.bytes, 0);
  let loaded = 0;
  const report = n => { loaded += n; postMessage({ type: "progress", loaded, total }); };
  postMessage({ type: "progress", loaded: 0, total });

  importScripts(`${PYODIDE}pyodide.js`, `${ORT}ort.wasm.min.js`);
  ort.env.wasm.wasmPaths = ORT;
  ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 1) : 1;
  const runtime = (async () => {
    const py = await loadPyodide({ indexURL: PYODIDE });
    await py.loadPackage(["numpy", "opencv-python", "pillow", "pyclipper"]);
    return py;
  })();
  const contents = Object.fromEntries(await Promise.all(files.map(async ([path, f]) => [path, await fetchBytes(`/ocr/${path}?h=${f.hash}`, report)])));
  for (const [name, path] of Object.entries(MODELS)) {
    sessions[name] = await ort.InferenceSession.create(contents[path], { executionProviders: ["wasm"] });
  }
  const py = await runtime;
  for (const [path, bytes] of Object.entries(contents)) {
    if (!path.startsWith("py/")) continue;
    const target = `${ROOT}/${path}`;
    py.FS.mkdirTree(target.slice(0, target.lastIndexOf("/")));
    py.FS.writeFile(target, bytes);
  }
  postMessage({ type: "progress", loaded: total, total, stage: "model" });
  await py.runPythonAsync(`
import sys, json
sys.path.insert(0, "${ROOT}/py")
import numpy as np
from pyodide.ffi import to_js
import js
import pf_ocr

async def run(name, feeds):
    items = []
    for key, value in feeds.items():
        value = np.ascontiguousarray(value)
        items.append([key, str(value.dtype), list(value.shape), to_js(memoryview(value.reshape(-1).view(np.uint8)))])
    outputs = await js.ocrRun(name, to_js(items))
    result = []
    for o in outputs:
        dtype = {"float32": np.float32, "int64": np.int64}[o.dtype]
        result.append(np.frombuffer(o.bytes.to_bytes(), dtype).reshape(list(o.dims.to_py())))
    return result

config = json.loads(open("${ROOT}/py/models.json").read())
engine = pf_ocr.Engine(run, config["alphabet"], config["english"], config["line_height"])
`);
  return py;
}

onmessage = async event => {
  const m = event.data;
  try {
    if (!engine) {
      engine = start();
      engine.then(() => postMessage({ type: "ready" }), () => { engine = null; });
    }
    const py = await engine;
    if (m.type !== "read") return;
    postMessage({ type: "progress", stage: "reading", id: m.id });
    py.globals.set("image_bytes", new Uint8Array(m.image));
    const json = await py.runPythonAsync("json.dumps(await engine.image(image_bytes.to_bytes()), ensure_ascii=False)");
    const result = JSON.parse(json);
    postMessage({ type: "result", id: m.id, ...result });
  } catch (error) {
    postMessage({ type: "error", id: m.id, message: String(error?.message || error) });
  }
};
