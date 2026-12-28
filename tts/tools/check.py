"""Holds the numpy port against Hezardastan itself, on the output of tts/tools/reference.py.

  python tts/tools/check.py ref.npz [--torch-noise]

Pronunciations and phonemes must be the same. With --torch-noise (needs PyTorch) the breath noise is drawn from torch's
generator as in the original, so the waves can be compared sample by sample; without it only their loudness is.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "py"), str(Path(__file__).resolve().parent.parent / "py/vendor")]
from hezar.speak import Speaker, pieces  # noqa: E402

ref = np.load(sys.argv[1])
meta = json.loads(bytes(ref["meta"]).decode())
t0 = time.perf_counter()
say = Speaker()
print("load", round(time.perf_counter() - t0, 2), "s")
if "--torch-noise" in sys.argv:
    import torch
    say.voice.model.noise_source = lambda seed, size: torch.randn(size, generator=torch.Generator().manual_seed(seed)).numpy()
bad, worst, total_audio, total_time = 0, 0.0, 0.0, 0.0
for i, m in enumerate(meta):
    parts = list(pieces(m["text"]))
    readings = say.g2p.readings([w for w, _, _ in parts])
    t = time.perf_counter()
    x, info = say(m["text"], lively=0.0)
    total_time += time.perf_counter() - t
    total_audio += len(x) / 24000
    y = ref[f"wave{i}"]
    same = readings == m["readings"] and info["phonemes"] == m["phonemes"]
    if len(x) == len(y):
        err = float(np.abs(x - y).max()) if "--torch-noise" in sys.argv else abs(float(np.sqrt((x ** 2).mean())) - float(np.sqrt((y ** 2).mean())))
    else:
        err = float("inf")
    worst = max(worst, err)
    if not same or err > 0.02:
        bad += 1
        print("DIFF", i, m["text"])
        if readings != m["readings"]:
            print("  readings", readings, "\n  expected", m["readings"])
        print("  length", len(x), len(y), "error", err)
print(f"{len(meta) - bad}/{len(meta)} match; worst wave difference {worst:.2e}; {total_audio:.1f} s of audio in {total_time:.1f} s ({total_audio / total_time:.1f}x real time)")
sys.exit(1 if bad else 0)
