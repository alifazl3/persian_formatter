import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { test } from "node:test";

// Text from images (ocr/) loads into the browser by ocr/manifest.json; a stale manifest would load old files.
const root = resolve(__dirname, "../../ocr");
const walk = (dir: string): string[] => readdirSync(dir).flatMap(name => {
  const path = join(dir, name);
  if (name === "__pycache__") return [];
  return statSync(path).isDirectory() ? walk(path) : [path];
});
const rel = (path: string) => relative(root, path).split(sep).join("/");

test("the OCR manifest lists every Python file, model and table with its current hash", () => {
  const manifest = JSON.parse(readFileSync(join(root, "manifest.json"), "utf8")).files as Record<string, { hash: string }>;
  const files = walk(root).map(rel).filter(p => /^(py|models)\//.test(p) && /\.(py|json|onnx)$/.test(p)).sort();
  assert.deepEqual(Object.keys(manifest).sort(), files, "run python ocr/tools/manifest.py");
  for (const file of files) {
    const hash = createHash("sha256").update(readFileSync(join(root, file))).digest("hex").slice(0, 12);
    assert.equal(manifest[file].hash, hash, `${file} changed: run python ocr/tools/manifest.py`);
  }
});

test("the models are the ones Ketab OCR 1.8.1 publishes", () => {
  // sha256 from config.json of https://huggingface.co/iw4p/ketab-ocr
  const published: Record<string, string> = {
    "models/v10.onnx": "98208e30cc78d10baa4db833f6152904b70ff36d9690fb96dc310ae23e15d144",
    "models/lines.onnx": "6e58ad7b36ebe196f8dfabc26bb5a47e2dde247d8aba0c084149a00ef67af85e",
    "models/english.onnx": "4fe33db7096d5f684c4432f857f395c82a6cdfae783bee493aff207ee1e888fb",
  };
  for (const [file, hash] of Object.entries(published)) {
    assert.equal(createHash("sha256").update(readFileSync(join(root, file))).digest("hex"), hash, file);
  }
});

test("the browser copy imports neither onnxruntime nor the book pipeline's heavy modules", () => {
  for (const path of walk(join(root, "py")).filter(p => p.endsWith(".py"))) {
    const source = readFileSync(path, "utf8");
    assert.doesNotMatch(source, /^\s*import onnxruntime|^\s*from onnxruntime/m, rel(path));
    assert.doesNotMatch(source, /^\s*from \.(convert|page) import/m, rel(path));
  }
});
