"""Hold a reading against the letters that were written.

Persian spelling hides short vowels, but it shows every consonant and nearly every long a. The phoneme model now and
then drops or swaps one (oftan for گفتن, kuyi for لویی), and it writes the ezafe in several ways, sometimes twice
(mozuye?e for موضوعِ). Here letters and sounds are aligned; a sound that the letters contradict is put right, and the
ezafe always comes out the same way: -e after a consonant, -ye after a vowel.

What the letters cannot decide (short vowels, whether there is an ezafe at all) is left alone.
"""
from __future__ import annotations

import re
from functools import lru_cache

from .persian import Written, clean_reading, split_ezafe

VERSION = 1
SHORT, VOWEL = "aeo", "aAeoiu"
MARKS = re.compile("[\u064b-\u0652\u0670]")                                    # vowel signs; hamza above (0654) stays
SURE = {"ب": "b", "پ": "p", "ت": "t", "ث": "s", "ج": "j", "چ": "C", "ح": "h", "خ": "x", "د": "d", "ذ": "z", "ر": "r", "ز": "z", "ژ": "Z",
        "س": "s", "ش": "S", "ص": "s", "ض": "z", "ط": "t", "ظ": "z", "غ": "q", "ف": "f", "ق": "q", "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n"}
# Said otherwise than written, but not wrong: bread-and-butter assimilations and foreign sounds.
ALSO = {"ن": "m", "ج": "SZ", "ب": "p", "د": "t", "ت": "d", "ک": "g", "ز": "s", "خ": "q", "ق": "x", "غ": "x", "س": "z", "ص": "z"}
SUN = "تثدذرزسشصضطظلن"                                                          # l of the Arabic article vanishes before these
GUTTURAL = "عءئأؤ"
# Second halves of compounds: their alef only carries a short vowel even in the middle of a word (برانگیز, دوراندیش).
CARRIER = re.compile("ا(نگیز|نگار|نگیخ|ندیش|ندوز|نداز|ندود|ندر|نجام|فکن|فروز|فراز|فزا|فزو|فشان|فتاد|فتد|ه‌?میت|حساس|حترام|ستعداد|نرژی|رزش|بزار|خلاق|دب|ثر|طلاع|لله|لدین|بن$|قل|کثر|زظهر|ستقبال|ستفاده|نتفاع|عتماد|نتظار|نکار|قتصاد|جتماع)")
PREFIX = re.compile("(^|.*\u200c)(غیر|قابل|مورد|فوق|ضد|بر|پر|نا|با|هم|سر|پیش|پس|چشم|نرم|سخت|دور|کار|خوش|بد|تیز|پا|رو|سوء|ا|آ)$")
FINE = frozenset(("بالاخره", "بالأخره", "انشاالله", "ان‌شاءالله", "ماشاالله", "ماشاءالله", "علیرغم", "الله"))     # said otherwise than any rule
NEAR = 0.4                                                                      # cost of something unusual that stays as it is
WRONG = 1.0
DOUBT = 1.9                                                                     # more than one contradiction: do not repair, ask again


