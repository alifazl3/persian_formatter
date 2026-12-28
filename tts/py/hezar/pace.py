"""How long every sound lasts and where the voice pauses.

The length predictor learned the logarithm of the lengths, so on average it is a little too short: the voice spoke about
seven percent faster than the narrator. A factor per sound, measured on her own recordings, puts that right. Pauses are
decided by a yes-or-no score that rarely crosses its middle; here the score only says WHERE a pause fits best.
Nor does a person give the same sound the same length twice. The part of her variation that the text cannot explain is
measured too, as it is and not as a bell curve: for every sound and expected length, how far she strays from it.
"lively" gives that much of it back (0 none, 1 all of it). One sound's straying says nothing about the next one's
(correlation below 0.06), so each is drawn by itself (experiment 027).

  (Persian Formatter, December 2026: numpy in place of PyTorch; measuring the factors is left to Hezardastan itself.)
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from . import persian as P

FRAME = 256 / 24000                                             # seconds
SHORT_PAUSE, LONG_PAUSE = 0.14, 0.24                            # at a comma; at a semicolon, colon or dash
LONG_MARKS = (";", ":", "—", "…")
FREE_SIDE = 1.8                                                 # seconds of speech on both sides, up to the next long mark, before a comma may pause
LIVELY = 0.6                                                    # more is closer to the narrator still, but costs clarity (experiment 020)
BREATH = 7.0                                                    # a longer stretch without a pause gets a small one at its likeliest gap


LEVELS = (0.03, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.97)     # quantiles of the straying that are kept
MIDDLE = LEVELS.index(0.5)
EVENLY = np.linspace(0.005, 0.995, 100)


class Pace:
    def __init__(self, factors=None, spread=None, shape=None):
        # symbol id: (expected lengths in frames, the quantiles of log(real / expected) around each of them)
        self.shape = {P.SYMBOL_TO_ID[s]: (np.array([c for c, _ in rows]), np.array([q for _, q in rows])) for s, rows in (shape or {}).items() if s in P.SYMBOL_TO_ID}
        self.factor, self.spread = np.ones(len(P.SYMBOLS), np.float32), np.zeros(len(P.SYMBOLS), np.float32)
        for s, f in (spread or {}).items():
            if s in P.SYMBOL_TO_ID:
                self.spread[P.SYMBOL_TO_ID[s]] = float(f)
        for s, f in (factors or {}).items():
            if s in P.SYMBOL_TO_ID:
                self.factor[P.SYMBOL_TO_ID[s]] = float(f)

    @classmethod
    def load(cls, path) -> Pace | None:
        if not Path(path).exists():
            return None
        d = json.loads(Path(path).read_text())
        return cls(d["factors"], d.get("spread"), d.get("shape"))

    def stray(self, tokens, expected, lively, seed):
        """What to multiply the expected lengths with. The average length of a sound stays the same for every ``lively``."""
        draw, out = np.random.default_rng(seed).random(len(tokens)), np.ones(len(tokens))
        final = max((k for k, t in enumerate(tokens) if t in self.shape), default=-1)
        for k, (t, e) in enumerate(zip(tokens, expected)):
            if t not in self.shape:
                continue
            if k == final:                                     # long as it is, more than the usual straying would drag it
                lively = min(lively, LIVELY)
            centres, rows = self.shape[t]
            q = np.array([np.interp(e, centres, column) for column in rows.T])
            some = q[MIDDLE] + lively * (q - q[MIDDLE])
            usual, now = (np.exp(np.interp(EVENLY, LEVELS, x)).mean() for x in (q, some))
            out[k] = np.exp(np.interp(draw[k], LEVELS, some)) * usual / now
        return out.astype(np.float32)

    def plan(self, speed=1.0, pauses=True, lively=0.0, seed=0):
        """The function that the model calls. For one utterance at a time."""
        phone = np.array([s in P.PHONE_SET or s == P.UNK for s in P.SYMBOLS])
        gap = P.SYMBOL_TO_ID[P.SP]

        def lengths(output, tokens, mask):
            t = np.asarray(tokens[0])
            raw = np.expm1(np.clip(output[0, :, 0], 0, math.log1p(400))) * self.factor[t]
            if self.shape:
                raw = raw * self.stray(t.tolist(), raw.tolist(), lively, seed)
            elif lively:                                        # voices released before experiment 027 (another random stream than torch's)
                s = self.spread[t] * lively
                raw = raw * np.exp(s * np.clip(np.random.default_rng(seed).standard_normal(len(t)), -1.6, 2.5) - s * s / 2)
            score = output[0, :, 1]
            isphone = phone[t]
            d = (np.where(isphone | (score > 0), np.maximum(np.round(raw / speed), 1), 0.0) * np.asarray(mask[0])).astype(np.float32)
            if pauses:
                symbols = [P.SYMBOLS[int(i)] for i in t]
                least = lambda seconds: round(seconds / FRAME / speed)
                before = np.cumsum(d, 0) * FRAME
                total = float(before[-1])
                last = 0.0
                for k, s in enumerate(symbols):
                    ahead = next((float(before[j]) for j in range(k + 1, len(symbols)) if symbols[j] in LONG_MARKS), total)
                    if s in LONG_MARKS or s == "," and min(float(before[k]) - last, ahead - float(before[k])) > FREE_SIDE / speed:
                        if k + 1 < len(symbols) - 1:
                            d[k] = max(float(d[k]), least(LONG_PAUSE if s in LONG_MARKS else SHORT_PAUSE))
                    if d[k] * FRAME >= 0.06 / speed and not isphone[k]:
                        last = float(before[k])
                # Nobody speaks for ever without a break.
                start = 0
                stops = [k for k in range(len(symbols)) if not isphone[k] and d[k] * FRAME >= 0.06 / speed] + [len(symbols)]
                for stop in stops:
                    span = range(start, stop)
                    if float(d[start:stop].sum()) * FRAME > BREATH / speed:
                        run, half = np.cumsum(d[start:stop], 0) * FRAME, float(d[start:stop].sum()) * FRAME / 2
                        fits = [k for k in span if int(t[k]) == gap and abs(float(run[k - start]) - half) < half * 0.55]
                        if fits:
                            d[max(fits, key=lambda k: float(score[k]))] = least(0.1)
                    start = stop
            return d.astype(np.int64)[None]

        return lengths
