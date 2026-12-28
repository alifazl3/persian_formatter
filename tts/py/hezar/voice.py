"""Text to audio with the released voice. No network. (Persian Formatter, December 2026: numpy in place of PyTorch;
the checkpoint is voice.npz, made from Hezardastan's voice.pt by tts/tools/convert.py.)"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import persian
from .persian import Phonemized
from tiny_voca.config import Config
from tiny_voca.model import TinyVoca

RATE = 24000


@dataclass
class Speech:
    wave: np.ndarray
    phonemes: str
    seconds: float              # time the acoustic model took
    phoneme_seconds: float
    durations: list


class Voice:
    def __init__(self, checkpoint, g2p=None, device="cpu"):
        with np.load(checkpoint) as z:
            meta = json.loads(bytes(z["meta"]).decode())
            weights = {k[6:]: z[k].astype(np.float32) for k in z.files if k.startswith("model/")}
        rules = meta["frontend"]["fingerprint"]
        if rules != persian.fingerprint() and rules not in persian.OLDER_RULES:
            raise ValueError("this checkpoint was trained with another sound inventory or other rules")
        self.config, self.step = Config.from_dict(meta["config"]), meta["step"]
        self.model = TinyVoca(self.config, weights)
        self.device, self._g2p = device, g2p
        from .pace import Pace
        kept = meta.get("pace")
        self.pace = Pace(kept.get("factors"), kept.get("spread"), kept.get("shape")) if kept and "factors" in kept else Pace(kept) if kept else None

    @property
    def g2p(self):
        if self._g2p is None:
            from .g2p import G2P
            self._g2p = G2P("cpu")
        return self._g2p

    def say(self, text: str, **options) -> Speech:
        t0 = time.perf_counter()
        ph = self.g2p.phonemize(text)
        t1 = time.perf_counter()
        s = self.speak(ph, **options)
        s.phoneme_seconds = t1 - t0
        return s

    def speak(self, ph: Phonemized, speed=1.0, pitch_shift=0.0, pitch_range=1.0, seed=0, pauses=True, lively=0.0, rise=0.0, speaker=0) -> Speech:
        """rise: semitones that the melody climbs at the end, for a question (hezar/intonation.py). speaker: 0 speaks like
        the later recordings, 1 like the earlier ones, in voices that know both."""
        from . import intonation
        t0 = time.perf_counter()
        plan = self.pace.plan(speed, pauses, lively, seed) if self.pace else None
        x, durations = self.model.synthesize(ph.ids, ph.stress, speaker, speed, pitch_shift, seed, pitch_range,
                                             plan=intonation.lengthen(plan) if plan and rise else plan, shape=intonation.melody(rise, lively, seed))
        peak = float(np.abs(x).max()) if len(x) else 0.0
        return Speech(x * (0.95 / peak) if peak > 0.95 else x, " ".join(ph.symbols), time.perf_counter() - t0, 0.0, durations.tolist())
