import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";
import { test } from "node:test";

// The read-aloud voice (tts/py) loads into the browser by tts/py/manifest.json; a stale manifest would load old files.
const root = resolve(__dirname, "../../tts/py");
const walk = (dir: string): string[] => readdirSync(dir).flatMap(name => {
  const path = join(dir, name);
  if (name === "__pycache__") return [];
  return statSync(path).isDirectory() ? walk(path) : [path];
});

test("the voice manifest lists every Python, table and weight file with its current hash", () => {
  const manifest = JSON.parse(readFileSync(join(root, "manifest.json"), "utf8")).files as Record<string, { hash: string; bytes: number }>;
  const files = walk(root).filter(path => /\.(py|tsv|npz)$/.test(path)).map(path => relative(root, path).split(sep).join("/")).sort();
  assert.deepEqual(Object.keys(manifest).sort(), files, "run python3 tts/tools/manifest.py");
  for (const file of files) {
    const hash = createHash("sha256").update(readFileSync(join(root, file))).digest("hex").slice(0, 12);
    assert.equal(manifest[file].hash, hash, `${file} changed: run python3 tts/tools/manifest.py`);
  }
});

test("the browser port has no PyTorch left in it", () => {
  for (const path of walk(root).filter(p => p.endsWith(".py"))) {
    assert.doesNotMatch(readFileSync(path, "utf8"), /^\s*(import torch|from torch)/m, relative(root, path));
  }
});
