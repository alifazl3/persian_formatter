"""A second opinion on the unwritten ezafe. (Persian Formatter, December 2026: the networks run in numpy; weights in ezafe.npz.)

The text model knows when it hesitates: two thirds of its wrong ezafes stand where the odds between "-e" and a space are
below twenty to one, and that is only every tenth place (experiment 033). There, and where a debatable rule of
hezar/context.py contradicts the text model, a few small networks are asked. They look at the words around the place: their classes (hezar/lists/classes.tsv), their endings, what the
rules of hezar/context.py decided, how sure the text model was, and its inner state at that moment. They were taught by
about 13,000 decisions of editors, which agree with the narrator's recordings in 96 of 100 clear cases, against 74 for
the rules (experiment 035), and by some 860 short everyday sentences (experiment 042).

  python tools/train_ezafe.py        trains them from data/ezafe and writes models/ezafe/opinion.pt
"""
from __future__ import annotations

import collections
import re
from pathlib import Path

import numpy as np

from . import context, persian as P, spelling
from .lexicon import classes
from .npmath import gelu, layer_norm, linear, softmax
from .status import ROOT

FILE = ROOT / "models/ezafe/ezafe.npz"
CODES = "NARVEIDTPLMUXCOF"
MARKS = {"": 0, ",": 1, ".": 2, "?": 3, "!": 4, ":": 5, ";": 6}
WRITTEN = re.compile("(\u0650|\u0654|ه\u200cی)$")            # an ezafe that stands in the text is no matter of opinion
DOUBT = 3.0                                                   # the text model's own odds, as a logarithm
FIRM = 0.75                                                   # a weaker opinion than this does not overrule the rules
EXTRA = 2 * len(CODES) + 4 + 6


def bare(word: str) -> str:
    return re.sub("[\u064b-\u0652]", "", word)


