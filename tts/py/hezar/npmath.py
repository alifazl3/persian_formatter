"""Small numpy pieces shared by the networks (Persian Formatter, December 2026): what PyTorch gave them before."""
from __future__ import annotations

import numpy as np


def erf(x):
    """Abramowitz and Stegun 7.1.26 refined (W. J. Cody's rational form is overkill here): absolute error below 1.2e-7."""
    x = np.asarray(x, np.float64)
    s = np.sign(x)
    a = np.abs(x)
    t = 1.0 / (1.0 + 0.5 * a)
    # Numerical Recipes erfc, fractional error below 1.2e-7 everywhere.
    y = t * np.exp(-a * a - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 + t * (0.27886807
        + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))))))
    return s * (1.0 - y)


def gelu(x):
    """Exact GELU, as torch.nn.functional.gelu."""
    return (0.5 * x * (1.0 + erf(x / np.sqrt(2.0)))).astype(np.float32)


def layer_norm(x, weight, bias, eps=1e-5):
    m = x.mean(-1, keepdims=True)
    v = ((x - m) ** 2).mean(-1, keepdims=True)
    return (x - m) / np.sqrt(v + eps) * weight + bias


def softmax(x, axis=-1):
    x = x - x.max(axis, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis, keepdims=True)


def logaddexp(a, b):
    return float(np.logaddexp(a, b))


try:                                    # OpenBLAS through scipy: several times faster than numpy's own loops in the browser
    from scipy.linalg.blas import sgemm as _sgemm
except ImportError:                     # pragma: no cover - plain numpy still gives the same numbers
    _sgemm = None


def linear(x, weight, bias=None):
    """x @ weight.T + bias, as torch.nn.functional.linear, for weight [out, in] in C order."""
    rows = x.reshape(-1, x.shape[-1])
    if _sgemm is not None and rows.shape[0] * weight.shape[0] >= 4096:
        y = _sgemm(1.0, rows, weight.T)             # weight.T of a C-order matrix is Fortran order: no copy
    else:
        y = rows @ weight.T
    y = y.reshape(*x.shape[:-1], weight.shape[0])
    return y if bias is None else y + bias


def bmm(a, b):
    """a @ b over leading batch dimensions, each product through BLAS when it is big enough to pay for the call."""
    if _sgemm is None or a.shape[-2] * b.shape[-1] < 4096:
        return a @ b
    lead = np.broadcast_shapes(a.shape[:-2], b.shape[:-2])
    a2 = np.broadcast_to(a, (*lead, *a.shape[-2:])).reshape(-1, *a.shape[-2:])
    b2 = np.broadcast_to(b, (*lead, *b.shape[-2:])).reshape(-1, *b.shape[-2:])
    out = np.empty((a2.shape[0], a.shape[-2], b.shape[-1]), np.float32)
    for i in range(a2.shape[0]):
        out[i] = _sgemm(1.0, a2[i], b2[i])
    return out.reshape(*lead, a.shape[-2], b.shape[-1])
