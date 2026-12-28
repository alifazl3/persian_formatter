"""Writes tts/py/manifest.json: every file the browser loads into Pyodide, with a short content hash.

  python3 tts/tools/manifest.py

The page asks for each file as /tts/py/<path>?h=<hash>, so the service worker can keep the voice for good and a new
voice still reaches everyone. server/test/tts.test.ts fails while the manifest is out of date.
"""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent.parent / "py"
files = {}
for f in sorted(root.rglob("*")):
    if f.is_file() and "__pycache__" not in f.parts and f.name != "manifest.json" and f.suffix in (".py", ".tsv", ".npz"):
        files[f.relative_to(root).as_posix()] = {"hash": hashlib.sha256(f.read_bytes()).hexdigest()[:12], "bytes": f.stat().st_size}
(root / "manifest.json").write_text(json.dumps({"files": files}, indent=1) + "\n")
print(len(files), "files,", round(sum(v["bytes"] for v in files.values()) / 1e6, 1), "MB")