@lru_cache(maxsize=50000)
def align(word: str, stem: str) -> tuple[float, str, int]:
    """Cheapest way to read these sounds from these letters: (cost, stem put right, sounds after the last letter)."""
    text = MARKS.sub("", word)
    letters = [c for c in text]
    n, m = len(letters), len(stem)

    def begins(i):
        return i == 0 or letters[i - 1] == "\u200c"

    def ends(i):
        return i == n - 1 or letters[i + 1] == "\u200c"

    @lru_cache(maxsize=None)
    def best(i, j, last, first):
        """(cost, output, tail length). last is the sound written before this point, first tells that it opened the word."""
        if i == n and j == m:
            return 0.0, "", 0
        options = []

        def go(cost, out, di, dj):
            c, rest, tail = best(i + di, j + dj, out[-1:] or last, first if not out else not last and len(out) == 1)
            options.append((cost + c, out + rest, tail + dj if i == n else tail))

        c = stem[j] if j < m else ""
        # Sounds without a letter
        if c and c == last and c not in VOWEL:
            go(0.0, c, 0, 1)                                                    # doubled
        elif c in SHORT and c:
            # Only alef and ein let a word begin with a vowel.
            go(0.6 if last and last in VOWEL else WRONG if not last and letters[0] not in "اآٱأإعو" else 0.0, c, 0, 1)
        elif c == "?":
            go(0.1 if not last or last in VOWEL or stem[j + 1:j + 2] in tuple(VOWEL) else NEAR, c, 0, 1)
        elif c == "y":
            go(0.2 if last and last in VOWEL and stem[j + 1:j + 2] in tuple(VOWEL) else NEAR, c, 0, 1)
        elif c == "v":
            go(NEAR if last in ("u", "o") else WRONG + 0.3, c if last in ("u", "o") else "", 0, 1)
        elif c == "A":
            go(WRONG + 0.2, c, 0, 1)
        elif c and c in "iu":
            go(WRONG, c, 0, 1)
        elif c:
            go(WRONG + 0.4, "", 0, 1)
        if i == n:
            return min(options, key=lambda o: o[0]) if options else (99.0, "", 0)
        # The next letter
        L = letters[i]
        if L in SURE:
            s = SURE[L]
            if c == s:
                go(0.0, s, 1, 1)
            elif c and c in ALSO.get(L, ""):
                go(NEAR, c, 1, 1)
            elif c and c not in VOWEL and c not in "?yv":
                go(WRONG, s, 1, 1)                                              # another consonant stands there
            if s == last and i and SURE.get(letters[i - 1]) == s:
                go(0.0, "", 1, 0)                                               # written twice, said once
            if L == "ل" and i and letters[i - 1] == "ا" and i + 1 < n and letters[i + 1] in SUN:
                go(0.0, "", 1, 0)
            if L == "ن" and ends(i) and last == "A":
                go(WRONG, s, 1, 0)
            # The sound is missing: write it before a vowel, so that oftan becomes goftan and not ogftan
            before = "a" if ends(i) and L in "شتم" and i and last and last not in VOWEL else ""
            # No Persian word opens with two consonants: such a repair is a guess.
            cluster = 0.3 if first and last and last not in VOWEL else 0.9 if not last and c and c not in VOWEL else 0.0
            go(WRONG + cluster + (0.0 if c and c in VOWEL else 0.1), before + s, 1, 0)
        elif L in "اٱ":
            if c == "A":
                go(0.0, c, 1, 1)
            if begins(i) or i + 1 < n and letters[i + 1] in "یول" or i and letters[i - 1] in "ویا" or CARRIER.match(text, i) or PREFIX.match(text[:i]):
                go(0.0 if begins(i) else 0.1, "", 1, 0)                          # it only carries the next vowel
            if ends(i) and stem[j:j + 2] == "an":
                go(0.0, "an", 1, 2)                                             # adverbs in -an
            if ends(i) and stem[j:j + 2] == "An" and not letters[i - 1:i] == ["\u200c"]:
                go(WRONG - 0.1, "an", 1, 2)
            if c == "?":
                go(0.2, c, 1, 1)                                                # hamza written as alef: تاثیر
            if ends(i) and i and letters[i - 1] == "و":
                go(0.0, "", 1, 0)
            if c in SHORT and c:
                go(WRONG, "A", 1, 1)
            go(WRONG + 0.3, "A", 1, 0)
        elif L == "آ":
            if c == "A":
                go(0.0, c, 1, 1)
            elif c in SHORT and c:
                go(WRONG, "A", 1, 1)
            go(WRONG + 0.3, "A", 1, 0)
        elif L == "و":
            if c and c in "vuo":
                go(0.0, c, 1, 1)
            if last == "x" or i and letters[i - 1] == "خ":
                go(0.0, "", 1, 0)
            if last == "o":
                go(0.0, "", 1, 0)
            if c == "A" and i + 1 < n and letters[i + 1] in "ةهت":
                go(NEAR, c, 1, 1)
            go(WRONG - 0.2, "", 1, 0)                                           # cannot tell which sound is missing
        elif L == "ی":
            if c and c in "iy":
                go(0.0, c, 1, 1)
                if stem[j:j + 2] == "iy":
                    go(0.0, "iy", 1, 2)
            if c == "A" and (ends(i) or i + 1 < n and letters[i + 1] == "ا"):
                go(0.0, c, 1, 1)
            if c == "e":
                go(0.7, c, 1, 1)
            go(WRONG - 0.2, "", 1, 0)
        elif L == "ه":
            if c == "h":
                go(0.0, c, 1, 1)
            if last == "h" and i and letters[i - 1] in "\u200cه":
                go(0.0, "", 1, 0)                                               # گروه‌ها: said once
            if last and last in "ae" and (ends(i) or letters[i - 1] != "ش"):
                go(0.0 if ends(i) or n - i <= 3 and letters[i + 1] in "متشیاو" else NEAR, "", 1, 0)     # the silent he after a vowel
            if c == "t" and last and last in "ae":
                go(0.1, c, 1, 1)                                                # دایره‌المعارف
            # Between a consonant and a vowel it is often swallowed (CAr for چهار). Lost at the end, in ها or after ش it is a slip.
            slip = ends(i) or begins(i) or letters[i - 1] == "ش" or i > 1 and i >= n - 4 and letters[i + 1] == "ا"
            go(WRONG + (0.0 if c and c in VOWEL else 0.1) if slip else 0.8, "h" if slip else "", 1, 0)
        elif L in GUTTURAL:
            if c == "?":
                go(0.0, c, 1, 1)
            if c == "y" and L == "ئ":
                go(0.1, c, 1, 1)
            go(0.1, "", 1, 0)                                                   # often not heard, never wrong
        else:
            go(0.0, "", 1, 0)                                                   # half-space, hamza above, anything else
        return min(options, key=lambda o: o[0])

    cost, out, tail = best(0, 0, "", False)
    return round(cost, 2), out, tail


