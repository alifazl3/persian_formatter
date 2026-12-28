# Changed for Persian Formatter, December 2026: the synthesis path of Hezardastan's tiny-voca model.py, rewritten in numpy
# (inference only, one utterance at a time) so that it runs in the browser. Originals: https://github.com/tetsuo/tiny-voca-nl
# and Hezardastan's release. Apache License 2.0, see LICENSE.
"""tiny-voca v2: feed-forward transformer with a pitch-driven source-filter head.

    phoneme + stress + voice -> transformer encoder -> duration predictor
        -> repeat tokens by duration
        -> frame transformer A -> pitch / voicing / energy
        -> frame transformer B -> filter parameters
        -> harmonic pulse train (from pitch) and noise, each shaped by its
           time-varying filter in the STFT domain -> 24 kHz waveform

Weights are a dict of numpy arrays named as in the PyTorch state dict. Only the configuration the Hezardastan release
uses is supported: no aperiodicity, noise_above, calibrated_excitation or output_filter.
"""

import math

import numpy as np

try:                                    # OpenBLAS through scipy: several times faster than numpy's own loops in the browser
    from scipy.linalg.blas import sgemm as _sgemm
except ImportError:
    _sgemm = None

from .config import Config
from .text import inventory


class UtteranceTooLong(ValueError):
    """The utterance needs more frames than ``max_frames``: split the input."""


def _erf(x):
    t = 1.0 / (1.0 + 0.5 * np.abs(x))
    y = t * np.exp(-x * x - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 + t * (0.27886807
        + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))))
    return np.sign(x) * (1.0 - y)


def gelu(x):
    return (0.5 * x * (1.0 + _erf(x.astype(np.float64) / math.sqrt(2.0)))).astype(np.float32)


def linear(x, weight, bias=None):
    """x @ weight.T + bias for weight [out, in] in C order."""
    rows = x.reshape(-1, x.shape[-1])
    y = _sgemm(1.0, rows, weight.T) if _sgemm is not None and rows.shape[0] * weight.shape[0] >= 4096 else rows @ weight.T
    y = y.reshape(*x.shape[:-1], weight.shape[0])
    return y if bias is None else y + bias


def bmm(a, b):
    """a @ b over a leading batch dimension, each product through BLAS when it is big enough."""
    if _sgemm is None or a.shape[-2] * b.shape[-1] < 4096:
        return a @ b
    return np.stack([_sgemm(1.0, x, y) for x, y in zip(a, b)])


def layer_norm(x, w, b, eps=1e-5):
    m = x.mean(-1, keepdims=True)
    v = ((x - m) ** 2).mean(-1, keepdims=True)
    return (x - m) / np.sqrt(v + eps) * w + b


def softmax(x, axis=-1):
    x = x - x.max(axis, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis, keepdims=True)


def rotary_table(size, width):
    inverse = 1.0 / (10000 ** (np.arange(0, width, 2, dtype=np.float32) / width))
    angle = np.arange(size, dtype=np.float32)[:, None] * inverse[None]
    return np.cos(angle), np.sin(angle)


def rotate(x, table):
    cos, sin = table
    a, b = x[..., 0::2], x[..., 1::2]
    return np.stack((a * cos - b * sin, a * sin + b * cos), axis=-1).reshape(x.shape)


def conv1d(x, weight, bias, padding, groups=1):
    """x [T, Cin], weight [Cout, Cin/groups, K] -> [T, Cout], as torch's Conv1d on the transposed input."""
    T = x.shape[0]
    K = weight.shape[2]
    padded = np.concatenate((np.zeros((padding, x.shape[1]), x.dtype), x, np.zeros((padding, x.shape[1]), x.dtype)))
    if groups == x.shape[1] == weight.shape[0]:            # depthwise
        out = np.zeros((T, x.shape[1]), np.float32)
        for k in range(K):
            out += padded[k:k + T] * weight[:, 0, k]
        return out + bias
    windows = np.stack([padded[k:k + T] for k in range(K)], -1)            # [T, Cin, K]
    return linear(windows.reshape(T, -1), weight.reshape(weight.shape[0], -1), bias)


