"""persian-g2p-tiny in plain numpy: the same network and the same beam search as Hezardastan's PyTorch t5.py.

Changed for Persian Formatter, December 2026: PyTorch replaced by numpy, so that it runs in the browser (Pyodide).
The weights are read from g2p.npz (float16 on disk, float32 in memory). tts/tools/check.py holds it against the original.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from .npmath import bmm, linear as _linear

EOS = 1
NEVER = -1.0e9
FAR = np.finfo(np.float32).min


def bucket(relative, both_ways, buckets, far):
    """T5's coarse distance: near positions one by one, far ones in ever wider steps."""
    relative = np.asarray(relative, np.int64)
    side = 0
    if both_ways:
        buckets //= 2
        side = (relative > 0).astype(np.int64) * buckets
        relative = np.abs(relative)
    else:
        relative = -np.minimum(relative, 0)
    exact = buckets // 2
    with np.errstate(divide="ignore"):
        wide = exact + (np.log(np.maximum(relative, 1).astype(np.float32) / exact) / math.log(far / exact) * (buckets - exact)).astype(np.int64)
    return side + np.where(relative < exact, relative, np.minimum(wide, buckets - 1))


def gelu_tanh(x):
    return 0.5 * x * (1.0 + np.tanh(0.7978845608028654 * (x + 0.044715 * x * x * x)))


def softmax(x, axis=-1):
    x = x - x.max(axis, keepdims=True)
    np.exp(x, out=x)
    return x / x.sum(axis, keepdims=True)


def log_softmax(x, axis=-1):
    m = x.max(axis, keepdims=True)
    return x - m - np.log(np.exp(x - m).sum(axis, keepdims=True))


def topk(x, k):
    """Largest k along the last axis, best first, like torch.topk."""
    where = np.argsort(-x, axis=-1, kind="stable")[..., :k]
    return np.take_along_axis(x, where, -1), where