MARKED = {"\u064e": "a", "\u0650": "e", "\u064f": "o"}


def obey_marks(word: str, stem: str) -> str:
    """A vowel sign that was written decides: شِش is SeS, هِفدَه hefdah. Only between sounds that can be told apart."""
    if not any(m in word[:-1] for m in MARKED):
        return stem
    out, j = [], 0
    for i, c in enumerate(word):
        sound = SURE.get(c) or ("h" if c == "ه" and stem[j:j + 1] == "h" else None)
        if not sound or j >= len(stem):
            continue
        at = stem.find(sound, j)
        if at < 0 or at - j > 3:
            return stem
        out.append(stem[j:at + 1])
        j = at + 1
        signs = MARKS.match(word, i + 1) and re.match("[\u064b-\u0652\u0670]+", word[i + 1:])[0] or ""
        if stem[j:j + 1] == sound and any(x in MARKED or x == "\u0651" for x in signs):       # doubled: rightly only under a shadda
            out.append(sound if "\u0651" in signs else "")
            j += 1
        sign = next((MARKED[x] for x in signs if x in MARKED), "")
        if sign and i + 1 + len(signs) < len(word):
            out.append(sign)
            following = word[i + 1 + len(signs)]
            if stem[j:j + 1] == "i" and following == "ی" or stem[j:j + 1] == "u" and following == "و":
                stem = stem[:j] + ("y" if following == "ی" else "v") + stem[j + 1:]      # مُمَیز: momayz, not momiz
            elif stem[j:j + 1] in tuple(VOWEL):
                j += 1
            elif stem[j + 1:j + 2] in tuple(SHORT):                              # the vowel stood one sound too late: gram for گِرم
                stem = stem[:j + 1] + stem[j + 2:]
    return "".join(out) + stem[j:]