def hann(n):
    """torch.hann_window(n): periodic."""
    return (0.5 - 0.5 * np.cos(2 * math.pi * np.arange(n) / n)).astype(np.float32)


def stft(x, fft, hop, window):
    """torch.stft(center=True, pad_mode="constant", return_complex=True), as [frames, bins]."""
    padded = np.pad(x, (fft // 2, fft // 2))
    frames = 1 + (len(padded) - fft) // hop
    index = np.arange(fft)[None] + hop * np.arange(frames)[:, None]
    return np.fft.rfft(padded[index] * window, axis=-1)


def istft(spectrum, fft, hop, window, length):
    """torch.istft(center=True, length=length) of a [frames, bins] spectrum."""
    frames = spectrum.shape[0]
    pieces = np.fft.irfft(spectrum, n=fft, axis=-1) * window
    size = fft + hop * (frames - 1)
    out, envelope = np.zeros(size), np.zeros(size)
    square = window.astype(np.float64) ** 2
    for i in range(frames):
        out[i * hop:i * hop + fft] += pieces[i]
        envelope[i * hop:i * hop + fft] += square
    start = fft // 2
    out, envelope = out[start:start + length], envelope[start:start + length]
    return (out / np.where(envelope > 1e-11, envelope, 1.0)).astype(np.float32)


def pulse_train(f0, sample_rate, hop, limit=0.47):
    """Band-limited pulse train [T*hop] with unit power for f0 [T] in Hz (float64 keeps the phase exact)."""
    frames = f0.shape[0]
    knots = np.log(np.maximum(f0.astype(np.float64), 1.0))
    knots = np.concatenate((knots, knots[-1:]))
    position = np.arange(frames * hop, dtype=np.float64) / hop
    low = np.floor(position).astype(np.int64)
    weight = position - low
    frequency = np.exp(knots[low] * (1 - weight) + knots[low + 1] * weight)
    theta = np.remainder(2 * math.pi * np.cumsum(frequency / sample_rate), 2 * math.pi)
    harmonics = np.maximum(limit * sample_rate / frequency, 1.0)
    whole = np.floor(harmonics)
    denominator = 2 * np.sin(theta / 2)
    tiny = np.abs(denominator) < 1e-7
    core = np.where(tiny, whole, np.sin((whole + 0.5) * theta) / np.where(tiny, 1.0, denominator) - 0.5)
    wave = core + (harmonics - whole) * np.cos((whole + 1) * theta)
    return (wave * np.sqrt(2.0 / harmonics)).astype(np.float32)


def cepstrum_response(causal, anticausal, fft):
    """Complex frequency response exp(FFT(cepstrum)): minimum phase from the causal part, a maximum-phase part from the other."""
    buffer = np.zeros((*causal.shape[:-1], fft), np.float32)
    buffer[..., :causal.shape[-1]] = causal
    if anticausal is not None:
        buffer[..., fft - anticausal.shape[-1]:] = anticausal[..., ::-1]
    spectrum = np.fft.rfft(buffer, axis=-1)
    return np.exp(np.clip(spectrum.real, -14, 6)) * np.exp(1j * spectrum.imag)


def lifter(size, first):
    scale = 1.0 / (1.0 + np.arange(first, first + size, dtype=np.float32) / 4)
    if first == 0:
        scale[0] = 2.0
    return scale


class TinyVoca:
    def __init__(self, config: Config, weights: dict):
        c = self.config = config
        if c.aperiodicity is not None or c.noise_above is not None or c.calibrated_excitation or c.output_filter is not None:
            raise ValueError("this numpy port renders only the plain harmonic-plus-noise head")
        self.w = weights
        vocab = inventory(c.language)
        self.phone_tokens = np.zeros(c.vocab_size, bool)
        self.phone_tokens[sorted(vocab.PHONE_IDS)] = True
        self.vowel_tokens = np.zeros(c.vocab_size, bool)
        self.vowel_tokens[sorted(vocab.VOWEL_IDS)] = True
        self.lifters = (lifter(c.cep_causal, 0), lifter(c.cep_anti, 1), lifter(c.noise_cep, 0))
        self.windows = (hann(c.synth_fft), hann(c.noise_fft))
        self.width = c.channels // c.heads
        # The breath noise. The original draws it from torch's generator; any normal stream sounds the same.
        # tts/tools/check.py swaps in torch's own to compare waveforms sample by sample.
        self.noise_source = lambda seed, size: np.random.default_rng(seed).standard_normal(size).astype(np.float32)

    # --- layers ---

    def lin(self, x, name):
        return linear(x, self.w[name + ".weight"], self.w[name + ".bias"])

    def norm(self, x, name):
        return layer_norm(x, self.w[name + ".weight"], self.w[name + ".bias"])

    def attention(self, x, name, table):
        T, C = x.shape
        H = self.config.heads
        q, k, v = self.lin(x, name + ".qkv").reshape(T, 3, H, C // H).transpose(1, 2, 0, 3)
        q, k = rotate(q, table), rotate(k, table)
        a = bmm(softmax(bmm(q, k.transpose(0, 2, 1)) / math.sqrt(C // H)), v)
        return self.lin(a.transpose(1, 0, 2).reshape(T, C), name + ".out")

    def block(self, x, name, table):
        x = x + self.attention(self.norm(x, name + ".norm1"), name + ".attention", table)
        y = conv1d(self.norm(x, name + ".norm2"), self.w[name + ".depthwise.weight"], self.w[name + ".depthwise.bias"], self.config.kernel // 2, groups=x.shape[1])
        return x + self.lin(gelu(self.lin(y, name + ".expand")), name + ".project")

    def stack(self, x, name, layers):
        table = rotary_table(x.shape[0], self.width)
        for i in range(layers):
            x = self.block(x, f"{name}.blocks.{i}", table)
        return self.norm(x, name + ".norm")

    def predictor(self, x, name):
        x = conv1d(x, self.w[name + ".conv1.weight"], self.w[name + ".conv1.bias"], 1)
        x = self.norm(gelu(x), name + ".norm1")
        x = conv1d(x, self.w[name + ".conv2.weight"], self.w[name + ".conv2.bias"], 1)
        x = self.norm(gelu(x), name + ".norm2")
        return self.lin(x, name + ".out")

    # --- the model ---

    def encode(self, tokens, stress, speaker):
        if len(tokens) > self.config.max_tokens or not len(tokens):
            raise ValueError("invalid token length")
        x = self.w["tokens.weight"][tokens] + self.w["stress.weight"][stress] + self.w["voices.weight"][speaker]
        return self.stack(x.astype(np.float32), "encoder", self.config.encoder_layers)

    def duration(self, hidden):
        """The duration predictor's raw output [1, N, 2], as plan() expects it."""
        return self.predictor(hidden, "duration")[None]

    def expand(self, hidden, durations, speaker):
        if (durations < 0).any():
            raise ValueError("invalid durations")
        total = int(durations.sum())
        if total < 1:
            raise ValueError("utterance has no frames")
        if total > self.config.max_frames:
            raise UtteranceTooLong("utterance exceeds max_frames; split the input")
        ends = np.cumsum(durations)
        frame = np.arange(total)
        index = np.minimum(np.searchsorted(ends, frame, side="right"), len(durations) - 1)
        owned = np.maximum(durations[index], 1)
        offset = frame - (ends[index] - durations[index])
        relative = ((offset + 0.5) / owned).astype(np.float32)
        features = np.stack((relative, 1 - relative, np.log1p(owned.astype(np.float32)) / 4), -1)
        return hidden[index] + self.lin(features, "frame_position") + self.w["frame_voices.weight"][speaker], index

    def synthesize(self, tokens, stress, speaker=0, speed=1.0, pitch_shift=0.0, seed=0, pitch_range=1.0, plan=None, shape=None):
        """Free-running synthesis for one utterance. plan: turns the duration predictor's output and the tokens into whole
        frames per token. shape: bends the predicted prosody [1, frames, 3], given it, the durations and the tokens."""
        c = self.config
        if not math.isfinite(speed) or not 0.25 <= speed <= 4 or not math.isfinite(pitch_shift) or not 0 <= pitch_range <= 3:
            raise ValueError("speed must be between 0.25 and 4, pitch_shift finite and pitch_range between 0 and 3")
        tokens, stress = np.asarray(tokens, np.int64), np.asarray(stress, np.int64)
        mask = np.ones((1, len(tokens)), bool)
        hidden = self.encode(tokens, stress, speaker)
        output = self.duration(hidden)
        if plan is None:
            frames = np.maximum(np.round(np.expm1(np.clip(output[0, :, 0], 0, math.log1p(400))) / speed), 1).astype(np.int64)
            durations = np.where(self.phone_tokens[tokens] | (output[0, :, 1] > 0), frames, 0)
        else:
            durations = np.asarray(plan(output, tokens[None], mask))[0].astype(np.int64)
        frames, owner = self.expand(hidden, durations, speaker)
        prosody_hidden = self.stack(frames, "prosody_stack", c.prosody_layers)
        prosody = self.lin(prosody_hidden, "prosody_head")
        # A vowel is voiced by definition, so its frames are kept voiced (the pitch tracker missed creaky vowels).
        vowel = self.vowel_tokens[tokens][owner]
        prosody[:, 1] = np.where(vowel, np.maximum(prosody[:, 1], 2.0), prosody[:, 1])
        if pitch_range != 1.0:
            voiced = (prosody[:, 1] > 0).astype(np.float32)
            mean = (prosody[:, 0] * voiced).sum() / max(voiced.sum(), 1)
            prosody[:, 0] = mean + (prosody[:, 0] - mean) * pitch_range
        if shape is not None:
            prosody = np.asarray(shape(prosody[None], durations[None], tokens[None]))[0]
        condition = np.stack((np.clip(prosody[:, 0], -2.0, 1.5), (prosody[:, 1] > 0).astype(np.float32), np.clip(prosody[:, 2], -4.5, 3.0)), -1)
        acoustic = self.stack(prosody_hidden + self.lin(condition, "prosody_projection"), "acoustic_stack", c.acoustic_layers)
        noise = self.noise_source(seed, len(acoustic) * c.hop)
        f0 = np.clip(c.pitch_reference_hz * np.exp(prosody[:, 0] + pitch_shift), c.f0_min, c.f0_max)
        wave = self.vocoder(acoustic, f0, noise)
        return wave, durations

    def vocoder(self, hidden, f0, noise):
        c = self.config
        F = hidden.shape[0]
        last = F - 1
        causal_lifter, anti_lifter, noise_lifter = self.lifters

        def subframes(steps):
            return np.minimum(np.arange(steps * F + 3), steps * F - 1)

        steps = c.hop // c.synth_hop
        h = self.lin(hidden, "vocoder.harmonic")
        split = c.cep_causal + c.cep_anti
        sub = subframes(steps)
        here, following = sub // steps, np.minimum((sub + 1) // steps, last)
        causal = 0.5 * (h[here, :c.cep_causal] + h[following, :c.cep_causal]) * causal_lifter
        anti = 0.5 * (h[here, c.cep_causal:split] + h[following, c.cep_causal:split]) * anti_lifter
        causal[:, 0] += h[:, split:].reshape(-1)[sub]
        harmonic_response = cepstrum_response(causal, anti, c.synth_fft)
        steps = c.hop // c.noise_hop
        n = self.lin(hidden, "vocoder.noise")
        sub = subframes(steps)
        envelope = n[sub // steps, :c.noise_cep] * noise_lifter
        envelope[:, 0] += n[:, c.noise_cep:].reshape(-1)[sub]
        noise_response = cepstrum_response(envelope, None, c.noise_fft)
        pulses = pulse_train(f0, c.sample_rate, c.hop, c.harmonic_limit)

        def shaped(source, response, fft, hop, window):
            # Half a window of trailing zeros, as the original does for batching.
            padded = np.pad(source, (0, fft // 2))
            spectrum = stft(padded, fft, hop, window)
            if spectrum.shape[0] != response.shape[0]:
                raise ValueError("filter frames do not match the source")
            return istft(spectrum * response, fft, hop, window, len(padded))[:len(source)]

        return (shaped(pulses, harmonic_response, c.synth_fft, c.synth_hop, self.windows[0])
                + shaped(noise, noise_response, c.noise_fft, c.noise_hop, self.windows[1]))