class T5:
    def __init__(self, path, device="cpu"):
        path = Path(path)
        with np.load(path / "g2p.npz") as z:
            self.w = {k: z[k].astype(np.float32) for k in z.files if not k.startswith("config.")}
            c = {k[7:]: z[k].item() for k in z.files if k.startswith("config.")}
        self.heads, self.width = int(c["num_heads"]), int(c["d_kv"])
        self.layers = {"encoder": int(c["num_layers"]), "decoder": int(c["num_decoder_layers"])}
        self.buckets, self.far, self.eps = int(c["relative_attention_num_buckets"]), int(c["relative_attention_max_distance"]), float(c["layer_norm_epsilon"])
        # Projections that read the same input are done in one multiplication.
        for k in [k for k in self.w if k.endswith(".q.weight") and "SelfAttention" in k]:
            base = k[:-len(".q.weight")]
            self.w[base + ".qkv.weight"] = np.concatenate([self.w[base + f".{x}.weight"] for x in "qkv"])
        for k in [k for k in self.w if k.endswith(".wi_0.weight")]:
            base = k[:-len(".wi_0.weight")]
            self.w[base + ".wi.weight"] = np.concatenate((self.w[base + ".wi_0.weight"], self.w[base + ".wi_1.weight"]))
        self.device = device

    def linear(self, x, name):
        return _linear(x, self.w[name])

    def norm(self, x, name):
        return x / np.sqrt((x * x).mean(-1, keepdims=True) + self.eps) * self.w[name + ".weight"]

    def split(self, x):
        return x.reshape(x.shape[0], x.shape[1], self.heads, self.width).transpose(0, 2, 1, 3)

    def attend(self, name, x, keys, values, bias, q=None):
        q = self.split(self.linear(x, name + ".q.weight")) if q is None else q
        a = bmm(softmax(bmm(q, keys.transpose(0, 1, 3, 2)) + bias), values)
        return self.linear(a.transpose(0, 2, 1, 3).reshape(x.shape[0], x.shape[1], -1), name + ".o.weight")

    def feed(self, name, x):
        both = self.linear(x, name + ".wi.weight")
        half = both.shape[-1] // 2
        return self.linear(gelu_tanh(both[..., :half]) * both[..., half:], name + ".wo.weight")

    def pair(self, name, x):
        return self.split(self.linear(x, name + ".k.weight")), self.split(self.linear(x, name + ".v.weight"))

    def triple(self, name, x):
        """Queries, keys and values of a self-attention, from one multiplication."""
        qkv = self.linear(x, name + ".qkv.weight")
        c = qkv.shape[-1] // 3
        return self.split(qkv[..., :c]), self.split(qkv[..., c:2 * c]), self.split(qkv[..., 2 * c:])

    def encode(self, ids):
        ids = np.asarray(ids, np.int64)
        x, mask = self.w["shared.weight"][ids], ids > 0
        n = np.arange(ids.shape[1])
        table = self.w["encoder.block.0.layer.0.SelfAttention.relative_attention_bias.weight"]
        bias = table[bucket(n[None] - n[:, None], True, self.buckets, self.far)].transpose(2, 0, 1)[None]
        bias = np.where(mask[:, None, None, :], bias, FAR).astype(np.float32)
        for i in range(self.layers["encoder"]):
            p = f"encoder.block.{i}.layer."
            h = self.norm(x, p + "0.layer_norm")
            q, k, v = self.triple(p + "0.SelfAttention", h)
            x = x + self.attend(p + "0.SelfAttention", h, k, v, bias, q)
            x = x + self.feed(p + "1.DenseReluDense", self.norm(x, p + "1.layer_norm"))
        return self.norm(x, "encoder.final_layer_norm"), mask

    def follow(self, ids, said):
        """One pass over a known answer (it starts with the pad token): the encoder's states, the decoder's states and
        the log probabilities of the next token at every position."""
        said = np.asarray(said, np.int64)
        memory, mask = self.encode(ids)
        n = np.arange(said.shape[1])
        table = self.w["decoder.block.0.layer.0.SelfAttention.relative_attention_bias.weight"]
        bias = table[bucket(n[None] - n[:, None], False, self.buckets, self.far)].transpose(2, 0, 1)[None]
        bias = np.where((n[None] > n[:, None])[None, None], FAR, bias).astype(np.float32)
        seen = np.where(mask, 0.0, FAR).astype(np.float32)[:, None, None]
        x = self.w["shared.weight"][said]
        for i in range(self.layers["decoder"]):
            p = f"decoder.block.{i}.layer."
            h = self.norm(x, p + "0.layer_norm")
            q, k, v = self.triple(p + "0.SelfAttention", h)
            x = x + self.attend(p + "0.SelfAttention", h, k, v, bias, q)
            x = x + self.attend(p + "1.EncDecAttention", self.norm(x, p + "1.layer_norm"), *self.pair(p + "1.EncDecAttention", memory), seen)
            x = x + self.feed(p + "2.DenseReluDense", self.norm(x, p + "2.layer_norm"))
        x = self.norm(x, "decoder.final_layer_norm")
        return memory, x, log_softmax(self.linear(x, "lm_head.weight"))

    def generate(self, ids, beams=4, longest=1000):
        """The best beam per row, as lists of tokens without the end mark. Length penalty 1, as in transformers' defaults.
        longest: the most tokens of an answer, one number or one per row."""
        ids = np.asarray(ids, np.int64)
        B, K = ids.shape[0], beams
        limit = np.broadcast_to(np.asarray(longest), (B,))[:, None]
        longest = int(limit.max())
        memory, mask = self.encode(ids)
        cross = [tuple(np.repeat(t, K, 0) for t in self.pair(f"decoder.block.{i}.layer.1.EncDecAttention", memory)) for i in range(self.layers["decoder"])]
        seen = np.repeat(np.where(mask, 0.0, FAR).astype(np.float32)[:, None, None], K, 0)
        table = self.w["decoder.block.0.layer.0.SelfAttention.relative_attention_bias.weight"]
        past = [None] * self.layers["decoder"]
        rows = np.arange(B)[:, None]
        words = np.zeros((B, K, longest + 1), np.int64)                                    # starts with the pad token
        score = np.full((B, K), NEVER, np.float32)
        score[:, 0] = 0.0
        done_words, done_score = words.copy(), np.full((B, K), NEVER, np.float32)
        done = np.zeros((B, K), bool)
        hopeful = np.ones(B, bool)                                                          # a running beam may still win
        span = np.arange(2 * K)
        for t in range(longest):
            x = self.w["shared.weight"][words[:, :, t].reshape(-1, 1)]
            back = np.arange(t + 1) - t
            bias = table[bucket(back, False, self.buckets, self.far)].T[None, :, None]
            for i in range(self.layers["decoder"]):
                p = f"decoder.block.{i}.layer."
                h = self.norm(x, p + "0.layer_norm")
                q, k, v = self.triple(p + "0.SelfAttention", h)
                if past[i] is not None:
                    k, v = np.concatenate((past[i][0], k), 2), np.concatenate((past[i][1], v), 2)
                past[i] = k, v
                x = x + self.attend(p + "0.SelfAttention", h, k, v, bias, q)
                x = x + self.attend(p + "1.EncDecAttention", self.norm(x, p + "1.layer_norm"), *cross[i], seen)
                x = x + self.feed(p + "2.DenseReluDense", self.norm(x, p + "2.layer_norm"))
            logits = self.linear(self.norm(x, "decoder.final_layer_norm")[:, 0], "lm_head.weight")
            V = logits.shape[-1]
            total = log_softmax(logits).reshape(B, K, V) + score[:, :, None]
            top, where = topk(total.reshape(B, -1), 2 * K)
            beam, token = where // V, where % V
            grown = words[rows, beam]
            grown[:, :, t + 1] = token
            ends = (token == EOS) | (t + 1 >= limit)
            # Finished sentences: only the K best continuations count, and only while the row is still open
            fresh = np.where(ends & (span < K) & hopeful[:, None], top / (t + 1), NEVER).astype(np.float32)
            every, order = topk(np.concatenate((done_score, fresh), 1), K)
            done_words = np.concatenate((done_words, grown), 1)[rows, order]
            done = np.concatenate((done, fresh > NEVER / 2), 1)[rows, order]
            done_score = every
            score, keep = topk(top + ends.astype(np.float32) * NEVER, K)
            words, source = grown[rows, keep], beam[rows, keep]
            flat = (rows * K + source).reshape(-1)
            past = [(k[flat], v[flat]) for k, v in past]
            worst = np.where(done, done_score.min(1, keepdims=True), NEVER)
            hopeful = hopeful & (score[:, :1] / (t + 1) > worst).any(1)
            if not hopeful.any() or ends.all():
                break
        best = np.where(done[:, :1, None], done_words[:, :1], words[:, :1])[:, 0].tolist()
        out = []
        for r in best:
            r = r[1:]
            out.append(r[:r.index(EOS)] if EOS in r else r)
        return out
