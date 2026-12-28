"""Known slips of the phoneme model and how to put them right.

lexicon.tsv lists single words; an entry applies only when the model gives exactly the listed reading, so a homograph
that it reads differently in another sentence is left alone. The rules below cover whole families of verb forms.
Checked on held-out chapters: word errors fall from 3.2 to 2.6 percent (tools/check_lexicon.py).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .persian import split_ezafe

FILE = Path(__file__).with_name("lexicon.tsv")
NAMES = Path(__file__).with_name("names.tsv")            # word, reading, kind: built by tools/build_names.py
CLASSES = FILE.parent / "lists/classes.tsv"               # word, its classes: see the head of the file
VERSION = 3


@lru_cache(maxsize=1)
def names() -> dict:
    """word: (reading, kind). Kinds: first, surname, person (foreign), place, country, origin, brand, club, dish, ..."""
    rows = [line.split("\t") for line in NAMES.read_text().split("\n") if line and not line.startswith("#")]
    return {w: (r, k) for w, r, k in rows}


def kind(word: str) -> str:
    return names().get(word, ("", ""))[1]


KINDS = dict(first="R", surname="R", person="R", place="R", country="R", brand="R", club="R", organisation="R", title="R", origin="A", month="T", day="T")
HANG = re.compile("\u200c?(ها(ی|یی|یش|یم|یت|یمان|یتان|یشان|مون|تون|شون|ش|م|ت)?|ی|ای|یی|ان|ات|ش|م|ت|مان|تان|شان|مون|تون|شون|تر|ترین|تری|رو|و|ه|ست)$")
OWNER = re.compile("(ش|م|ت|مان|تان|شان|مون|تون|شون)$")


@lru_cache(maxsize=1)
def listed() -> dict:
    rows = (line.split("\t") for line in CLASSES.read_text().split("\n") if line and not line.startswith("#"))
    return {w: c for w, c in rows}


@lru_cache(maxsize=None)
def classes(word: str) -> tuple:
    """(classes, how they were found): 0 in the list, 1 a listed name, 2 through its ending, 3 not at all."""
    if word in listed():
        return listed()[word], 0
    if word in names():
        return KINDS.get(names()[word][1], "N"), 1
    if re.fullmatch("ن?می\u200c?.{2,}", word):
        return "V", 2
    m = HANG.search(word)
    while m and len(word) - (m.end() - m.start()) >= 2:
        base = word[:m.start()]
        if base in listed() or base in names():
            c = listed().get(base) or KINDS.get(names()[base][1], "N")
            return ("O" if OWNER.search(m[0]) and c[0] in "NCRTL" else c.replace("C", "") or "N"), 2
        m = HANG.search(word, m.start() + 1)
    return "", 3


@lru_cache(maxsize=1)
def table() -> dict:
    out = {}
    for line in FILE.read_text().split("\n"):
        if line and not line.startswith("#"):
            word, wrong, right, _ = line.split("\t")
            out[word, wrong] = right
    out.update({(word, "*"): reading for word, (reading, _) in names().items() if reading != "-" and (word, "*") not in out})
    return out


# What may be hung on a word of the table without changing the word itself.
HANGS = re.compile("\u200c?(ها(ی|یی|یش|یم|یت|یمان|یتان|یشان|مون|تون|شون|ش|م|ت)?|ی|ای|یی|ان|ات|ش|م|ت|مان|تان|شان|مون|تون|شون|تر|ترین|تری|چی)")


APART = {("دوران", "ی")}                                     # حرکت دورانی turns, it is no era


def family(word: str, stem: str) -> str | None:
    """The entry for الگوریتم also mends الگوریتم‌های, if its reading begins the same way."""
    t = table()
    for cut in range(len(word) - 1, 2, -1):                # three letters only before a half-space: سرشت is not سرش
        if cut == 3 and word[cut] != "\u200c":
            break
        if word[:cut] in bases() and HANGS.fullmatch(word, cut):
            for wrong, right in bases()[word[:cut]]:
                if (word[:cut], word[cut:]) not in APART and stem.startswith(wrong) and len(stem) > len(wrong) and len(wrong) > 3 and not wrong.endswith("e"):
                    return right + stem[len(wrong):]
    return None


def hung(word: str, stem: str) -> str | None:
    """An ending behind a word whose reading is fixed: کیکم is keyk-am, اپل‌ها is ?apel-hA."""
    base, half, rest = word.partition("\u200cها")
    if half and (base, "*") in table() and "hA" in stem:
        return table()[base, "*"] + stem[stem.rindex("hA"):]
    base = word[:-1]
    if len(base) < 3 or (base, "*") not in table() or base in names() and len(base) < 5 or word in names():
        return None
    fixed, end = table()[base, "*"], re.search("(i|[ae][mtS])$", stem)
    if end and fixed[-1] not in "aAeiou" and (word[-1] == "ی") == (end[1] == "i") and word[-1] in "یمتش":
        return fixed + end[1]
    return None


@lru_cache(maxsize=1)
def bases() -> dict:
    out = {}
    for (word, wrong), right in table().items():
        out.setdefault(word, []).append((wrong, right))
    return out


SUN = {"ت": "t", "ث": "s", "د": "d", "ذ": "z", "ر": "r", "ز": "z", "س": "s", "ش": "S", "ص": "s", "ض": "z", "ط": "t", "ظ": "z", "ل": "l", "ن": "n"}
# How hezar.normalize writes the names of Latin letters.
LETTER_NAMES = {"اِی": "?ey", "بی": "bi", "سی": "si", "دی": "di", "ئی": "?i", "ای": "?i", "اِف": "?ef", "اف": "?ef", "جی": "ji", "اِچ": "?eC", "اچ": "?eC", "آی": "?Ay", "جِی": "jey", "کِی": "key", "اِل": "?el", "ال": "?el",
                "اِم": "?em", "ام": "?em", "اِن": "?en", "ان": "?en", "اُ": "?o", "پی": "pi", "کیو": "kiyu", "آر": "?Ar", "اِس": "?es", "اس": "?es", "تی": "ti", "یو": "yu", "وی": "vi", "دبلیو": "dabeliyu", "ایکس": "?iks", "وای": "vAy", "زِد": "zed"}


def letters(word: str) -> str | None:
    """PNG arrives as پی‌اِن‌جی: letter by letter, not as a Persian word."""
    parts = word.split("\u200c")
    if all(p in LETTER_NAMES for p in parts) and (len(parts) > 1 or word in ("اِی", "اِف", "اِچ", "جِی", "کِی", "اِل", "اِم", "اِن", "اُ", "اِس", "زِد", "کیو", "دبلیو")):
        return "".join(LETTER_NAMES[p] for p in parts)
    return None


def spoken(word: str, stem: str) -> str:
    """Everyday endings: xunam, bastast, midunam, residam, bAhAS."""
    if word in ("به\u200cم", "به\u200cت", "به\u200cش", "به\u200cمون", "به\u200cتون", "به\u200cشون"):
        return "behe" + stem[-1] if len(stem) < 5 else stem
    if re.search("ه\u200cست$", word):
        stem = re.sub("est$", "ast", stem)
    elif re.search("ه\u200c([متش]|[متش]ون|[متش]و)$", word) or re.fullmatch("(خون|هم|خست|بچ)[متش]ون", word):
        if re.search("he?([mtS]|[mtS]un)$", stem) and re.search("[اوی]ه\u200c|متوجه|توجه", word):
            stem = re.sub("he?([mtS]|[mtS]un)$", r"he\1", stem)                  # a sounded he: dAneSgAhemun, motevajjeheS
        else:
            stem = re.sub("e([mtS]|[mtS]un|[mtS]o)$", r"a\1", stem)
    if re.match("(ن?می\u200c?|ب|ن)دون", word):
        stem = stem.replace("don", "dun", 1)
    if re.fullmatch("ن?رسید(م|ی|یم|ید|ین|ند|ن)", word):
        stem = stem.replace("rasid", "resid", 1)
    if re.search("(مون|تون|شون)$", word) and re.search("e[mtS]on$", stem):
        stem = stem[:-2] + "un"                                                  # pArkingemun
    elif re.search("[^اویهس\u200c](مون|تون|شون)$", word) and re.search("[^aAeoiu][mtS]un$", stem) and len(word) > 6:
        stem = stem[:-3] + "e" + stem[-3:]                                       # mASinetun
    if re.fullmatch("نیازم[او]ن(و|م|شو)?", word) or re.match("ضد\u200c?و\u200c?نقیض", word):
        return stem                                                              # our need is no verb with نیا-, and no zedd-e
    if re.match("نیا(زمو|زما|شام|مو|سو|سا|ور|فر|را|می|م)", word):
        stem = re.sub("^niyA", "nayA", stem)                                     # نیاموخت is nay-, نیاز and نیاکان are not
    sun = re.search("[^\u200c]\u200c?ال([تثدذرزسشصضطظلن])", word)
    if sun and len(word) > 5:
        c = SUN[sun[1]]
        stem = re.sub(f"([oae])l(?={c})(?!{c}{c})", rf"\1{c}", stem, count=1)      # vakilorre?AyA
    if word.endswith("الملک"):
        stem = re.sub("(o?)lma?lek$", "olmolk", stem)
    if word.startswith("ضد") and len(word) > 5 and stem.startswith("zed"):
        stem = re.sub("^zedd?e?(?=(.))", lambda m: "zedde" + ("?" if m[1] in "aAeoiu" else ""), stem)
    if word.endswith("الله") and len(word) > 5:
        stem = re.sub("(o?ll)ah$", r"\1Ah", stem)                                # عبدالله, روح‌الله
    if re.fullmatch("باها(م|ت|ش|مون|تون|شون)", word):
        stem = re.sub("^bAha", "bAhA", stem)
    return stem


def verbs(word: str, stem: str) -> str:
    """kon-, xor- and raft- are never kan-, xar- or roft- in these forms."""
    if re.fullmatch("(ن?می\u200c?|ب|ن)کن(م|ی|ه|د|یم|ید|ین|ن|ند)", word) or word in ("کنم", "کنی", "کنیم", "کنید", "کنین", "کنند", "کنن"):
        stem = stem.replace("kan", "kon", 1)
        if word.startswith("ب") and stem.startswith("bek"):
            stem = "bok" + stem[3:]
    elif re.fullmatch("بخور(م|ی|ه|د|یم|ید|ین|ن|ند)?", word):
        stem = re.sub("^bex[ao]r", "boxor", stem)
    elif re.fullmatch("(ن?می\u200c?|ن)?رفت(م|ی|یم|ید|ین|ن|ند|ه|ه‌.*)?", word):
        stem = stem.replace("roft", "raft", 1)
    return stem


def correct(word: str, reading: str) -> str:
    stem, ezafe = split_ezafe(reading)
    if ezafe == "ye" and stem.endswith("e") and word[-1:] not in "هٔی\u0654":
        stem, ezafe = stem[:-1], "e"                    # kenAre-ye for kenAr-e: the ezafe written twice
    if word == "و" and stem in ("v", "?v"):
        stem = "va"
    if word == "و" and stem == "?o":
        stem = "o"                                      # it leans on the word before it: hezAr-o pAnsad
    spelt = letters(word)
    if spelt and (word, "*") not in table():
        return spelt + (f"-{ezafe}" if ezafe else "")
    if (word, "*") in table():
        fixed = table()[word, "*"]
        glued = not fixed.endswith("e") and stem.endswith("e" if word[-1:] not in "هی" else "iye" if word[-1:] == "ی" else "-")      # the ezafe without its hyphen
        if word[-1:] == "ه" and fixed.endswith("e") and stem.endswith("eye") and not ezafe:
            ezafe = "ye"                                                         # seSanbeye
        return fixed + (("ye" if word[-1:] == "ی" else "e") if glued and not ezafe else "") + (f"-{ezafe}" if ezafe else "")
    stem = spoken(word, verbs(word, table().get((word, stem)) or family(word, stem) or hung(word, stem) or stem))
    return stem + (f"-{ezafe}" if ezafe else "")
