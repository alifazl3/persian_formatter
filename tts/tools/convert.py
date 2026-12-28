"""Hezardastan's released weights to the numpy files the browser port reads (tts/py/weights).

  python tts/tools/convert.py <unzipped hezardastan release folder>

Needs PyTorch and safetensors; the browser never does. The two text networks are stored as float16 (half the download,
and the same pronunciations on tts/tools/corpus.txt); the voice stays float32, because in float16 a sound now and then
comes out one frame longer or shorter than in the original. tts/tools/check.py holds the result against the original.
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file

release = Path(sys.argv[1]) / "models/hezardastan"
out = Path(__file__).resolve().parent.parent / "py/weights"
out.mkdir(parents=True, exist_ok=True)
half = lambda t: t.detach().float().numpy().astype(np.float16)
full = lambda t: t.detach().float().numpy()

# The voice: weights, configuration, front-end fingerprint and pace tables.
state = torch.load(release / "voice.pt", map_location="cpu", weights_only=True)
meta = {"config": state["config"], "step": state["step"], "frontend": state["frontend"], "pace": state.get("pace")}
arrays = {f"model/{k}": full(v) for k, v in state["model"].items() if v.is_floating_point()}
arrays["meta"] = np.frombuffer(json.dumps(meta, ensure_ascii=False).encode(), np.uint8)
np.savez_compressed(out / "voice.npz", **arrays)

# The text model (persian-g2p-tiny) and its configuration.
config = json.loads((release / "g2p/config.json").read_text())
arrays = {k: half(v) for k, v in load_file(str(release / "g2p/model.safetensors")).items()}
for key in ("num_heads", "d_kv", "num_layers", "num_decoder_layers", "relative_attention_num_buckets", "relative_attention_max_distance", "layer_norm_epsilon"):
    arrays[f"config.{key}"] = np.array(config[key])
np.savez_compressed(out / "g2p.npz", **arrays)

# The ezafe networks and their vocabulary.
s = torch.load(release / "g2p/ezafe.pt", map_location="cpu", weights_only=True)
arrays = {f"{i}/{k}": half(v) for i, net in enumerate(s["nets"]) for k, v in net.items() if v.is_floating_point()}
arrays["nets"] = np.array(len(s["nets"]))
arrays["vocabulary"] = np.frombuffer(json.dumps({"words": s["words"], "ends": s["ends"]}, ensure_ascii=False).encode(), np.uint8)
np.savez_compressed(out / "ezafe.npz", **arrays)

for f in sorted(out.glob("*.npz")):
    print(f.name, round(f.stat().st_size / 1e6, 1), "MB")
