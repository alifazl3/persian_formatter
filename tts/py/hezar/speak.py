"""Any Persian text to one audio file, offline: the command "bin/hz say", and Speaker for other programs.
(Persian Formatter, December 2026: the weights are numpy files in tts/py/weights; the rest is Hezardastan's own.)

  bin/hz say "سلام، حال شما چطور است؟" -o salam.wav
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import zlib
from pathlib import Path

import numpy as np

from .intonation import rise
from .pace import LIVELY
from .status import ROOT

RELEASE = ROOT / "weights"                           # voice.npz, g2p.npz, ezafe.npz (Persian Formatter: converted from the release)
PAUSE = {".": 0.35, "!": 0.35, "?": 0.35, "…": 0.45, "؛": 0.25, ":": 0.2, "،": 0.12, " ": 0.06}     # the last four: where a long sentence was cut
MAX_TOKENS = 380
SLOWEST, FASTEST = 0.5, 2.0                         # outside a recogniser misses a quarter of the letters and more (experiment 043)
NATURAL = 1.25                                      # faster than this the voice swallows sounds; the rest is done to the finished sound


def squeeze(x: np.ndarray, factor: float, frame=720, slack=240) -> np.ndarray:
    """The same sound in less time at the same pitch (WSOLA): overlapping frames, each shifted by up to 10 ms so that it goes
    on where the last one left off."""
    if factor <= 1.0:
        return x
    half, window = frame // 2, np.hanning(frame + 1)[:frame].astype(np.float32)
    padded = np.concatenate([np.zeros(slack, np.float32), x, np.zeros(2 * (frame + slack), np.float32)])
    count = int(len(x) / factor / half) + 1
    out, at = np.zeros((count + 1) * half, np.float32), slack
    for k in range(count):
        if k:
            want = slack + int(k * half * factor)
            near = padded[want - slack:want + slack + frame]
            if len(near) < 2 * slack + frame:
                break
            at = want - slack + int(np.argmax(np.correlate(near, padded[at + half:at + half + frame], "valid")))
        out[k * half:k * half + frame] += padded[at:at + frame] * window
    return out[:int(len(x) / factor)]


def pieces(text, speed=1.0):
    """(written words, joint, words of the whole sentence) per utterance, each short enough for one call of the model.
    The joint is empty where the sentence ends, else the mark or space at which it was cut."""
    from . import persian as P
    from .normalize import MAX_CHARS, normalize, sentence_pieces
    whole = []
    for s, joint in sentence_pieces(normalize(text), min(MAX_CHARS, int(260 * speed))):              # slow speech needs shorter pieces
        try:
            words = P.written_words(P.tidy(s))
        except P.NothingToPronounce:
            continue
        whole += words[:-1] + [P.Written(words[-1].word, words[-1].before, ()) if joint else words[-1]]         # the full stop at a cut is not one
        start = 0
        while start < len(words):                   # cut very long sentences at a mark, else at a word
            end, size = start, 0
            while end < len(words) and size + len(words[end].word) + 2 <= MAX_TOKENS:
                size += len(words[end].word) + 2
                end += 1
            if end < len(words):
                marks = [k for k in range(start, end) if words[k].after]
                end = marks[-1] + 1 if marks else max(end, start + 1)
            yield words[start:end], joint if end == len(words) else " ", whole
            start = end
        if not joint:
            whole = []


class Speaker:
    """Loads once, then speaks. normalise -> sentences -> phonemes -> audio."""

    def __init__(self, voice=None, g2p=None, threads=4):
        from .g2p import G2P, MODEL
        from .voice import Voice
        voice = Path(voice or RELEASE / "voice.npz")
        g2p = Path(g2p) if g2p else RELEASE
        self.g2p = G2P("cpu", path=g2p)
        self.voice = Voice(voice, g2p=self.g2p)

    def __call__(self, text, speed=1.0, pitch_range=1.0, seed=0, lively=LIVELY):
        from . import persian as P
        if not SLOWEST <= speed <= FASTEST:
            raise ValueError(f"speed must be between {SLOWEST} and {FASTEST}")
        natural = min(speed, NATURAL)
        parts = list(pieces(text, natural))
        t0 = time.perf_counter()
        readings = self.g2p.readings([words for words, _, _ in parts]) if parts else []
        t1 = time.perf_counter()
        out, said, pause = [], [], 0.0
        for (words, joint, whole), r in zip(parts, readings):
            try:
                ph = P.tokenize(words, r)
            except P.NothingToPronounce:                        # one unsayable sign must not silence the rest of the text
                continue
            if out:
                out.append(np.zeros(int(pause / speed * 24000), np.float32))
            # Its own rhythm and melody for every sentence, and the same ones whenever that sentence comes again.
            own = zlib.crc32(" ".join(w.word for w in words).encode(), seed & 0xFFFFFFFF)
            wave = self.voice.speak(ph, speed=natural, pitch_range=pitch_range, seed=own, lively=lively, rise=0.0 if joint else rise(whole)).wave
            out.append(squeeze(wave, speed / natural))
            said.append(" ".join(r))
            pause = PAUSE[joint or next((s for s in reversed(ph.symbols) if s in PAUSE), ".")]
        if not out:
            raise P.NothingToPronounce("the text has no Persian word")
        x = np.concatenate(out)
        peak = np.abs(x).max()
        t2 = time.perf_counter()
        return (x * (0.95 / peak) if peak > 0.95 else x), dict(phonemes=said, audio_seconds=round(len(x) / 24000, 2), g2p_seconds=round(t1 - t0, 3), voice_seconds=round(t2 - t1, 3), times_real_time=round(len(x) / 24000 / (t2 - t0), 1))


HELP = """یک متن فارسی را می‌خواند و فایل صدا می‌سازد، بدون اینترنت.

  bin/hz say "سلام، حال شما چطور است؟" -o salam.wav
  bin/hz say --file متن.txt -o ketab.wav --speed 0.9"""


def number(low, high, kind=float):
    """A number in Latin or Persian digits, inside its range."""
    def read(text):
        try:
            n = kind(text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")))
        except ValueError:
            raise argparse.ArgumentTypeError(f"«{text}» عدد نیست") from None
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"باید بین {low:g} و {high:g} باشد، نه {text}")
        return n
    return read


class NotPlain(ValueError):
    """A document with its own codes, not a plain text."""


def read_file(path: Path) -> str:
    """UTF-8 as a rule; what Windows calls Unicode, and the old Arabic code page, are understood too."""
    data = path.read_bytes()
    if data.startswith((b"{\\rtf", b"PK\x03\x04", b"%PDF", b"\xd0\xcf\x11\xe0")):      # TextEdit, Word, Pages, PDF: their codes must not be read aloud
        raise NotPlain
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1256")


def free_name(path=Path("hezardastan.wav")) -> Path:
    """The first name that is not taken: an earlier recording is never replaced unasked."""
    names = (path.with_stem(f"{path.stem}-{k}") if k > 1 else path for k in range(1, 10000))
    return next(p for p in names if not p.exists())


def main(argv=None):
    p = argparse.ArgumentParser(prog="bin/hz say", usage='bin/hz say "متن" [-o صدا.wav] [گزینه‌ها]', description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, add_help=False)
    p._positionals.title, p._optionals.title = "متن", "گزینه‌ها"
    p.add_argument("text", nargs="*", metavar="متن", help="متن فارسی، بهتر است درون گیومه")
    p.add_argument("--file", type=Path, metavar="فایل", help="به‌جای متن، یک فایل متنی را بخوان")
    p.add_argument("-o", "--output", type=Path, metavar="صدا", help="فایل خروجی، .wav یا .flac؛ اگر ندهید hezardastan.wav در پوشهٔ جاری، بی‌آنکه فایل قبلی پاک شود")
    p.add_argument("--speed", type=number(SLOWEST, FASTEST), default=1.0, metavar="عدد", help=f"سرعت، {SLOWEST:g} تا {FASTEST:g}؛ پیش‌فرض 1")
    p.add_argument("--lively", type=number(0, 2), default=LIVELY, metavar="عدد", help=f"زنده بودن ریتم و آهنگ: 0 یکنواخت، 1 به اندازهٔ خود گوینده؛ پیش‌فرض {LIVELY:g}")
    p.add_argument("--pitch-range", type=number(0, 3), default=1.0, metavar="عدد", help="دامنهٔ زیروبمی، 0 تا 3؛ پیش‌فرض 1")
    p.add_argument("--seed", type=number(-2**31, 2**31, int), default=0, metavar="عدد", help="عدد دیگر، خواندنی دیگر از همان متن")
    p.add_argument("--details", action="store_true", help="آواها و زمان‌ها را هم بنویس")
    p.add_argument("--voice", type=Path, metavar="فایل", help="صدایی دیگر از پوشهٔ runs، برای آزمایش")
    p.add_argument("--g2p", type=Path, metavar="پوشه", help="مبدل متنی دیگر، برای آزمایش")
    p.add_argument("-h", "--help", action="help", help="همین راهنما")
    p.error = lambda message: fail(translate(message))

    def fail(message, code=2):
        print(f"نشد: {message}", file=sys.stderr)
        raise SystemExit(code)

    a = p.parse_args(argv)
    text = " ".join(a.text)
    if a.file and text:
        fail("هم متن داده‌اید هم --file. فقط یکی را بدهید.")
    if a.file:
        try:
            text = read_file(a.file)
        except FileNotFoundError:
            fail(f"فایل «{a.file}» پیدا نشد.")
        except NotPlain:
            fail(f"«{a.file}» متن ساده نیست (Word، RTF یا PDF است). آن را به شکل متن ساده با پسوند .txt ذخیره کنید؛ در TextEdit: منوی Format، گزینهٔ Make Plain Text.")
        except (OSError, UnicodeDecodeError):
            fail(f"«{a.file}» خواندنی نیست. یک فایل متنی ساده بدهید، بهتر است با کدگذاری UTF-8.")
    elif not a.text and not sys.stdin.isatty():
        text = sys.stdin.read()
    if not text.strip():
        fail('متنی برای خواندن نیست. مثال: bin/hz say "سلام، حال شما چطور است؟" -o salam.wav')
    import soundfile as sf
    a.output = a.output or free_name()
    if not a.output.parent.is_dir():                        # before the work, not after it
        fail(f"پوشهٔ «{a.output.parent}» وجود ندارد. اول آن را بسازید یا جای دیگری را بدهید.")
    if not a.output.suffix or not sf.check_format(a.output.suffix[1:].upper(), "PCM_16"):
        fail(f"نام فایل خروجی باید به .wav یا .flac ختم شود، نه «{a.output.name}».")
    if not any(True for _ in pieces(text)):
        fail("در این متن هیچ واژهٔ خواندنی نیست.")
    x, info = Speaker(a.voice, a.g2p)(text, a.speed, a.pitch_range, a.seed, a.lively)
    try:
        sf.write(a.output, x, 24000, subtype="PCM_16")
    except (OSError, sf.LibsndfileError):
        fail(f"در «{a.output.resolve().parent}» نمی‌شود فایل ساخت. جای دیگری را با -o بدهید.", 1)
    print(a.output.resolve())
    if a.details:
        print(json.dumps(info, ensure_ascii=False, indent=1))


def translate(message: str) -> str:
    """The few complaints of argparse, in Persian."""
    if m := re.match(r"argument ([^:]+): expected one argument", message):
        return f"پس از {m[1].split('/')[-1]} چیزی ننوشته‌اید."
    if m := re.match(r"argument ([^:]+): (.*)", message):
        return f"{m[1].split('/')[-1]}: {m[2]}."
    if m := re.match(r"unrecognized arguments: (.*)", message):
        return f"گزینهٔ «{m[1]}» را نمی‌شناسم. همهٔ گزینه‌ها: bin/hz say --help"
    return message


if __name__ == "__main__":
    main()
