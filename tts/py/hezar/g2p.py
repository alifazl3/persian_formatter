"""Persian text to phonemes with persian-g2p-tiny (MIT, 8.26M parameters), pinned at revision 3f6994c82e52.

Changed for Persian Formatter, December 2026: no PyTorch; the networks run in numpy (t5.py, ezafe.py).

The same class, revision, beam size and rules label the training data and speak at inference time.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np

from . import context, lexicon, persian, spelling
from .persian import Phonemized, Written
from .status import ROOT
from .t5 import T5

REVISION = "3f6994c82e52"
MODEL = ROOT / "weights"
BEAMS = 4


def pair(words: list[Written], got: list[str]) -> list | None:
    """Give every written word its reading although their numbers differ, because the model ran two words together
    or broke one apart. The letters tell which sounds belong to which word. None stands for a word it left out.
    Reading such a sentence word by word instead would lose every ezafe."""
    n = len(words)
    got = got[:n + 3]                                       # now and then the model repeats the end of a sentence in a loop
    m = len(got)
    if n - m > max(3, n // 4):
        return None

    @lru_cache(maxsize=None)
    def cost(i, reading):
        """Before any repair, or every cut would look right."""
        reading = persian.clean_reading(reading, words[i])
        if words[i].word == "و":
            return 0.0 if reading in ("o", "va", "v", "?o", "vo") else 3.0
        return min(3.0, spelling.cost(words[i].word, reading), 0.2 + spelling.cost(words[i].word, spelling.canonical(words[i].word, reading, repair=False))) if reading.strip("-") else 3.0

    best = {(0, 0): (0.0, ())}
    for i in range(n + 1):
        for j in range(max(0, i - 4), min(m, i + 4) + 1):
            if (i, j) not in best:
                continue
            c, path = best[i, j]
            steps = []
            if i < n and j < m:
                steps.append((i + 1, j + 1, cost(i, got[j]), (got[j],)))
                if j + 1 < m:
                    steps.append((i + 1, j + 2, 0.3 + cost(i, got[j] + got[j + 1]), (got[j] + got[j + 1],)))
                if i + 1 < n:
                    r = got[j]
                    cut = min(((cost(i, r[:k]) + cost(i + 1, r[k:]), k) for k in range(1, len(r))), default=(9.0, 0))
                    steps.append((i + 2, j + 1, 0.3 + cut[0], (r[:cut[1]], r[cut[1]:])))
            if i < n:
                steps.append((i + 1, j, 2.5, (None,)))
            if j < m:
                steps.append((i, j + 1, 2.5, ()))
            for a, b, extra, readings in steps:
                if (a, b) not in best or best[a, b][0] > c + extra:
                    best[a, b] = c + extra, path + readings
    total, readings = best.get((n, m), (99.0, ()))
    return list(readings) if total <= 2.6 + 0.2 * n else None


class G2P:
    """opinion: the networks of hezar/ezafe.py that are asked where the model hesitates about an ezafe; "auto" takes them
    from beside the model or from models/ezafe, if they are there."""

    def __init__(self, device="cpu", beams=BEAMS, path=MODEL, opinion="auto"):
        self.model = T5(path, device)
        self.device, self.beams = device, beams
        if opinion == "auto":
            from . import ezafe
            opinion = next((ezafe.Opinion(f) for f in (Path(path) / "ezafe.npz", ezafe.FILE) if f.exists()), None)
        self.opinion = opinion

    def raw(self, sentences: list[str]) -> list[str]:
        """Model output for each sentence. Its tokens are the bytes of the text, shifted by three."""
        rows = [[b + 3 for b in s.encode()][:1023] + [1] for s in sentences]
        size = max(map(len, rows))
        ids = np.array([r + [0] * (size - len(r)) for r in rows], np.int64)
        out = self.model.generate(ids, self.beams, [min(1000, len(r) + 40) for r in rows])      # its own length: no sentence may depend on its neighbours
        return [bytes(i - 3 for i in r if 3 <= i < 259).decode("utf-8", "replace").strip() for r in out]

    def readings(self, sentences: list[list[Written]], batch: int = 32) -> list[list[str]]:
        """One reading per written word. A sentence whose word count comes back different is retried in
        smaller pieces: first cut at punctuation, then word by word."""
        order = sorted(range(len(sentences)), key=lambda i: len(persian.for_model(sentences[i])))
        result: list = [None] * len(sentences)
        for k in range(0, len(order), batch):
            part = order[k:k + batch]
            cases = []
            for i, text in zip(part, self.raw([persian.for_model(sentences[i]) for i in part])):
                first = self._match(sentences[i], text)
                result[i] = context.settle_sentence(sentences[i], first)
                if len(text.split()) == len(sentences[i]) > 1:
                    cases.append((i, (sentences[i], text, first, result[i])))
            if self.opinion and cases:
                for (i, _), revised in zip(cases, self.opinion.revise(self.model, [c for _, c in cases])):
                    result[i] = revised
        return result

    def _match(self, words: list[Written], text: str) -> list[str]:
        got = text.split()
        if len(got) == len(words):
            return self._settle(words, got)
        if len(words) == 1:
            return self._settle(words, ["".join(got)])
        paired = pair(words, got)
        if paired:
            missing = [k for k, r in enumerate(paired) if r is None]
            for k, alone in zip(missing, self.raw([words[k].word for k in missing]) if missing else []):
                paired[k] = "".join(alone.split())
            return self._settle(words, paired)
        cuts = [i + 1 for i, w in enumerate(words[:-1]) if w.after] or list(range(1, len(words)))
        pieces = [words[a:b] for a, b in zip([0] + cuts, cuts + [len(words)])]
        return [r for piece, text in zip(pieces, self.raw([persian.for_model(p) for p in pieces])) for r in self._match(piece, text)]

    def _settle(self, words: list[Written], got: list[str]) -> list[str]:
        """Corrections, and a second try alone for a word whose reading the letters contradict."""
        out = [spelling.settle(r, w, lexicon) for r, w in zip(got, words)]
        odd = [k for k, w in enumerate(words) if spelling.cost(w.word, out[k]) >= spelling.DOUBT]
        for k, text in zip(odd, self.raw([words[k].word for k in odd]) if odd else []):
            alone = spelling.settle("".join(text.split()), words[k], lexicon)
            if spelling.cost(words[k].word, alone) < spelling.cost(words[k].word, out[k]):
                out[k] = spelling.join(persian.split_ezafe(alone)[0], bool(persian.split_ezafe(out[k])[1]))
        return out

    def phonemize(self, text: str) -> Phonemized:
        words = persian.written_words(persian.tidy(text))
        return persian.tokenize(words, self.readings([words])[0])
