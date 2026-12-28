"""Runs Hezardastan itself (PyTorch) on corpus.txt and saves what tts/tools/check.py compares against.

  PYTHONPATH=<release>:<release>/vendor python tts/tools/reference.py out.npz
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from hezar.speak import Speaker, pieces

lines = [l for l in (Path(__file__).with_name("corpus.txt")).read_text().split("\n") if l.strip()]
say = Speaker()
out, meta = {}, []
for i, text in enumerate(lines):
    parts = list(pieces(text))
    readings = say.g2p.readings([w for w, _, _ in parts])
    x, info = say(text, lively=0.0)            # lively 0: no random timing, so the durations can be compared exactly
    out[f"wave{i}"] = x.astype(np.float32)
    meta.append({"text": text, "readings": readings, "phonemes": info["phonemes"]})
out["meta"] = np.frombuffer(json.dumps(meta, ensure_ascii=False).encode(), np.uint8)
np.savez_compressed(sys.argv[1], **out)
print(len(lines), "sentences")