class Net:
    """Changed for Persian Formatter, December 2026: the trained network's forward pass in numpy (inference only)."""

    def __init__(self, w: dict, heads=4):
        self.w, self.heads = w, heads
        self.layers = len({k.split(".")[2] for k in w if k.startswith("body.layers.")})

    def lin(self, x, name):
        return linear(x, self.w[name + ".weight"], self.w[name + ".bias"])

    def attention(self, x, name, mask):
        B, T, C = x.shape
        H = self.heads
        qkv = linear(x, self.w[name + ".in_proj_weight"], self.w[name + ".in_proj_bias"])
        q, k, v = (qkv[..., i * C:(i + 1) * C].reshape(B, T, H, C // H).transpose(0, 2, 1, 3) for i in range(3))
        score = q @ k.transpose(0, 1, 3, 2) / np.sqrt(C // H)
        score = np.where(mask[:, None, None, :], score, -np.inf)
        a = softmax(score) @ v
        return self.lin(a.transpose(0, 2, 1, 3).reshape(B, T, C), name + ".out_proj")

    def __call__(self, b):
        w, x, mask = b["w"], b["x"], b["mask"]
        state = np.concatenate((gelu(self.lin(b["D"], "d")), gelu(self.lin(b["E"], "e"))), -1)
        h = np.concatenate([self.w["w.weight"][w]] + [self.w[f"ends.{i}.weight"][b["e"][..., i]] for i in range(3)] + [self.w["mark.weight"][b["mark"]], x], -1)
        h = gelu(self.lin(np.concatenate((gelu(self.lin(h, "inp")), state), -1), "join")) * mask[..., None]
        T = h.shape[1]
        near = [h]
        for k in (1, 2):
            near.append(np.concatenate((h[:, k:], np.zeros_like(h[:, :k])), 1)[:, :T])
        for k in (1, 2):
            near.append(np.concatenate((np.zeros_like(h[:, :k]), h[:, :-k]), 1)[:, :T])
        h = gelu(self.lin(np.concatenate(near, -1), "mix"))
        p = np.arange(T)[:, None] / 10000 ** (np.arange(0, h.shape[2], 2) / h.shape[2])
        h = (h + 0.3 * np.stack((np.sin(p), np.cos(p)), -1).reshape(T, -1)).astype(np.float32)
        for i in range(self.layers):                       # nn.TransformerEncoderLayer, norm_first, gelu
            n = f"body.layers.{i}."
            h = h + self.attention(layer_norm(h, self.w[n + "norm1.weight"], self.w[n + "norm1.bias"]), n + "self_attn", mask)
            y = layer_norm(h, self.w[n + "norm2.weight"], self.w[n + "norm2.bias"])
            h = h + self.lin(gelu(self.lin(y, n + "linear1")), n + "linear2")
        prior = np.stack((x[..., -6] * 6, x[..., -5], x[..., -4]), -1)
        return self.lin(h, "out")[..., 0] + self.lin(prior, "prior")[..., 0]


class Vocabulary:
    """Numbers for the frequent words and for one-, two- and three-letter endings."""

    def __init__(self, words=None, ends=None):
        self.words, self.ends = words or {}, ends or [{}, {}, {}]

    @classmethod
    def of(cls, sentences, size=4000):
        c = collections.Counter(bare(w) for s in sentences for w in s)
        ends = [collections.Counter() for _ in range(3)]
        for w, n in c.items():
            for k in range(3):
                ends[k][w.replace("\u200c", "")[-k - 1:]] += n
        return cls({w: i + 2 for i, (w, _) in enumerate(c.most_common(size))}, [{x: i + 2 for i, (x, n) in enumerate(z.most_common(1500)) if n > 3} for z in ends])

    def item(self, words, marks, odds, first, ruled, D, E) -> dict:
        """What the networks see. first: ezafe in the text model's answer; ruled: after the rules."""
        n, s = len(words), [bare(x) for x in words]
        x = np.zeros((n, EXTRA), np.float32)
        for k, w in enumerate(s):
            c, how = classes(w)
            x[k, 2 * len(CODES) + how] = 1
            for j, z in enumerate(c):
                x[k, CODES.index(z)] = 1
                x[k, len(CODES) + CODES.index(z)] = float(j == 0)
        x[:, -6], x[:, -5], x[:, -4] = np.clip(odds, -8, 8) / 8, first, ruled
        x[0, -3] = x[-1, -2] = 1
        x[:, -1] = np.arange(n) / max(1, n - 1)
        return dict(w=np.array([self.words.get(w, 1) for w in s]), e=np.array([[self.ends[k].get(w.replace("\u200c", "")[-k - 1:], 1) for k in range(3)] for w in s]),
                    mark=np.array([MARKS.get(a[:1], 7) for a in marks]), x=x, D=D, E=E)


def pack(items) -> dict:
    B, T = len(items), max(len(i["w"]) for i in items)
    out = {}
    for name, shape, kind in (("w", (), np.int64), ("e", (3,), np.int64), ("mark", (), np.int64), ("x", (EXTRA,), np.float32), ("D", (512,), np.float32), ("E", (512,), np.float32)):
        t = np.zeros((B, T, *shape), kind)
        for j, i in enumerate(items):
            t[j, :len(i["w"])] = np.asarray(i[name], kind)
        out[name] = t
    out["mask"] = np.arange(T)[None] < np.array([len(i["w"]) for i in items])[:, None]
    return out


def seam(raw: str, settled: str) -> int:
    """Where the ezafe of a raw answer begins or could begin: at its hyphen, before a glued e or ye (sA?ate), or behind the word."""
    if raw.find("-") > 0:
        return raw.find("-")
    ezafe = P.split_ezafe(settled)[1]
    return len(raw) - len(ezafe) if ezafe and raw.endswith(ezafe) and len(raw) > len(ezafe) else len(raw)


def look(model, cases) -> list:
    """The text model reads its own answers once more. Per case (sentence, answer, settled readings): states behind every
    word, states of every written word, and the odds of an ezafe behind it, whether with a hyphen or glued."""
    space, hyphen, e, y, end = *(ord(c) + 3 for c in " -ey"), 1
    A = [[b + 3 for b in s.encode()] + [end] for s, _, _ in cases]
    B = [[b + 3 for b in a.encode()] for _, a, _ in cases]
    ids, said = np.zeros((len(A), max(map(len, A))), np.int64), np.zeros((len(B), max(map(len, B)) + 1), np.int64)
    for j, (a, b) in enumerate(zip(A, B)):
        ids[j, :len(a)], said[j, 1:len(b) + 1] = a, b
    memory, states, logp = model.follow(ids, said)
    out = []
    for j, (sentence, answer, settled) in enumerate(cases):
        at, D, E, odds = 0, [], [], []
        for w in answer.split(" "):
            if w:
                cut = seam(w, settled[len(D)]) if len(D) < len(settled) else len(w)
                k, p = at + cut, logp[j, at + cut]
                D.append(states[j, k])
                glued = y if w[cut - 1] in "aAeiou" else e
                odds.append(float(np.logaddexp(p[hyphen], p[glued]) - np.logaddexp(p[space], p[end])))
            at += len(w) + 1
        at = 0
        for w in sentence.split(" "):
            n = len(w.encode())
            if n:
                E.append(memory[j, at:at + n].mean(0))
            at += n + 1
        out.append((np.stack(D), np.stack(E), np.array(odds, np.float32)))
    return out


class Opinion:
    def __init__(self, path=FILE):
        import json
        with np.load(path) as z:
            vocabulary = json.loads(bytes(z["vocabulary"]).decode())
            count = int(z["nets"])
            self.nets = [Net({k.split("/", 1)[1]: z[k].astype(np.float32) for k in z.files if k.startswith(f"{i}/")}) for i in range(count)]
        self.vocabulary = Vocabulary(vocabulary["words"], vocabulary["ends"])

    def ask(self, items) -> list:
        o = np.stack([n(b) for b in (pack(items),) for n in self.nets]).mean(0)
        return [o[j, :len(i["w"])] for j, i in enumerate(items)]

    def revise(self, model, cases) -> list:
        """cases: (written words, the model's raw answer, its settled readings, the readings after the rules).
        Gives the readings back, changed where the text model hesitated or a debatable rule contradicts it, and the networks are firm."""
        ezafe = lambda r: bool(P.split_ezafe(r)[1])
        seen = look(model, [(P.for_model(w), raw, first) for w, raw, first, _ in cases])
        items, where, out = [], [], [list(ruled) for *_, ruled in cases]
        for j, ((words, _, first, ruled), (D, E, odds)) in enumerate(zip(cases, seen)):
            n = len(words)
            if len(odds) != n or len(E) != n:
                continue
            fixed, debatable = context.certain(words), context.debatable(words)
            open_ = [k for k in range(n - 1) if (abs(odds[k]) < DOUBT or k in debatable and ezafe(first[k]) != ezafe(ruled[k])) and not words[k].after and P.split_ezafe(ruled[k])[0] not in P.UNACCENTED and k not in fixed and not WRITTEN.search(words[k].word)]
            if open_:
                items.append(self.vocabulary.item([w.word for w in words], ["".join(w.after) for w in words], odds, [ezafe(r) for r in first], [ezafe(r) for r in ruled], D, E))
                where.append((j, open_))
        for (j, open_), o in zip(where, self.ask(items) if items else []):
            for k in open_:
                if abs(o[k]) > FIRM and (o[k] > 0) != ezafe(out[j][k]):
                    out[j][k] = spelling.join(P.split_ezafe(out[j][k])[0], bool(o[k] > 0))
        return out