def join(stem: str, linked: bool) -> str:
    """stem and its ezafe, always written the same way."""
    return stem + ("" if not linked else "-ye" if stem[-1:] in tuple(VOWEL) else "-e")


@lru_cache(maxsize=50000)
def canonical(word: str, reading: str, repair: bool = True) -> str:
    """The reading with its ezafe written one way and, with repair, its contradicted sounds put right."""
    stem, ezafe = split_ezafe(reading)
    bare = MARKS.sub("", word)
    spelled = bare[-1:] == "\u0654" or bare.endswith("ه\u200cی")                 # خانهٔ, خانه‌ی: the ezafe is written
    bare = re.sub("(\u0654|(?<=ه)\u200cی)$", "", bare)
    end = bare[-1:]
    if not stem or not end or stem == "o":
        return reading
    linked = bool(ezafe)
    # The model sometimes writes an ezafe before and after a glottal stop: mozuye?e, jAmeye?eye, sate?he, rafe?e
    at = re.search(f"[{GUTTURAL}]", bare)
    if at and bare[at.start() - 1:at.start()] == "ی":
        stem = re.sub("iye\\?", "i?", re.sub("yeye\\?", "ye?", stem))
    elif at:
        stem = stem.replace("ye?", "?", 1)
    if end == "ح":
        stem = re.sub("e\\?h(e?)$", r"h\1", stem)
    if re.fullmatch("[^اآویه\u200c]{2}ع", bare):
        stem = re.sub("(?<=[^aAeoiu])e\\?(e?)$", r"?\1", stem)
    # A last e or ye that no letter accounts for is the ezafe.
    size = len(stem)
    if end == "ه":
        if re.search("[aeo]ye$|[iAu]yeye$", stem):
            stem = stem[:-2]
        elif stem.endswith("he") and len(bare) > 1 and bare[-2] not in "هح" and not spelled:
            stem = stem[:-1]
    elif size > 2 and stem.endswith("e"):
        stem = re.sub("(ye)+$", "", stem) if re.search("[aAeoiu](ye)+$", stem) or stem.endswith("?ye") and end != "ی" else stem[:-1]
    linked = linked or spelled or len(stem) < size
    if ezafe == "e" and stem.endswith("o"):
        return reading                                                          # نوِ: no-e
    if repair and bare not in FINE:
        cost, right, _ = align(bare, stem)
        if WRONG - 0.15 <= cost < DOUBT and right:
            stem = re.sub("(?<=[^aAeoiu])[aeo]A", "A", right) if not re.search("[aeo]A", stem) else right
    return join(stem, linked)


def cost(word: str, reading: str) -> float:
    """How strongly the letters contradict this reading."""
    bare = re.sub("(\u0654|(?<=ه)\u200cی)$", "", MARKS.sub("", word))
    return 0.0 if bare in FINE else align(bare, split_ezafe(reading)[0])[0]


def settle(raw: str, w: Written, lexicon) -> str:
    """Everything that happens to one word of the phoneme model's output, in order."""
    reading = canonical(w.word, lexicon.correct(w.word, clean_reading(raw, w)))
    reading = lexicon.correct(w.word, reading)                                  # once more, now that a glued ezafe is off
    if any(m in w.word for m in MARKED):
        stem, ezafe = split_ezafe(reading)
        reading = obey_marks(w.word, stem) + (f"-{ezafe}" if ezafe else "")
    stem, ezafe = split_ezafe(reading)
    if ezafe and any(m in ",.?!;:…—)" for m in w.after) and not re.search("[\u0650\u0654]$", w.word):
        return stem                                                             # nobody links across a comma
    return reading
