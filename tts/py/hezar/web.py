"""Reading aloud in the browser (Persian Formatter, December 2026): Speaker.__call__ of speak.py, one piece at a time.

The page plays a piece while the next one is made. Everything here follows speak.py exactly (the same pieces, pauses,
melody and seeds), so a text sounds the same as one call of Speaker would make it.
"""
from __future__ import annotations

import zlib

import numpy as np

from . import persian as P
from .intonation import rise
from .pace import LIVELY
from .speak import FASTEST, NATURAL, PAUSE, SLOWEST, Speaker, pieces, squeeze

RATE = 24000


class Reader:
    def __init__(self, root):
        self.say = Speaker(f"{root}/voice.npz", root)
        self.parts, self.speed, self.pause, self.seed = [], 1.0, 0.0, 0

    def start(self, text: str, speed: float = 1.0, seed: int = 0) -> int:
        """Cuts the text into pieces; returns how many there are."""
        speed = min(max(float(speed), SLOWEST), FASTEST)
        self.speed, self.seed, self.pause = speed, seed, 0.0
        self.parts = list(pieces(text, min(speed, NATURAL)))
        return len(self.parts)

    def render(self, k: int):
        """Piece k as (samples, silence in seconds before it, its words). Empty samples where it has nothing to say."""
        words, joint, whole = self.parts[k]
        natural = min(self.speed, NATURAL)
        reading = self.say.g2p.readings([words])[0]
        try:
            ph = P.tokenize(words, reading)
        except P.NothingToPronounce:                     # one unsayable sign must not silence the rest of the text
            return np.zeros(0, np.float32), 0.0, ""
        before = self.pause / self.speed if k else 0.0
        own = zlib.crc32(" ".join(w.word for w in words).encode(), self.seed & 0xFFFFFFFF)
        wave = self.say.voice.speak(ph, speed=natural, pitch_range=1.0, seed=own, lively=LIVELY, rise=0.0 if joint else rise(whole)).wave
        wave = squeeze(wave, self.speed / natural).astype(np.float32)
        self.pause = PAUSE[joint or next((s for s in reversed(ph.symbols) if s in PAUSE), ".")]
        peak = float(np.abs(wave).max()) if len(wave) else 0.0
        if peak > 0.95:
            wave *= 0.95 / peak
        return wave, before, " ".join(w.word for w in words)
