"""Persian sound inventory and the rules that turn phoneme strings into model tokens.

Pure functions only. The neural text-to-phoneme model lives in hezar/g2p.py; its output for one word looks
like "ketAb" or "ketAb-e", where -e and -ye mark the ezafe vowel that Persian spelling leaves out.

The token layout is the one tiny-voca uses: <bos>, phones, <sp> between words, punctuation marks as tokens of
their own, <eos>. A parallel feature, called stress in the model, carries 0 for nothing, 1 for the accented
vowel of a word and 2 for the ezafe vowel.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass

from .accent import UNACCENTED, accent

LANGUAGE = "fa-IR"
RULES_VERSION = 2                 # 2: the accent leaves personal endings, pronouns and prefixed verbs (hezar/accent.py)
OLDER_RULES = {"12f9ee9e79e22afd46d3c1943f53a30b9bf9c9e559924c665137264b3d64725e": 1}        # same sounds, other accents: such voices still speak

PAD, BOS, EOS, SP, UNK = "<pad>", "<bos>", "<eos>", "<sp>", "<unk>"
SPECIALS = (PAD, BOS, EOS, SP, UNK)
PUNCTUATION = (",", ".", "?", "!", ";", ":", '"', "'", "(", ")", "—", "…")     # the same rows as the English model
CONSONANTS = ("p", "b", "t", "d", "k", "ɡ", "q", "ʔ", "f", "v", "s", "z", "ʃ", "ʒ", "x", "h", "tʃ", "dʒ", "m", "n", "l", "ɾ", "j")
VOWELS = ("æ", "ɑː", "e", "o", "iː", "uː")
PHONES = CONSONANTS + VOWELS
SYMBOLS = SPECIALS + PUNCTUATION + PHONES                                     # append-only: the order is baked into checkpoints
SYMBOL_TO_ID = {s: i for i, s in enumerate(SYMBOLS)}
PHONE_SET, VOWEL_SET = frozenset(PHONES), frozenset(VOWELS)
PHONE_IDS = frozenset(SYMBOL_TO_ID[p] for p in PHONES) | {SYMBOL_TO_ID[UNK]}
VOWEL_IDS = frozenset(SYMBOL_TO_ID[v] for v in VOWELS)
VOICELESS = frozenset(("p", "t", "k", "f", "s", "ʃ", "x", "h", "tʃ", "ʔ"))
FRICATIVES = frozenset(("f", "s", "ʃ", "x"))

# Letters of the text-to-phoneme model -> inventory.
LETTER = {"a": "æ", "A": "ɑː", "e": "e", "o": "o", "i": "iː", "u": "uː", "p": "p", "b": "b", "t": "t", "d": "d", "k": "k",
          "g": "ɡ", "q": "q", "?": "ʔ", "f": "f", "v": "v", "s": "s", "z": "z", "S": "ʃ", "Z": "ʒ", "x": "x", "h": "h",
          "C": "tʃ", "j": "dʒ", "m": "m", "n": "n", "l": "l", "r": "ɾ", "y": "j"}
MARKS = {"،": ",", ",": ",", ".": ".", "؟": "?", "?": "?", "!": "!", "؛": ";", ";": ";", ":": ":", "…": "…", "(": "(", ")": ")",
         "«": '"', "»": '"', '"': '"', "“": '"', "”": '"', "–": "—", "—": "—", "-": "—", "/": ",", "‘": '"', "’": '"', "'": '"',
         "[": "(", "]": ")", "{": "(", "}": ")", "*": None, "#": None, "+": None, "٪": None, "%": None, "_": None}
ENDING = frozenset((".", "?", "!", "…"))

_LETTERS = {"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "هٔ", "ہ": "ه", "ھ": "ه", "ە": "ه", "ٱ": "ا", "إ": "ا", "ـ": ""}
_LETTERS_TABLE = str.maketrans(_LETTERS)
_STRAY = str.maketrans({"ā": "A", "ō": "o", "ū": "u", "ī": "i", "ē": "e", "š": "S", "ž": "Z", "č": "C", "c": "C", "$": "S", "@": "?", "/": "a", "w": "v", "ʔ": "?", "'": "?", "’": "?", "`": "?"})
_HIDDEN = re.compile("[\u200b\u200d-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad]")


class NothingToPronounce(ValueError):
    """The text has no word to say."""


@dataclass(frozen=True)
class Written:
    """One written word with the marks around it."""
    word: str
    before: tuple = ()
    after: tuple = ()


@dataclass(frozen=True)
class Phonemized:
    symbols: tuple
    ids: tuple
    stress: tuple
    unknown: tuple = ()

    def __len__(self):
        return len(self.ids)


def tidy(text: str) -> str:
    """Letter forms and spacing only. Numbers, Latin and abbreviations are the job of hezar.normalize."""
    text = _HIDDEN.sub("", unicodedata.normalize("NFKC", text).translate(_LETTERS_TABLE))
    text = re.sub(r"\.{2,}", "…", text)
    text = re.sub("\u200c+", "\u200c", text)
    text = re.sub("\u200c(?=\\s|$)|(?<=\\s)\u200c|^\u200c", "", text)
    return re.sub(r"\s+", " ", text).strip()


def written_words(text: str) -> list[Written]:
    """Split tidy text into words, each with the punctuation that touches it."""
    out: list[Written] = []
    loose: list[str] = []
    mark = "[" + re.escape("".join(MARKS)) + "]"
    for piece in re.sub(f"({mark})", r" \1 ", text).split():
        if piece in MARKS:
            m = MARKS[piece]
            if m is None:
                continue
            if m == "(" or (m == '"' and piece in "«“‘[{"):
                loose.append(m)
            elif out:
                last = out[-1]
                if not last.after or last.after[-1] != m:
                    out[-1] = Written(last.word, last.before, last.after + (m,))
        elif re.search(r"[\u0600-\u06ff]", piece):
            out.append(Written(piece, tuple(loose), ()))
            loose = []
    if not out:
        raise NothingToPronounce("the text has no Persian word")
    return out


def for_model(words: list[Written]) -> str:
    """The sentence as the phoneme model wants it: words with the marks that decide phrasing.
    Without a comma the model links neighbours with an ezafe that nobody says."""
    back = {",": "،", "?": "؟", ";": "؛"}
    return " ".join(w.word + "".join(back.get(m, m) for m in w.after if m in ",.?!;:…") for w in words)


def clean_reading(reading: str, w: Written) -> str:
    """Repair the known slips of the phoneme model for one word. Returns e.g. 'ketAb-e'."""
    if "?" in w.after and reading.endswith("?") and not re.search("[عءأؤئ]$", w.word):
        reading = reading[:-1]                                  # it copies a question mark, which is also its glottal stop
    for pair, letter, own, clash in (("sh", "S", "ش", "[سصث]\u200c?[هح]"), ("kh", "x", "خ", "ک\u200c?[هح]"), ("gh", "q", "[قغ]", "گ\u200c?[هح]"),
                                     ("ch", "C", "چ", "$^"), ("zh", "Z", "ژ", "[زذضظ]\u200c?[هح]")):
        if pair in reading and re.search(own, w.word) and not re.search(clash, w.word):
            reading = reading.replace(pair, letter)
    reading = re.sub(r"[^A-Za-z?\-]", "", unicodedata.normalize("NFKC", reading).translate(_STRAY))
    if w.word.endswith("ا") and reading.endswith("a"):
        reading = reading[:-1] + "A"
    stem, ezafe = split_ezafe(reading)
    # Nobody links a word to the next one across a comma or a full stop, unless the ezafe is written.
    if ezafe and any(m in ",.?!;:…—)" for m in w.after) and not re.search("[\u0650\u0654]$", w.word):
        ezafe = ""
    return stem + (f"-{ezafe}" if ezafe else "")


def split_ezafe(reading: str) -> tuple[str, str]:
    m = re.fullmatch(r"(.+?)-(e|ye)", reading)
    return (m[1].replace("-", ""), m[2]) if m else (reading.replace("-", ""), "")


def tokenize(words: list[Written], readings: list[str]) -> Phonemized:
    if len(words) != len(readings):
        raise ValueError("one reading per word")
    symbols, stress, unknown = [BOS], [0], []

    def mark(m):
        if symbols[-1] != m:
            symbols.append(m)
            stress.append(0)

    for w, reading in zip(words, readings):
        for m in w.before:
            mark(m)
        stem, ezafe = split_ezafe(reading)
        if not stem:
            continue
        if symbols[-1] in PHONE_SET or symbols[-1] == UNK:
            symbols.append(SP)
            stress.append(0)
        strong = accent(stem, w.word)
        for i, c in enumerate(stem):
            s = LETTER.get(c)
            if s is None:
                unknown.append(c)
                s = UNK
            symbols.append(s)
            stress.append(1 if i == strong else 0)
        for c in ezafe:
            symbols.append(LETTER[c])
            stress.append(2 if c == "e" else 0)
        for m in w.after:
            mark(m)
    symbols.append(EOS)
    stress.append(0)
    if not any(s in PHONE_SET for s in symbols):
        raise NothingToPronounce("nothing to say")
    return Phonemized(tuple(symbols), tuple(SYMBOL_TO_ID[s] for s in symbols), tuple(stress), tuple(unknown))


def identity() -> dict:
    return {"language": LANGUAGE, "rules_version": RULES_VERSION, "symbols": list(SYMBOLS), "unaccented": sorted(UNACCENTED)}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(identity(), sort_keys=True, ensure_ascii=False).encode()).hexdigest()
