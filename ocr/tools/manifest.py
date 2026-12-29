"""Writes ocr/py/models.json (what the networks' metadata says: the reader's alphabet and line height, the English
reader's characters) and ocr/manifest.json (every file the browser loads, with a short content hash).

  python ocr/tools/manifest.py        (needs onnxruntime for the metadata)

The page asks for each file as /ocr/<path>?h=<hash>, so the service worker can keep the models for good and a new
model still reaches everyone. server/test/ocr.test.ts fails while the manifest is out of date.
"""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent
try:
    import onnxruntime as ort
    reader = ort.InferenceSession(str(root / "models/v10.onnx")).get_modelmeta().custom_metadata_map
    english = ort.InferenceSession(str(root / "models/english.onnx")).get_modelmeta().custom_metadata_map
    config = {"version": reader["version"], "line_height": int(reader["line_height"]), "alphabet": json.loads(reader["alphabet"]),
              "english": json.loads(english["characters"])}
    (root / "py/models.json").write_text(json.dumps(config, ensure_ascii=False) + "\n")
except ImportError:
    print("onnxruntime missing: py/models.json left as it is")

files = {}
for f in sorted(root.rglob("*")):
    rel = f.relative_to(root).as_posix()
    if f.is_file() and "__pycache__" not in f.parts and (rel.startswith("py/") or rel.startswith("models/")) and f.suffix in (".py", ".json", ".onnx"):
        files[rel] = {"hash": hashlib.sha256(f.read_bytes()).hexdigest()[:12], "bytes": f.stat().st_size}
(root / "manifest.json").write_text(json.dumps({"files": files}, indent=1) + "\n")
print(len(files), "files,", round(sum(v["bytes"] for v in files.values()) / 1e6, 1), "MB")
