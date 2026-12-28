"""The melody: questions that ask, and a voice that never sings the same line twice.

"علی آمد." and "علی آمد؟" differ in nothing but the melody. The narrator reads most of her questions as flat as a book, so
the model learned next to no difference (0.1 semitones). Where she does ask, her voice climbs by 2.6 to 3.9 semitones
inside the last vowel (experiment 029). That climb is added here to questions that carry no question word; with آیا the
word already asks, and half the climb is enough; with چرا, کجا, کی the melody falls like in a statement.

The predicted melody is the average of all the ways to say a sentence, a little too smooth for a person. The narrator
strays from it by about 2.5 semitones, slowly, from syllable to syllable. A random drift of the same speed and less than
half that size makes the voice more real and costs no clarity (experiment 036); twice as much no longer helps.
"""
from __future__ import annotations

import math
import re

import numpy as np

from . import persian as P

RISE = 3.5                                                       # semitones at the very end of a yes-no question
WITH_AYA = 1.8
DRIFT = 1.8                                                      # semitones per unit of liveliness: 1.1 at the usual 0.6
SPEEDS = ((6.5, 0.75), (16.0, 0.25))                             # width in frames (70 and 170 ms) and share of the drift
STRETCH = 1.15                                                   # the last vowel is held a little longer
ASKING = frozenset("چه چی چرا کجا کی کیه چیه چگونه چطور چطوری چه‌طور چه‌جوری چجوری چقدر چه‌قدر چند چندتا چندمین چندم کدام کدامیک کدوم کیست چیست کجاست کو چیا کیا چه‌کسی چه‌چیزی چته چشه چشونه".split())
ASKING |= frozenset("چیکار چی‌کار چکار چه‌کار چه‌کاری چیکاره کی‌ها کیا کیستی کیستید کیستند چه‌کسانی چه‌وقت چه‌خبر چه‌مدت چی‌شده چه‌شده چندبار چندنفر چندمه چندمی چندساله چی‌چی کدومه".split())
POLITE = frozenset("میشود میشه میتوانید میتونید میتونین میتونی میتوانم میتونم ممکنه ممکن لطفا".split())        # می‌شود چند دقیقه صبر کنید؟
VOWELS = np.zeros(len(P.SYMBOLS), dtype=bool)
VOWELS[sorted(P.VOWEL_IDS)] = True


def rise(words) -> float:
    """How far the melody climbs at the end of these written words, in semitones."""
    if not words or "?" not in words[-1].after:
        return 0.0
    start = max((k + 1 for k, w in enumerate(words[:-1]) if any(m in w.after for m in ".!?;:…")), default=0)
    last = [re.sub("[\u200c\u064b-\u0652\u0654]", "", w.word) for w in words[start:]]
    last = [x for k, x in enumerate(last) if not (x in ("چه", "چی", "کی", "کجا") and k and last[k - 1] == "هر" or x == "چند" and set(last) & POLITE)]      # هر چه گفتم فهمیدی؟
    plain = {x.replace("\u200c", "") for x in ASKING}
    if any(x in plain or x.startswith(("چگونه", "چطور", "چهطور", "کجا", "چقدر", "چهقدر", "کدام", "کدوم", "چجور", "چهجور", "چنده")) for x in last):
        return 0.0
    return WITH_AYA if "آیا" in last else RISE


def last_vowel(tokens, durations) -> int | None:
    held = np.flatnonzero(VOWELS[np.asarray(tokens)] & (np.asarray(durations) > 0))
    return int(held[-1]) if len(held) else None


def lengthen(plan):
    def lengths(output, tokens, mask):
        d = plan(output, tokens, mask)
        k = last_vowel(tokens[0], d[0])
        if k is not None:
            d[0, k] = int(np.round(d[0, k] * STRETCH))
        return d
    return lengths


def climb(semitones):
    """For TinyVoca.synthesize(shape=...): bends the predicted melody from the last vowel to the end of the last sound."""
    def bend(prosody, durations, tokens):
        k = last_vowel(tokens[0], durations[0])
        if k is None:
            return prosody
        ends = np.cumsum(durations[0], 0)
        begin, end = int(ends[k] - durations[0, k]), int(ends[k])
        for j in range(k + 1, tokens.shape[1]):                      # the consonants behind it belong to the climb
            if P.SYMBOLS[int(tokens[0, j])] in P.PHONE_SET:
                end = int(ends[j])
        sung = np.flatnonzero(prosody[0, begin:end, 1] > 0)
        if len(sung):                                                # nobody hears a climb on the t of رفت: it must be complete before
            end = begin + int(sung[-1]) + 1
        out = prosody.copy()
        t = (np.arange(prosody.shape[1], dtype=prosody.dtype) - begin) / max(1, end - 1 - begin)
        t = np.clip(t, 0, 1)
        out[0, :, 0] += semitones * math.log(2) / 12 * t * t * (3 - 2 * t)
        return out
    return bend


def drift(frames, seed):
    """Smooth random numbers of size one, frame by frame."""
    draw, out = np.random.default_rng(seed + 991), np.zeros(frames)
    for width, share in SPEEDS:
        reach = int(4 * width)
        bell = np.exp(-0.5 * (np.arange(-reach, reach + 1) / width) ** 2)
        out += math.sqrt(share) * np.convolve(draw.standard_normal(frames + 2 * reach), bell / math.sqrt((bell ** 2).sum()), "valid")
    return out


def melody(semitones_up=0.0, lively=0.0, seed=0):
    """What TinyVoca.synthesize does to its predicted prosody, or None to leave it alone."""
    if not semitones_up and not lively:
        return None
    up = climb(semitones_up) if semitones_up else None

    def bend(prosody, durations, tokens):
        if lively:
            prosody = prosody.copy()
            wander = (drift(prosody.shape[1], seed) * lively * DRIFT * math.log(2) / 12).astype(prosody.dtype)
            prosody[0, :, 0] += wander
        return up(prosody, durations, tokens) if up else prosody
    return bend
