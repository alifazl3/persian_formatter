"""Persian text normaliser: written text in, the words a reader would say out.

    normalize(text)        clean Persian: letters, optional vowel marks, half-spaces, spaces and ، . ؟ ! ؛ : … ( ) « »
    split_sentences(text)  the same as a list of sentences short enough to speak, each ending in . ؟ ! or …
    number_to_words(n)     a cardinal number in plain spelling

It runs before the phoneme model, which silently deletes digits and Latin letters. The work has three steps:

1. _clean    every character becomes a Persian letter, a printable ASCII character, a known sign or a space
2. _scan     one pass from left to right that stops only at digits, Latin letters and signs and writes them out;
             each rule sees the untouched source on both sides, because the context decides
             (12/5 درصد is a decimal, 12/5/1403 a date, 1/2 لیوان a fraction, استقلال ۲-۱ a result, ۲-۱ نفر a range)
3. _persian  abbreviations, half-spaces, marks and spaces, repeated until nothing changes

Only step 3 can find anything to do in its own output, so normalize(normalize(x)) == normalize(x). A number is never dropped,
except a footnote mark behind a word (بود.[۱], تهران¹).

Where a generated word would be misread by persian-g2p-tiny it carries a vowel mark (نُه, شِش, گِرم, سی‌اُم). Those
spellings were chosen by measurement on 2026-12-23. Words of the user are left alone, except the two that the model
always gets wrong: سی‌ام and هفده.

Usage: python -m hezar.normalize [--sentences] TEXT      (or text on standard input)
"""
from __future__ import annotations

import html
import operator
import re
import unicodedata
from typing import NamedTuple

ZWNJ = "\u200c"
LETTERS = "ءآأؤئابپتثجچحخدذرزژسشصضطظعغفقکگلمنهوۀی"
VOWELS = "\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652"
MARKS = "،.؟!؛:…()«»"
MAX_CHARS = 140  # under 12 s, the longest training clip: the main voice reads 12.1 characters a second (median of 6,926 clips)

W = LETTERS + VOWELS + ZWNJ  # what a written word consists of; \w and \b would split words at the half-space
START, END = f"(?<![{W}])", f"(?![{W}])"
_AT_END = re.compile(r"\s*\Z")


# The usual endings of a counted word, so that سال also covers ساله and سال‌ها, but not سالمند or سالن.
TAIL = f"(?:ه|ۀ|ی|یی|گی)?(?:{ZWNJ}(?!نامه)[{LETTERS}]+|(?<!تن)ها[{LETTERS}]*)?[{VOWELS}]?{END}"


def _half(text: str) -> str:
    """Tables below write the half-space as «_», because the character itself is invisible in an editor."""
    return text.replace("_", ZWNJ)


# ---------------------------------------------------------------- numbers in words

ONES = "صفر یک دو سه چهار پنج شش هفت هشت نه ده یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده".split()
TENS = "بیست سی چهل پنجاه شصت هفتاد هشتاد نود".split()
HUNDREDS = "صد دویست سیصد چهارصد پانصد ششصد هفتصد هشتصد نهصد".split()
SCALES = "هزار میلیون میلیارد تریلیون کوادریلیون کوینتیلیون سکستیلیون سپتیلیون اکتیلیون نونیلیون دسیلیون".split()
NUMBER_WORDS = frozenset(ONES + TENS + HUNDREDS + SCALES)

# Bare, these are also "no", "lung", "village" and "journey", and in short phrases the phoneme model says so.
SPOKEN = {"نه": "نُه", "شش": "شِش", "ده": "دَه", "صفر": "صِفر", "هفده": "هِفدَه"}
POINT = "مُمَیز"


def number_to_words(n: int) -> str:
    """The cardinal in plain spelling, exact for an integer of any size."""
    n = operator.index(n)
    if n < 0:
        return "منفی " + number_to_words(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        head, rest = TENS[n // 10 - 2], n % 10
    elif n < 1000:
        head, rest = HUNDREDS[n // 100 - 1], n % 100
    else:
        power = next(p for p in range(len(SCALES), 0, -1) if n >= 1000**p)
        count, rest = divmod(n, 1000**power)
        head = SCALES[0] if n < 2000 else f"{number_to_words(count)} {SCALES[power - 1]}"
    return f"{head} و {number_to_words(rest)}" if rest else head


def _say(n: int) -> str:
    """The cardinal with the vowel marks that keep the phoneme model from saying another word."""
    return " ".join(SPOKEN.get(w, w) for w in number_to_words(n).split(" "))


def _ordinal(n: int, first: str = "اول") -> str:
    if n == 1:
        return first
    *head, last = number_to_words(n).split(" ")
    last = {"یک": "یکم", "دو": "دوم", "سه": "سوم", "سی": _half("سی_اُم"), "هفده": "هِفدَهم"}.get(last, last + "م")
    return " ".join([SPOKEN.get(w, w) for w in head] + [last])


def _day(n: int) -> str:
    """The day of a month as an ordinal, as in the news. The narrator of the corpus says the plain number («بیست و شش آذر»,
    16 of 16 clips checked); return _say(n) here to follow her."""
    return _ordinal(n)


def _integer(digits: str) -> str:
    if len(digits) > 18:  # nobody listens to quintillions
        return _in_groups(digits)
    if digits[0] == "0" and len(digits) > 1:
        return _group(digits) if len(digits) < 5 else _in_groups(digits)
    return _say(int(digits))


def _decimal(whole: str, frac: str) -> str:
    """۱۲٫۵ is «دوازده و نیم» and ۲٫۳ «دو و سه دهم», as the narrator of the corpus reads them. More than three
    digits are read one by one."""
    frac = frac.rstrip("0")
    if not frac:
        return _integer(whole)
    if len(frac) > 3:
        return f"{_integer(whole)} {POINT} " + " ".join(_say(int(d)) for d in frac)
    part = "نیم" if frac == "5" else f"{_say(int(frac))} {('دهم', 'صدم', 'هزارم')[len(frac) - 1]}"
    return f"{_integer(whole)} و {part}" if whole.strip("0") else part


def _fraction(above: str, below: str) -> str:
    return f"{_say(int(above))} {_ordinal(int(below), 'یکم')}"


def _group(digits: str) -> str:
    """One group of a phone number: leading zeros are spoken, the rest is a normal number."""
    rest = digits.lstrip("0")
    return " ".join([SPOKEN["صفر"]] * (len(digits) - len(rest)) + ([_say(int(rest))] if rest else []))


_CHUNKS = {4: (2, 2), 5: (2, 3), 6: (2, 2, 2), 7: (3, 2, 2), 8: (2, 2, 2, 2), 10: (3, 3, 2, 2), 11: (3, 2, 2, 2, 2)}


def _in_groups(*groups: str) -> str:
    """Digits cut the way people dictate them: 0912, 345, 67, 89."""
    chunks = []
    for digits in groups:
        n, at = len(digits), 0
        sizes = (n,) if n < 4 or n == 4 and digits[0] == "0" != digits[1] else _CHUNKS.get(n) or (3,) * (n // 3 + 1)
        for size in sizes:
            chunks.append(digits[at:at + size])
            at += size
    return "، ".join(_group(c) for c in chunks if c)


# ---------------------------------------------------------------- step 1: characters

_SAME = {  # the same letter in Arabic, Urdu, Kurdish, Pashto and Uyghur text
    "ی": "يىېۍێےۑݷݶ", "ک": "كڪڬڮ", "گ": "ګڰݢڠ", "ه": "ەہھۿ", "ۀ": "ۂۃ", "ا": "ٱإٲٳٵ", "و": "ۆۇۈۉۊۋۅۄۏٶٷ", "ن": "ںڻڼڹ",
    "ت": "ٹټٺٿ", "د": "ڈډڌڎڊ", "ر": "ڑړڕڒږ", "ش": "ښ", "ز": "ځ", "س": "څڛ", "ل": "ڵڶڷ", "ف": "ڤڢڡ", "ب": "ٻڀ", "ج": "ڄڃ",
    "چ": "ڇڿ", "ئ": "ۓٸ", "نگ": "ڭ", "ق": "ڨڧٯ",
}
_SIGNS = {
    "\n": "\n\r\x0b\x0c\x85\u2028\u2029", " ": "\t", "-": "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u02d7\ufe58\ufe63\uff0d",
    '"': "“”„‟″〝〞", "'": "‘’‚‛′`´", "«": "‹《", "»": "›》", "%": "٪", ",": "٬", ".": "۔。", "*": "٭", "/": "∕؍", "#": "№",
    "•": "·●▪■◦‣►▶◆○∙", "…": "⋯", "؟!": "‽", "|": "¦", "°": "º", "£": "₤", ":": "∶", "µ": "μ", ZWNJ: "\u200b\u00ac\x1f",
    "": "ـ™©®℠ªˆ¿¡¨¯¸",
    " تقسیم بر ": "÷", " نامساوی با ": "≠", _half(" کوچک_تر یا مساوی "): "≤", _half(" بزرگ_تر یا مساوی "): "≥", " رادیکال ": "√",
    _half(" بی_نهایت "): "∞", " مثبت منفی ": "±", " سیگما ": "∑Σσ", " دلتا ": "∆Δδ", " انتگرال ": "∫", " تقریباً ": "≈≃",
    " در هزار ": "‰", " بند ": "§", " ، ": "→←⇒⇐⟶➜➔", " آلفا ": "α", " بتا ": "βϐ", " گاما ": "γΓ", " اپسیلون ": "ε", " تتا ": "θ",
    " لاندا ": "λ", " پی ": "π", " فی ": "φϕ", " امگا ": "ωΩ", " اهم ": "Ω", " تاو ": "τ", " رو ": "ρ",
    " بسم الله الرحمن الرحیم ": "﷽",
    "ss": "ßẞ", "ae": "æ", "AE": "Æ", "oe": "œ", "o": "ø", "O": "Ø", "e": "äəɛ", "d": "đð", "l": "ł", "L": "Ł", "i": "ı", "th": "þ",
}
_CYRILLIC = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
                     "a b v g d e yo zh z i y k l m n o p r s t u f kh ts ch sh shch  y  e yu ya".split(" ")))


class _CharMap(dict):
    """Filled on demand, so that any Unicode text costs one dictionary look-up per character."""

    def __missing__(self, code: int) -> str:
        self[code] = new = self.map(chr(code))
        return new

    def map(self, ch: str) -> str:
        kind = unicodedata.category(ch)
        if kind[0] == "Z":
            return " "
        if kind[0] in "MC":  # combining marks, invisible, private and unassigned characters
            return ""
        if (digit := unicodedata.decimal(ch, None)) is not None:
            return str(digit)
        if ch.lower() in _CYRILLIC:
            return _CYRILLIC[ch.lower()]
        plain = unicodedata.normalize("NFKD", ch)
        if plain == ch:
            return " "  # emoji and the letters of other scripts
        if "ⅰ" <= ch <= "ⅿ":
            return plain.upper()  # Roman numerals are read in capitals
        if ch in "⁰¹²³⁴⁵⁶⁷⁸⁹⁻":
            return "^" + self[ord(plain)]
        new = "".join(self[ord(c)] for c in plain)
        apart = kind == "No" and not "₀" <= ch <= "₉" or len(plain) > 3  # ½ ① ﷼, but not ₂ or ﻻ
        return f" {new} " if apart else new


_CHARS = _CharMap({ord(c): c for c in LETTERS + VOWELS + MARKS + ZWNJ + "ة\u0670\u0653\u0654٫⁄×°µ•£$€¥₺₽₹₩₿¢؋"})
_CHARS.update({code: chr(code) for code in range(32, 127)})
_CHARS.update({ord(c): new for table in (_SAME, _SIGNS) for new, old in table.items() for c in old})

_ENTITY = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z]{2,8}[0-9]{0,2});")
_TAG = re.compile(r"</?([A-Za-z][A-Za-z0-9]{0,15})(?:\s[^<>]{0,300})?/?>")
_THIN_SPACE = re.compile("(?<=[0-9۰-۹])[\u00a0\u2009\u202f](?=[0-9۰-۹]{3}(?![0-9۰-۹]))")
_COMPOSED = {"ا\u0653": "آ", "ا\u0654": "أ", "و\u0654": "ؤ", "ه\u0654": "ۀ", "ی\u0654": "ئ"}
# No :3 here: «واحد:۳» and «دما:-۳» are far more common, and a number must never be lost.
_SMILEY = re.compile(r"(?:(?<![A-Za-z0-9])[:;=][-'^]?(?:[)(|/\\]+|[DPpOo](?![A-Za-z0-9]))|(?<!\S):-?\*+|(?<!\S)[)(]+[-'^]?[:;=]|"
                     r"(?<![A-Za-z])[xX]D+(?![A-Za-z])|\^[_.-]*\^)(?=\s|[.!?؟،]|$)")
_REFERENCE = re.compile(r"(?<=[ء-ی۰-۹ًٌٍَُِّٔ.،؛:؟!»)])(?:\[[0-9۰-۹]{1,3}(?:\s?[,،–-]\s?[0-9۰-۹]{1,3}){0,5}\])+(?=[\s.،,؛;:؟?!»)]|$)")  # بود.[۱][۲]
_ANGLE = re.compile("([0-9۰-۹]{1,3})\\s?°\\s?([0-9۰-۹]{1,2})\\s?['’′](?:\\s?([0-9۰-۹]{1,2}(?:[.٫][0-9۰-۹]{1,3})?)\\s?(?:[\"”″]|''))?")
_RAISED = re.compile("[⁰¹²³⁴-⁹]")
_FOOTNOTE = re.compile("(?<=[ء-ی])(?<!متر)(?<!ثانیه)(?<!اینچ)(?<!فوت)(?<!گرم)(?<!ایکس)(?<!وای)([»)،.؟!]?)[⁰¹²³⁴-⁹]+")  # تهران¹, but not متر²
_HEART = re.compile(r"(?<![A-Za-z0-9])(?<![A-Za-z0-9] )<3+(?=\s|[.!?؟،]|$)")  # nobody types it with a Persian digit
_REPAIRS = [(re.compile(pattern), new) for pattern, new in (
    (" {2,}", " "),
    (f"(?<![{LETTERS}{VOWELS}])[{VOWELS}]+", ""),
    (f"([{VOWELS}])\\1+", r"\1"),
    (f"{ZWNJ}+", ZWNJ),
    (f"(?<![{LETTERS}{VOWELS}]){ZWNJ}|{ZWNJ}(?![{LETTERS}])", ""),
)]
_BULLET = re.compile(r"\s*(?:[-*•+>]+\s+|#{1,6}\s+|•+)+")
_NUMBERED = re.compile(r"\s*\(?([0-9]{1,3})\s?(?:[.)]|-(?=\s))\s*(?=[^\s0-9])")
_NEXT_ITEM = re.compile(r"[.؛،]?\s\(?([0-9]{1,3})\s?[.)-]\s+(?=[^\s0-9])")
_FIRST_INSIDE = re.compile(r"(?<=[:.؛،؟!] )\(?(1)\s?(?:[.)]|-(?=\s))\s*(?=[^\s0-9])")
_SECOND_INSIDE = re.compile(r"\s\(?2\s?[.)-]\s+(?=[^\s0-9])")
_WRAPPED = 60  # a line at least this long, without a final mark, was probably cut by its width


def _clean(text: str) -> str:
    if "&" in text:
        text = _ENTITY.sub(lambda m: html.unescape(m[0]), text)
    if "<" in text:
        text = _TAG.sub(lambda m: "\n" if m[1].lower() in ("br", "p", "div", "li", "tr", "h1", "h2", "h3") else "", text)
    text = _THIN_SPACE.sub(",", text)
    if "[" in text:
        text = _REFERENCE.sub("", text)
    if "/-" in text:  # the price ۱۲۰/-
        text = re.sub(r"(?<=[0-9۰-۹])/-(?![0-9۰-۹])", "", text)
    if "->" in text or "<-" in text:  # 0.96 -> 0.98, but x<-5
        text = re.sub(r"\s?-+>\s?|\s<-+\s", " ، ", text)
    if "°" in text:
        text = _ANGLE.sub(lambda m: f"{m[1]} درجه و {m[2]} دقیقه" + (f" و {m[3]} ثانیه" if m[3] else ""), text)
    if "**" in text or "__" in text:  # Markdown: **هدف:** متن
        text = re.sub(r"(?<=[0-9۰-۹])(?:\*{3,}|_{2,})(?=[0-9۰-۹])", " ", text)
        text = re.sub(r"(?<=[0-9۰-۹])\*\*(?=[0-9۰-۹])", "^", text)
        text = re.sub(r"(?<=[^\W_])(?:\*{2,3}|_{2,})(?=[^\W_])", " ", text)
        text = re.sub(r"\*{2,3}|__", "", text)
    if _RAISED.search(text):
        text = _FOOTNOTE.sub(r"\1", text)
    if "<3" in text:
        text = _HEART.sub(_heart, text)
    if "ـ" in text:  # as a dash: تهران ـ ایرنا, ۱۰ـ۱۵ نفر, ۱ـ تعریف
        text = re.sub(r"(?<!\S)ـ+(?!\S)|(?<=[0-9۰-۹٠-٩])\s?ـ+(?=[\s0-9۰-۹٠-٩])", "-", text)
    text = text.translate(_CHARS)
    if "\u0653" in text or "\u0654" in text:
        text = re.sub(f"[اوهی]{ZWNJ}?[\u0653\u0654]", lambda m: _COMPOSED.get(m[0][0] + m[0][-1], m[0][0]), text)
        text = re.sub("[\u0653\u0654]", "", text)
    if "\u0670" in text:  # رحمٰن has a long a; موسیٰ and اللّٰه are read right without the sign
        text = re.sub(f"(?<=[{LETTERS}])(?<![یل])\u0670", "ا", text).replace("\u0670", "")
    if "ة" in text:  # it sounds as t only before the article (دایرة‌المعارف) and after a long a (صلاة)
        text = re.sub("ة(?=ال)", "ة" + ZWNJ, text)
        text = re.sub(f"ة(?=[{VOWELS}]*[{ZWNJ} ]?ال)|(?<=ا)ة", "ت", text).replace("ة", "ه")
    if "^" in text:  # ¹⁰ arrives as ^1^0
        text = re.sub(r"(\^-?[0-9])((?:\^[0-9])+)", lambda m: m[1] + m[2].replace("^", ""), text.replace("^-^", "^-"))
    if any(c in text for c in ":;=^D"):
        text = _SMILEY.sub(_smiley, text)
    for pattern, new in _REPAIRS:
        text = pattern.sub(new, text)
    if '"' in text:
        text = "\n".join(map(_quotes, text.split("\n")))
    return _join_lines(text)


def _in_bracket(m: re.Match) -> bool:
    before = m.string[max(0, m.start() - 60):m.start()]
    return before.count("(") > before.count(")")


def _smiley(m: re.Match) -> str:
    """«(مثال:)» closes a bracket, and «گزینه:D» is an answer."""
    keep = ")" in m[0] and _in_bracket(m) or m[0][-1].isalpha() and _is_option(m)
    return m[0] if keep else " "


def _heart(m: re.Match) -> str:
    """«سن <3 سال» compares."""
    compares = _counted(m.string, m.end()) or _QUANTITY.search(m.string[max(0, m.start() - 30):m.start()])
    return m[0] if compares or re.match(rf"\s(?:باشد|باشه|است|بود|شد|شود){END}", m.string[m.end():m.end() + 9]) else " "


def _quotes(line: str) -> str:
    """Straight quotes become « and » in turn. One after a digit, outside a quotation, is the inch sign."""
    parts, opened, out = line.split('"'), False, []
    for k, part in enumerate(parts[:-1]):
        out.append(part)
        if not opened and part[-1:].isdigit() and not parts[k + 1][:1].isalnum():
            out.append(" اینچ ")
        elif opened or k < len(parts) - 2:  # a last one without a partner is dropped
            out.append("»" if opened else "«")
            opened = not opened
    return "".join(out) + parts[-1]


def _items(line: str) -> str:
    """«۱. سیب ۲. موز» becomes «۱، سیب. ۲، موز», at the start of a line or behind a mark."""
    first = _NUMBERED.match(line)
    if not first:
        first = _FIRST_INSIDE.search(line)
        if not first or not _SECOND_INSIDE.search(line, first.end()):
            return line
    n = int(first[1])

    def item(m):
        nonlocal n
        if int(m[1]) != n + 1:
            return m[0]
        n += 1
        return f". {n}، "

    return f"{line[:first.start()]}{n}، " + _NEXT_ITEM.sub(item, line[first.end():])


def _join_lines(text: str) -> str:
    """A line break ends the sentence, unless a mark already does or the line was only wrapped at its full width."""
    out, last, wrapped = [], "", False
    for line in text.split("\n"):
        bullet = _BULLET.match(line)
        line = _items(line[bullet.end():] if bullet else line).strip()
        if not re.search(f"[{LETTERS}0-9A-Za-z]", line):  # empty, or a ruler
            wrapped = False
            continue
        if last:
            ended = last.rstrip(' )»"')[-1:] in tuple("،.؟!؛:…,;?-")
            out.append(" " if ended or wrapped and not bullet else ". ")
        out.append(line)
        last, wrapped = line, len(line) >= _WRAPPED
    return "".join(out)


# ---------------------------------------------------------------- step 2: digits, Latin letters and signs
#
# A rule is called as rule(text, i, before), where before is the text left of position i. It answers with the words
# to say and the position where reading goes on, or with None when it does not apply. All patterns are bounded.

JALALI = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()
GREGORIAN = "ژانویه فوریه مارس آوریل مه ژوئن ژوئیه اوت سپتامبر اکتبر نوامبر دسامبر".split()
LUNAR = _half("محرم صفر ربیع_الاول ربیع_الثانی جمادی_الاول جمادی_الثانی رجب شعبان رمضان شوال ذی_القعده ذی_الحجه").split()
_MONTH = "(?:" + "|".join(JALALI + GREGORIAN + LUNAR + (
    "امرداد جولای جولایی ژانویۀ فوریۀ مۀ ژوئیۀ آگوست اگوست آپریل می ربیع جمادی ذیقعده ذیحجه ذی").split()) + ")"

_SCALE = "(?:هزار|میلیون|میلیارد|بیلیون|تریلیون|همت)"
MONEY = {"$": "دلار", "€": "یورو", "£": "پوند", "¥": "ین", "₺": "لیر", "₽": "روبل", "₹": "روپیه", "₩": "وون", "¢": "سنت",
         "₿": "بیتکوین", "؋": "افغانی"}
CODES = {"USD": "دلار", "EUR": "یورو", "GBP": "پوند", "JPY": "ین", "TRY": "لیر", "AED": "درهم", "IRR": "ریال", "IRT": "تومان",
         "CHF": "فرانک", "CNY": "یوان", "RUB": "روبل", "INR": "روپیه", "CAD": "دلار کانادا", "AUD": "دلار استرالیا",
         "BTC": "بیتکوین", "ETH": "اتریوم", "USDT": "تتر"}
UNITS = {k: _half(v) for k, v in {
    "kg": "کیلوگرم", "g": "گرم", "gr": "گرم", "mg": "میلی_گرم", "µg": "میکروگرم", "mcg": "میکروگرم", "t": "تُن", "ton": "تُن",
    "km": "کیلومتر", "m": "متر", "dm": "دسی_متر", "cm": "سانتی_متر", "mm": "میلی_متر", "µm": "میکرون", "nm": "نانومتر", "in": "اینچ",
    "inch": "اینچ", "ft": "فوت", "mi": "مایل", "mile": "مایل", "miles": "مایل", "ha": "هکتار", "sqm": "متر مربع", "l": "لیتر",
    "L": "لیتر", "lit": "لیتر", "ml": "میلی_لیتر", "mL": "میلی_لیتر", "cl": "سانتی_لیتر", "dl": "دسی_لیتر", "dL": "دسی_لیتر", "cc": "سی_سی",
    "KB": "کیلوبایت", "kB": "کیلوبایت", "MB": "مگابایت", "GB": "گیگابایت", "TB": "ترابایت", "kb": "کیلوبیت", "Kb": "کیلوبیت",
    "Mb": "مگابیت", "Gb": "گیگابیت", "Kbps": "کیلوبیت بر ثانیه", "kbps": "کیلوبیت بر ثانیه", "Mbps": "مگا_بیت بر ثانیه",
    "Gbps": "گیگابیت بر ثانیه", "Hz": "هرتز", "kHz": "کیلوهرتز", "KHz": "کیلوهرتز", "MHz": "مگاهرتز", "GHz": "گیگاهرتز", "W": "وات",
    "kW": "کیلووات", "KW": "کیلووات", "MW": "مگاوات", "GW": "گیگاوات", "Wh": "وات ساعت", "kWh": "کیلووات ساعت", "V": "ولت",
    "kV": "کیلوولت", "mV": "میلی_ولت", "A": "آمپر", "mA": "میلی_آمپر", "Ah": "آمپر ساعت", "mAh": "میلی_آمپر ساعت", "J": "ژول",
    "kJ": "کیلوژول", "cal": "کالری", "kcal": "کیلوکالری", "N": "نیوتن", "Pa": "پاسکال", "kPa": "کیلوپاسکال", "MPa": "مگاپاسکال",
    "bar": "بار", "atm": "اتمسفر", "dB": "دسی_بِل", "hp": "اسب بخار", "MP": "مگاپیکسل", "px": "پیکسل", "fps": "فریم بر ثانیه",
    "rpm": "دور در دقیقه", "mph": "مایل بر ساعت", "kph": "کیلومتر بر ساعت", "kmh": "کیلومتر بر ساعت", "h": "ساعت", "hr": "ساعت",
    "hrs": "ساعت", "min": "دقیقه", "mins": "دقیقه", "s": "ثانیه", "sec": "ثانیه", "ms": "میلی_ثانیه", "µs": "میکروثانیه",
    "ns": "نانوثانیه", "tsp": "قاشق چای_خوری", "tbsp": "قاشق غذاخوری", "cup": "پیمانه", "cups": "پیمانه", "oz": "اونس", "lb": "پوند", "lbs": "پوند", "mol": "مول"}.items()}
# After a number these are units, but bare the phoneme model says "warm" for گرم, "muddled" for درهم and so on.
UNIT_SOUND = {_half(k): _half(v) for k, v in {
    "گرم": "گِرم", "میلی_گرم": "میلی_گِرم", "میکروگرم": "میکروگِرَم", "کیلوگرم": "کیلوگِرم", "درهم": "دِرهم", "هرتز": "هِرتز", "کیلوهرتز": "کیلوهِرتز",
    "مگاهرتز": "مِگاهرتز", "مگابیت": "مگا_بیت", "ترابایت": "ترا_بایت", "یوان": "یوآن", "نیوتن": "نیوتُن", "میلی_لیتر": "میلی لیتر",
    "تتر": "تِتِر", "ین": "یِن", "بیت_کوین": "بیتکوین"}.items()}

# what follows a number
_SCALE_TAIL = _SCALE + TAIL
_MONEY_AFTER = re.compile(rf"\s?(?:(?:توما?ن|ریال|دلار|یورو|پوند|درهم|دینار|لیر|روپیه|فرانک|یوان|روبل|کرون|ت{END}){TAIL}|"
                          rf"[{''.join(MONEY)}]|(?:{'|'.join(CODES)})(?![A-Za-z]))")
_MEASURE_AFTER = re.compile(
    rf"\s?(?:%|°|{_SCALE_TAIL}|(?:درصد|برابر|درجه|ریشتر|(?:کیلو|سانتی|میلی|میکرو|نانو|دسی)?{ZWNJ}?\s?(?:متر(?:مربع|مکعب)?|گرم|لیتر)|کیلو|سانت|"
    rf"اینچ|فوت|مایل|تن|هکتار|سی{ZWNJ}?سی|ساعت|دقیقه|ثانیه|سال|ماه|روز|هفته|(?:کیلو|مگا|گیگا|ترا)?(?:وات|بایت|هرتز|بیت|پیکسل)|گیگ|مگ|"
    rf"ولت|آمپر|کالری|کیلوکالری|بار|اسب|واحد|بشکه|قیراط|مثقال|گالن|جریب|فرسخ|نمره|امتیاز|دور|مرتبه|طبقه|گرید|سطل|کیسه){TAIL}|"
    r"[A-Za-z]{1,4}(?:/[a-z]{1,2})?(?![A-Za-z]))")
_COUNTED_AFTER = re.compile(rf"\s?(?:%|{_SCALE_TAIL}|(?:نفر|عدد|سال|کیلو|متر|گرم|لیتر|درصد|واحد|بار|دستگاه|سهم|رأی|رای|تن|صفحه|برگ|جلد|مورد|کتاب|"
                            rf"قسمت|خانوار|کشور|شهر){TAIL})")
_DISCRETE_AFTER = re.compile(  # nobody counts these in thousandths, so ۱٫۲۵۰ خانوار is 1250
    rf"\s?(?:نفر|عدد|دستگاه|سهم|رأی|رای|صفحه|جلد|مورد|کتاب|خانوار|خانواده|کشته|زخمی|مجروح|شهید|فقره|رأس|اصله|دانش{ZWNJ}?آموز|دانشجو|کارگر|کارمند|"
    rf"مسافر|زائر|بیمار|مبتلا|فوتی|پرونده|خودرو|تماشاگر|هوادار|داوطلب|عضو|کاربر|فالوور|فالوئر|لایک|بازدید|واحد{ZWNJ}?\s?مسکونی|"
    rf"بشکه|مرتبه|دور|امتیاز|طبقه|کیسه|سطل|گالن){TAIL}")
_KITCHEN_AFTER = re.compile(rf"\s?(?:(?:لیوان|پیمانه|قاشق|فنجان|استکان|بسته|حبه|دور|کیسه|سطل|مثقال|قیراط|گالن|جریب|بشکه|نمره|امتیاز|طبقه|مرتبه){TAIL}|ق[. ]\s?[غچ]{END}|ق\.\s?[مس]{END}|(?:tsp|tbsp|cups?)(?![A-Za-z]))")
_KILO_AFTER = re.compile(rf"\s?کیلو(?:یی?)?{END}(?!\s?(?:متر|گرم|بایت|وات|هرتز|وزن|کم|اضافه|لاغر|چاق))")
_INCH_AFTER = re.compile(rf"\s*(?:اینچ{TAIL}|in(?:ch)?(?![a-z]))")
_LINK = re.compile(r"\s?(?:تا|الی|به|و|یا|،|-)\s?-?[0-9]+(?:[.٫/,٬][0-9]+)*(?![0-9])")


def _unit_place(text: str, end: int) -> int:
    """Where the unit of a number is written. «از ۷/۸ به ۸/۲ درصد» names it only once, behind the last number."""
    for _ in range(3):
        if _MEASURE_AFTER.match(text, end) or _MONEY_AFTER.match(text, end) or _KITCHEN_AFTER.match(text, end) or not (m := _LINK.match(text, end)):
            break
        end = m.end()
    return end


_TEAMS = (  # beside «۱-۲» they make it a result, not a range
    rf"(?:استقلال|پرسپولیس|سپاهان|تراکتور(?:سازی)?|فولاد|ذوب{ZWNJ}?\s?آهن|گل{ZWNJ}?\s?گهر|ملوان|نساجی|آلومینیوم|هوادار|پیکان|خیبر|چادرملو|سایپا|"
    rf"رئال(?: مادرید)?|بارسا|بارسلونا|اتلتیکو|سویا|والنسیا|بایرن(?: مونیخ)?|دورتموند|لایپزیگ|لورکوزن|شالکه|(?:منچستر|من)[{ZWNJ} ]?(?:سیتی|یونایتد)|"
    rf"لیورپول|آرسنال|چلسی|تاتنهام|نیوکاسل|اورتون|یوونتوس|یووه|میلان|اینتر|رم|ناپولی|لاتزیو|آتالانتا|پاری{ZWNJ}?\s?سن{ZWNJ}?\s?ژرمن|لیون|مارسی|موناکو|"
    "آژاکس|پورتو|بنفیکا|النصر|الهلال|الاتحاد|الاهلی|السد|العین|ایران|عراق|ژاپن|کره(?: جنوبی)?|عربستان|قطر|امارات|ازبکستان|استرالیا|آلمان|فرانسه|اسپانیا|"
    "انگلیس|انگلستان|ایتالیا|برزیل|آرژانتین|پرتغال|هلند|بلژیک|کرواسی|مراکش|آمریکا|لهستان|صربستان|ترکیه|روسیه|سوئیس|سوئد|دانمارک|اتریش|اروگوئه|مکزیک|کانادا|چین)")
_TEAM_BEFORE = re.compile(rf"(?<!در )(?<!از )(?<!به )(?<!برای ){START}{_TEAMS}\s?(?:\([0-9]{{1,2}}\)\s?)?$")
_TEAM_AFTER = re.compile(rf"\s?(?:\([0-9]{{1,2}}\)\s?)?{_TEAMS}{END}")
_SPORT = re.compile(rf"{START}(?:برد|بردند|بردیم|باخت|باختند|باختیم|شکست|مغلوب|پیروز|پیروزی|غلب[هۀ]|حریف[{LETTERS}]*|فینال|مسابق[هۀ]|مسابقات|والیبال|بسکتبال|"
                    rf"هندبال|فوتبال|فوتسال|تنیس|بدمینتون|لیگ|تیم|ست|گیم|نیم[هۀ]){END}")
_PAIR = r"[0-9]{1,3}\s?-\s?[0-9]{1,3}"
_PAIRS_BEFORE = re.compile(rf"(?<![0-9/.-])(?:{_PAIR}\s?(?:،|,|و)\s?){{1,6}}$")
_PAIRS_AFTER = re.compile(rf"(?:\s?(?:،|,|و)\s?{_PAIR}(?![0-9/.-])){{1,6}}")


def _set_scores(before: str, a: int, b: int, text: str, end: int) -> bool:
    """«۶-۴، ۳-۶، ۷-۵»: one falling pair in a list shows that all of them are results."""
    left, right = _PAIRS_BEFORE.search(before), _PAIRS_AFTER.match(text, end)
    pairs = re.findall(r"([0-9]+)\s?-\s?([0-9]+)", (left[0] if left else "") + (right[0] if right else ""))
    return bool(pairs) and any(int(x) > int(y) for x, y in [*pairs, (a, b)]) and not _counted(text, right.end() if right else end)


def _counted(text: str, end: int) -> bool:
    """Something is counted here, so the number is an amount and no result; but «۳-۱ برابر لهستان» is one."""
    return bool(_MEASURE_AFTER.match(text, end) or _COUNTED_AFTER.match(text, end)) and not re.match(r"\s?برابر", text[end:end + 7])


def _cue(words: str, gap: str = r"\s?") -> re.Pattern:
    """A word that stands before a number and decides how it is read. It must be a whole word: ست is also in است."""
    return re.compile(rf"{START}(?:{words}){gap}$")


# what stands before a number
_LISTED = re.compile(r"[0-9][,،/]$")
_PLURAL = re.compile(rf"(?:های|{START}(?:صفحات|اعداد|ارقام|بین|میان))\s?$")
_VERSION = re.compile(rf"(?:{START}(?:نسخ[هۀ]|نسخه{ZWNJ}ی|ورژن|ویرایش|اندروید|ویندوز|پایتون|بلوتوث|فریمور)|[A-Za-z]-?)\s?$")
_SECTION = _cue("شکل|جدول|نمودار|تصویر|بند|بخش|ماد[هۀ]|تبصر[هۀ]|تمرین|معادل[هۀ]|رابط[هۀ]|پیوست|مثال|قضی[هۀ]|فرمول")
_GRADE = _cue("معدل|نمر[هۀ]|میانگین|امتیاز", "[^0-9]{0,12}")
_MARK = _cue("نمر[هۀ]", r"\s?:?\s?")
_SHARE = _cue("(?:سهم|احتمال|شانس|کسر|ارث|نسبت)(?:ش|شان)?" + END, "[^0-9]{0,12}")
_PLATE = _cue(f"(?:پلاک|قطع[هۀ]|واحد|نام[هۀ]|پروند[هۀ]|شمار[هۀ]|ماد[هۀ]|بند|کلاس|کوچ[هۀ]|بلوک|اتاق|زنگ|فاز|بن{ZWNJ}?بست)(?:{ZWNJ}?ی)?",
              r"\s?:?\s?(?:[0-9]{1,4}/[0-9]{1,4}\s?(?:و|یا|تا|،)\s?){0,3}")
_OWN = f"(?:م|ت|ش|ی|{ZWNJ}[{LETTERS}]+)?{END}"
_QUANTITY = _cue("(?:قد|وزن|سن|دما|تب|معدل|نمر[هۀ]|میانگین|امتیاز|ضریب|نرخ|تورم|رشد|سود|شاخص|بزرگ[یا]|شدت|سرعت|طول|عرض|ارتفاع|عمق|قطر|تراز|"
                 "معیار|واریانس|کراتینین|پتاسیم|کلسیم|هموگلوبین|اوریک|آلبومین)" + _OWN, "[^0-9]{0,12}")
_PRICE_SAID = _cue(f"(?:قیمت|رهن|اجار[هۀ]|ودیع[هۀ]|پول(?:[{ZWNJ} ]?پیش)?|وام|بدهی|سرمای[هۀ]|حقوق|درآمد|هزین[هۀ]|خسارت|جریم[هۀ]|مهری[هۀ]|بودج[هۀ]|"
                   "ارزش|مبلغ|پرداخت|فی)" + _OWN, "[^0-9]{0,12}")
_PRICE_NEXT = re.compile(rf"\s?(?:رهن|اجاره|ودیعه|وام|پول|نقد|قسط|چک|بدهکار|بدهی|طلب|خرید[{LETTERS}]*|فروخت[{LETTERS}]*|ن?می[{ZWNJ} ]?(?:ارز|خر|فروش)[{LETTERS}]*){END}")
_ESTATE = _cue(f"(?:آپارتمان|زمین(?![هۀ])|خانه|خونه|ویلا|باغ|ملک|سوله|مغازه|دفتر|متراژ|مساحت|زیربنا|بنا|حیاط|سالن|پارچه|کابل|طناب){TAIL}", "[^0-9]{0,12}")
_PRESSURE = _cue(f"فشار[مشت]?(?: خون[مشت]?(?: [{LETTERS}]{{2,8}})?)?", r"\s?:?\s?")
_SCORE = _cue("(?:نتیج[هۀ]|برد|باخت|شکست|پیروزی?|مساوی|تساوی|بازی|گل|ست|گیم|مسابق[هۀ])" + END,
              r"[^0-9.]{0,20}(?:[0-9]{1,3}\s?-\s?[0-9]{1,3}(?:\s?[،,]\s?|\sو\s)){0,6}")
_RESULT_ENDS = re.compile(rf"\s?(?:$|[^{W} ]|(?:شد|شکست|برد|بردند|بردیم|باخت|باختند|باختیم|به|در|از|و|که|را|مقابل|برابر|تمام|مساوی|پایان|پیروز|رسید){END})")

_RESULT_SAID = re.compile(rf"\s?(?:$|[^{W} ]|(?:شد|شکست|برد|بردند|بردیم|باخت|باختند|باختیم|مقابل|برابر|تمام|مساوی|پایان|پیروز|رسید){END})")

_GROUPED = re.compile(  # 1,234,567.89   1.234.567,89   1.234,56
    r"(?:(?P<w1>[1-9][0-9]{0,2}(?:[,،][0-9]{3})+)(?![0-9])(?:[.٫](?P<f1>[0-9]+))?"
    r"|(?P<w2>[1-9][0-9]{0,2}(?P<mark>[.٫'/])[0-9]{3}(?:(?P=mark)[0-9]{3})+)(?![0-9])(?:,(?P<f2>[0-9]+))?"
    r"|(?P<w3>[1-9][0-9]{0,2}\.[0-9]{3}),(?P<f3>[0-9]{1,2})(?![0-9]))")
_SPACED = re.compile(r"[1-9][0-9]{0,2}(?: [0-9]{3})+(?![0-9])")
_PLAIN = re.compile(r"([0-9]+)(?:([.٫,،/⁄'])([0-9]+))?")


class _Number(NamedTuple):
    words: str
    end: int
    whole: str = ""  # digits before the decimal mark; empty for a fraction and the like
    frac: str = ""


def _number(text: str, i: int, before: str) -> _Number:
    """Read one written number. What stands around it decides between thousands, decimal and fraction."""
    listed = _LISTED.search(before)  # ۱,۲,۳ and ۱۲،۱۵۰،۲۳۰
    plural = listed or _PLURAL.search(before)
    if (m := _GROUPED.match(text, i)) and not (plural and "،" in m[0]):
        whole = re.sub("[^0-9]", "", m["w1"] or m["w2"] or m["w3"])
        frac = m["f1"] or m["f2"] or m["f3"] or ""
        return _Number(_decimal(whole, frac), m.end(), whole, frac)
    if (m := _SPACED.match(text, i)) and (m[0].count(" ") > 1 or _MONEY_AFTER.match(text, m.end())):
        whole = m[0].replace(" ", "")
        return _Number(_integer(whole), m.end(), whole)

    m = _PLAIN.match(text, i)
    a, sep, b = m.groups()
    end = m.end()
    alone = _Number(_integer(a), m.end(1), a)
    if not sep or listed or text[end:end + 1] == sep and text[end + 1:end + 2].isdigit():
        return alone
    if sep in "/⁄":
        return _slash(text, before, a, b, end, sep) if len(a) < 7 and len(b) < 7 else alone
    at = _unit_place(text, end) if sep in ".٫" else end
    measured = _MEASURE_AFTER.match(text, at)
    if len(b) == 3 and len(a) < 4 and a[0] != "0" and sep != "," and (_MONEY_AFTER.match(text, at) or sep in ".٫" and (
            _DISCRETE_AFTER.match(text, at) or not measured and (b[1:] == "00" or _PRICE_SAID.search(before)))):
        return _Number(_integer(a + b), end, a + b)  # ۱۲.۵۰۰ تومان
    if sep in ".٫" and (_VERSION.search(before) or _SECTION.search(before)):
        return _Number(f"{_group(a[-9:])} {POINT} {_group(b[-9:])}", end)
    few = len(a) == len(b) == 1 and int(b) == int(a) + 1  # ۲،۳ سال
    if sep == "," and plural or sep == "،" and (few or len(b) > 2 or not measured) or sep == "'":
        return alone
    return _Number(_decimal(a, b), end, a, b)


_DENOMINATORS = (12, 15, 16, 20, 24, 30, 32, 40, 50, 60, 64, 100, 1000)
_NO_WHOLE = re.compile(  # nothing follows that ۱/۵ could be a fifth of: end, mark, sign, digit, verb or small word
    rf"\s*(?:$|[^{W} ]|(?:و|یا|تا|به|در|با|بر|برای|که|هم|نیز|اما|ولی|پس|اگر|چون|از(?=\s?[0-9])|است|بود|باشد|باشه|شد|شده|شود|نشد|رسید|رسیده|"
    rf"گرفت|گرفته|گرفتم|داشت|دارد|داره|یافت|کرد|کرده|اعلام|گزارش|ثبت|برآورد|افزایش|کاهش|بیشتر|کمتر|بالاتر|پایین{ZWNJ}?تر|ن?می(?:{ZWNJ}[{LETTERS}]+)?){END})")
_BESIDE_FRACTION = re.compile(rf"\s?(?:تا|الی|و|یا)\s?(?:یک[{ZWNJ} ](?!و )[{LETTERS}]+م{END}|1/(?:{'|'.join(map(str, _DENOMINATORS))})(?![0-9]))")
_BESIDE_AFTER = re.compile(r"\s?(?:به|تا|الی|و|یا|،|-)\s?([0-9]{1,6})[/.٫]([0-9]{1,6})(?![0-9/])")
_BESIDE_BEFORE = re.compile(r"(?<![0-9/])([0-9]{1,6})[/.٫]([0-9]{1,6})\s?(?:به|تا|الی|و|یا|،|-)\s?$")


def _beside_decimal(text: str, end: int, before: str) -> bool:
    """«از ۱/۲ به ۲/۱ رسید»: a neighbour that can only be a decimal makes this number one too."""
    return any(m and (int(m[1]) >= int(m[2]) or len(m[2]) == 2 and int(m[2]) not in _DENOMINATORS)
               for m in (_BESIDE_AFTER.match(text, end), _BESIDE_BEFORE.search(before)))


def _slash(text: str, before: str, a: str, b: str, end: int, sep: str) -> _Number:
    """In Persian ۱/۲ میلیون is 1.2 million, but ۱/۲ لیوان is half a glass and ۲/۳ مردم two thirds of the people."""
    x, y = int(a), int(b)
    decimal, fraction = _Number(_decimal(a, b), end, a, b), _Number(_fraction(a, b), end)
    at = end if _PRESSURE.search(before) or _PLATE.search(before) else _unit_place(text, end)
    measured, kitchen, money = _MEASURE_AFTER.match(text, at), _KITCHEN_AFTER.match(text, at), _MONEY_AFTER.match(text, at)
    hours = text.startswith("ساعت", end + 1)
    kilo = _KILO_AFTER.match(text, end) and not _QUANTITY.search(before)  # half a kilo of meat; but وزن ۳/۴ کیلو
    if sep == "⁄":  # it came from ½
        return _Number("نیم", end) if a + b == "12" and (measured or kitchen) else fraction
    if len(b) == 3 and len(a) < 4 and a[0] != "0" and (  # ۱۲/۵۰۰ تومان, but ۱/۱۰۰
            money or _DISCRETE_AFTER.match(text, at) or b[1:] == "00" and a not in ("1", b) and not measured):
        return _Number(_integer(a + b), end, a + b)
    if a[0] == "0" or b[0] == "0":
        return decimal
    # What follows decides first, then what stands before.
    if x < y and (hours and y < 5 or y in (2, 3, 4, 8) and (kitchen or _INCH_AFTER.match(text, at)) or kilo and y in (2, 4) and x % 2):
        return _Number("نیم", end) if (hours or kilo) and y == 2 else fraction
    if measured or kitchen and y == 5 or money or _AT_HOUR.search(before):  # ساعت ۴/۵ صبح
        return decimal
    if {a, b} == {"24", "7"}:
        return _Number("بیست و چهار ساعته و هفت روز هفته", end)
    if _PRESSURE.search(before):
        return _Number(f"{_say(x)} روی {_say(y)}", end)
    if x == y > 9 or x <= y and y in (5, 10, 20, 100) and _GRADE.search(before):
        return _Number(f"{_say(x)} از {_say(y)}", end)
    if x in (20, 100) and 9 < y < x and _MARK.search(before):  # نمره ۲۰/۱۸, typed from right to left
        return _Number(f"{_say(y)} از {_say(x)}", end)
    if _PLATE.search(before) and not _GRADE.search(before):  # کلاس ۲/۱, but میانگین کلاس ۱۴/۲
        return _Number(f"{_say(x)}، {_say(y)}", end)
    odd = y > 10 and y not in _DENOMINATORS or (x, y) == (2, 4)  # ۱/۷۵ and ۳/۱۴ are no fractions
    if x >= y or odd or _GRADE.search(before) or _QUANTITY.search(before) or _beside_decimal(text, end, before):
        return decimal
    return decimal if 4 < y < 10 and _NO_WHOLE.match(text, end) and not (_SHARE.search(before) or _BESIDE_FRACTION.match(text, end)) else fraction  # تورم به ۲/۵ رسید, but ۲/۵ مردم


# ---- a number with everything that belongs to it

_MIXED = re.compile(r" ([1-9])[/⁄]([2-9])(?![0-9/])")
_PERCENT = re.compile(rf"\s?%\s?(ی{END})?")
_BELOW_ZERO = re.compile(r"-\s?(?=(?:تا\s?[+-]?[0-9]{1,2}\s?[+-]?\s?)?(?:درجه|°))")
_SIGN_BEHIND = re.compile(rf"([+-])(?=\s*(?:$|[،.؛:)]|(?:و|است|بود|شد|پارکینگ|انباری?|صدرنشین){END}))")
_SIGNED = _cue("(?:چشم|راست|چپ|نمر[هۀ]|عینک|عدسی|لنز|دیوپتر|اسفر|سیلندر|تراز|تفاضل|دما)" + _OWN, "[^؟!]{0,30}")
_FLOOR = _cue(f"طبق[هۀ](?:{ZWNJ}?ی)?|دمای?|تفاضل(?: گل)?")
_DEGREES = re.compile(r"\s?°\s?([CFcf](?![A-Za-z]))?")
_LETTER_SCALE = re.compile(r"\s?(K|k|M|B|T|bn|mn|[Mm]illion|[Bb]illion|[Tt]rillion|[Tt]housand)(?![A-Za-z0-9])")
_LETTER_SCALES = {"k": "هزار", "thousand": "هزار", "m": "میلیون", "mn": "میلیون", "million": "میلیون", "b": "میلیارد", "bn": "میلیارد",
                  "billion": "میلیارد", "t": "تریلیون", "trillion": "تریلیون"}
_CROWD = re.compile(rf"\s?(?:نفر|فالوئر|فالوور|دنبال|بازدید|لایک|کاربران?|ممبر|عضو|دانلود|توما?ن){TAIL}")
_CURRENCY = re.compile(rf"\s?([{''.join(MONEY)}]|(?:{'|'.join(CODES)})(?![A-Za-z]))")
_TOMAN = re.compile(rf"\s?ت{END}")
_SHORT_SCALE = re.compile(r"\s?([مه])(?=\s?توما?ن)")
_PRICE_SCALE = re.compile(rf"\s?({_SCALE}(?![{LETTERS}])|(?:[KkMmBbT]|bn|mn|[Mm]illion|[Bb]illion|[Tt]rillion|[Tt]housand)(?![A-Za-z0-9]))")
_PRICE_TO = re.compile(rf"\s?-\s?[{''.join(MONEY)}]?\s?(?=[0-9])")
_MILLIONS = re.compile(rf"\s?م{END}(?:\.(?=[ \t]*\S))?")
_SCIENTIFIC = re.compile(r"[eE]([+-]?)([0-9]{1,3})(?![0-9A-Za-z])")  # 1.3e-4
_OUT_OF = re.compile(r"\s?/\s?([1-9][0-9]{0,2})(?:[.٫]0+)?(?![0-9/.٫])")
_JAM_SPOON = re.compile(rf"\s?ق[. ]\s?م{END}(?:\.(?=[ \t]*\S))?(?=\s[{LETTERS}])")
_ERA_SAID = _cue("سال|قرن|سد[هۀ]|هزار[هۀ]", "[^0-9]{0,8}")
_CENTS = {"دلار": "سنت", "یورو": "سنت", "پوند": "پِنس"}
_MODEL = re.compile(r"(?:[A-Za-z]-?|(?<![A-Za-z])(?:i[3579]-|(?:iPhone|Galaxy|Redmi|Note|Poco|Pixel|RTX|GTX|RX|(?:Ryzen|Core Ultra) [3579])\s)|"
                    rf"{START}(?:آیفون|آی{ZWNJ}?فون|گلکسی|ردمی|نوت|پوکو|پیکسل|رایزن [3579])\s)$", re.I)
_MODEL_TAIL = re.compile(r"(\s?Ti(?: Super)?|[A-Za-z]{1,3}(?:[0-9](?![0-9]))?)?(\+(?!\s?[0-9A-Za-z]))?(?![A-Za-z0-9])")
_SEAT = _cue("صندلی|ردیف|گیت|واحد|بلوک|کلاس|اتاق|سوئیت")


def _model(text: str, end: int, before: str):
    """i7-13700K, A52s, 3060 Ti, S21+, صندلی 12B"""
    if _SEAT.search(before):
        return (_spell(text[end]), end + 1) if re.match("[A-Z](?![A-Za-z0-9])", text[end:end + 2]) else None
    m = _MODEL_TAIL.match(text, end) if _MODEL.search(before) else None
    if not m or not m[0] or m[1] and (len(m[1]) > 1 and m[1] in UNITS or m[1] == "G"):
        return None
    said = [_latin_word(part) if part.isalpha() else _say(int(part)) for part in re.findall("[A-Za-z]+|[0-9]", m[1] or "")]
    return " ".join(said + ["پِلاس"] * bool(m[2])), m.end()


def _amount(text: str, i: int, before: str):
    n = _number(text, i, before)
    words, end = n.words, n.end
    small = int(n.whole) if n.whole and not n.frac and len(n.whole) < 5 else None

    if n.whole and not n.frac and (tail := _model(text, end, before)):
        return f"{words} {tail[0]}", tail[1]

    if small is not None and (m := _MIXED.match(text, end)) and m[1] < m[2]:  # ۲ ۱/۲
        words, end, small = f"{words} و {'نیم' if m[1] + m[2] == '12' else _fraction(m[1], m[2])}", m.end(), None
    if m := _PERCENT.match(text, end):
        return f"{words} درصد{m[1] or ''}", m.end()
    if m := _BELOW_ZERO.match(text, end):  # ۵- درجه, typed from right to left
        words, end = "منفی " + words, m.end()
    if (m := _SIGN_BEHIND.match(text, end)) and (before[-1:] == "(" and text[m.end():m.end() + 1] == ")"
                                                   or (_SIGNED if n.frac else _FLOOR).search(before)):
        return f"{'مثبت' if m[1] == '+' else 'منفی'} {words}", m.end()  # چشم چپ ۱.۷۵-, طبقۀ ۲-
    if m := _DEGREES.match(text, end):
        return words + {"c": _half(" درجۀ سانتی_گراد"), "f": " درجۀ فارنهایت"}.get((m[1] or "").lower(), " درجه"), m.end()
    if m := _LETTER_SCALE.match(text, end):
        if m[1] == "K" == text[end] and small in (2, 4, 5, 8) and not _CROWD.match(text, m.end()):
            return f"{words} کِی", m.end()  # the resolution of a screen
        if len(m[1]) > 1 or m[1] == text[end]:
            words, end, small = f"{words} {_LETTER_SCALES[m[1].lower()]}", m.end(), None
    if m := _CURRENCY.match(text, end):
        return _money(n, words, MONEY.get(m[1]) or CODES[m[1]]), m.end()
    if m := _TOMAN.match(text, end):
        return f"{words} تومان", m.end()
    if m := _SHORT_SCALE.match(text, end):  # ۲ م تومن
        return f"{words} {'میلیون' if m[1] == 'م' else 'هزار'}", m.end()
    if n.whole and (m := _SCIENTIFIC.match(text, end)):
        return f"{words} ضَربدَر دَه به توان {'منفی ' * (m[1] == '-')}{_say(int(m[2]))}", m.end()
    if (m := _MILLIONS.match(text, end)) and not _LENGTH_AFTER.match(text, m.end()) and not _YEAR_SAID.search(before):
        price, estate = _PRICE_SAID.search(before), _ESTATE.search(before)
        if price and (not estate or price.start() > estate.start()) or not estate and _PRICE_NEXT.match(text, m.end()):
            return f"{words} میلیون", m.end()  # رهن ۳۰۰ م
    if n.frac and (m := _OUT_OF.match(text, end)) and int(m[1]) > int(n.whole) and not _MEASURE_AFTER.match(text, m.end()):
        return f"{words} از {_say(int(m[1]))}", m.end()  # 3.7/4.0
    if (small is None or small < 6) and (m := _JAM_SPOON.match(text, end)) and not (
            _ERA_SAID.search(before) or _ARTICLE.search(before) or _YEAR_PLACE.search(before) or _NO_WHOLE.match(text, m.end())):
        return f"{words} قاشق مرباخوری", m.end()  # ۱ ق.م عسل
    if small is not None and (found := _ending(text, end, before, n.whole, words)):
        return found
    return _unit(text, end, words)


def _money(n: _Number, words: str, name: str) -> str:
    cents = _CENTS.get(name)
    name = UNIT_SOUND.get(name, name)
    if cents and len(n.frac) == 2 and n.frac != "00" and words == n.words:
        part = f"{_say(int(n.frac))} {cents}"
        return f"{_integer(n.whole)} {name} و {part}" if n.whole.strip("0") else part
    return f"{words} {name}"


# ---- endings of a whole number: ordinal, era, month, century, hour

_ENGLISH_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_ENGLISH_NAMES = ("(january|february|march|april|may|june|july|august|september|october|november|december|"
                  r"jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)(?![A-Za-z0-9])\.?")
_ENGLISH_MONTH = re.compile(_ENGLISH_NAMES, re.I)
_GERMAN_MONTH = re.compile(r"\.\s?(Januar|Februar|Marz|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)(?![A-Za-z])")  # 8. Mai 1945
_WEEKDAY = {"1": "یکشنبه", "2": "دوشنبه", "3": _half("سه_شنبه"), "4": "چهارشنبه", "5": "پنجشنبه"}
_ERA = re.compile(rf"\s?(ه\.?\s?[شقخ]|[قپب]\.\s?م|[مشقهخ]){END}(?:\.(?=[ \t]*\S))?")
_ERAS = {"ه": "هجری", "هخ": "هجری خورشیدی", "خ": "خورشیدی", "هش": "هجری شمسی", "هق": "هجری قمری", "قم": "قبل از میلاد", "پم": "پیش از میلاد",
         "بم": "بعد از میلاد", "م": "میلادی", "ش": "شمسی", "ق": "قمری"}
_ARTICLE = _cue("ماد[هۀ]|مواد|تبصر[هۀ]|اصل|اصول", r"\s?(?:[0-9]{1,4}\s?(?:و|تا|،|-)\s?){0,5}")
_YEAR_SAID = _cue(rf"(?:سال(?:{ZWNJ}?های)?|ده[هۀ]|سن[هۀ]|درگذشت[هۀ]?|متوفای?|وفات|متولد|تولد|زاد[هۀ]|{_MONTH})", r"\s?:?\s?(?:[0-9]{1,4}\s?(?:-|تا|و|یا)\s?)?")
_MONTH_NEXT = re.compile(rf"\s?{_MONTH}{END}")  # ۵م فروردین
_HALF_SPELLED = re.compile(r"(?:سال|در) (?:(?:یک|دو|[12]) )?هزار و $")  # سال هزار و ۸۹۵ م
_LIFETIME = re.compile(r"\([^()]{0,40}(?<![0-9])[0-9]{2,4}\s?(?:-|تا)\s?$")  # (۵۷۰-۶۳۲ م)
_HISTORY = re.compile(rf"{START}(?:میلادی|هجری|پیامبر|هجرت|مسیح|امپراتور|امپراطور|روم|رومیان|ساسانی|ساسانیان|اشکانی|اشکانیان|بیزانس|خلیف[هۀ]|خلافت|"
                      f"پادشاه|پادشاهی|سلسل[هۀ]|درگذشت|وفات|متولد|زاده|تأسیس|به دنیا|باستان|ه\\.\\s?[قشخ]){END}")
_PROPERTY = re.compile(rf"{START}(?:آپارتمان|واحد|زمین(?![هۀ])|ویلا|خانه|خونه|متراژ|مساحت|سوله|مغازه|ملک|باغ|اتاق|سالن|حیاط){TAIL}")
_YEAR_PLACE = re.compile(rf"(?:[(/-]|{START}(?:در|از|تا|حدود|بین))\s?$")  # what stands before a year without «سال»
_LENGTH = _cue(f"(?:ارتفاع|طول|عرض|عمق|فاصل[هۀ]|مسافت|مساحت|متراژ){END}[^0-9]{{0,8}}|دوی?|شنای?")
_LENGTH_AFTER = re.compile(rf"\s?(?:زمین|باغ|کابل|سیم|لوله|پارچه|طناب|فرش|موکت|دیوار|ساحل|جاده|زیربنا|بنا|ارتفاع|طول|عرض|عمق|فاصله|بالا|بالاتر|پایین|"
                           rf"پایین{ZWNJ}تر|دورتر|جلو|جلوتر){END}")
_MINUTES = re.compile(rf"[{ZWNJ} ]?مین(?=\s?(?:$|[^{W} ]|(?:دیگ[هۀ]?|دیگر|بعد|بعدش|پیش|قبل|قبلش|زودتر|دیرتر|بیشتر|کمتر|صبر|وقت|طول|مونده|مانده|راه|راهه|فاصله|"
                      rf"استراحت|تأخیر|تاخیر|هم|تو|سر|واسه|برای|تا|فقط|شد|شده|ن?می){END}|ن?می{ZWNJ}?[{LETTERS}]))")  # ۱۰ مین دیگه
_ORDINAL = re.compile(f"[{ZWNJ} ]?(?:(?:ا|اُ|ُ)م(ین)?|(?<=[0-9])م(ین)?|م(ین)){END}")
_ENGLISH_ORDINAL = re.compile(r"(?:st|nd|rd|th)(?![A-Za-z])")
_OF_MONTH = rf"[\s/{ZWNJ}-]?((?:ماه\s(?=مه|محرم|صفر|رجب|شعبان|رمضان|شوال))?{_MONTH}(?:{ZWNJ}?ماه)?)(?!{ZWNJ}?[{LETTERS}{VOWELS}])"
_DAY = re.compile(rf"(?:\s?(?:-|تا|الی|و|،|,|یا)\s?[0-9]{{1,2}}){{0,6}}{_OF_MONTH}")
_THIS_MONTH = re.compile(_OF_MONTH + "(?:[/-](?=[0-9]))?")
_NOT_A_MONTH = re.compile(  # ۳ تیر شلیک شد, ۲ دی وی دی, ۳ ذی نفع
    rf"\s?(?:تیر(?:\s(?:شلیک|خلاص|هوایی|چراغ|برق|آهن|آهنی|چوبی|خورد|خورده|زد|به|از|در|مشقی|جنگی)|{ZWNJ}?[آا]هن)|دی\s?(?:وی|ان|جی|اکسید)|"
    rf"ذی\s?(?:نفع|حق|صلاح|ربط|نفوذ|فن|حساب|روح|شعور))")
_VERB_AFTER_MI = re.compile(f"\\s?می\\s([{LETTERS}]+)")
_ZEROS_SAID = _cue(f"(?:حذف|با|دارای|عدد|رقم|جلوی|پشت|اضاف[هۀ]|یک){END}", "[^0-9]{0,8}")
_ZEROS = re.compile(rf"\s?صفر\s?(?:از پول|از واحد|از رقم|اضافه|جلو|جلوی|پشت|دارد|دارند|داره|دارن|بگذار|بذار|داشت|کم|به|را|رو|رقم|پشت|دیگر|دیگه|صفر){END}")


def _no_month(text: str, end: int, before: str, n: int) -> bool:
    """The word behind the number is no month: ۳ تیر شلیک شد, ۵ می خواهد, ۴ صفر از پول ملی."""
    if m := _VERB_AFTER_MI.match(text, end):
        return m[1] in VERBS or _OBJECT.sub("", m[1]) in VERBS
    if re.match(rf"\s?صفر{END}(?!\s?(?:[0-9]{{4}}|سال|هجری|قمری))", text[end:end + 12]):
        return bool(_ZEROS.match(text, end)) or n not in (20, 28, 29, 30) and bool(_ZEROS_SAID.search(before))
    return bool(_NOT_A_MONTH.match(text, end))


_PLACE = _cue(f"(?:میدان|میدون|خیابان|خیابون|بلوار|کوچ[هۀ]|بزرگراه|اتوبان|متروی?|ایستگاه|پارک|مدرس[هۀ]|بیمارستان|شهرک|پل|محل[هۀ]|پادگان|لشکر|بازار|تقاطع|"
              f"چهارراه|نبش|خ|م)(?:{ZWNJ}?ی)?", r"(?:\.?\s?|[^.؟!0-9]{0,20}\sبین\s)")
_CENTURY = _cue(f"قرن|سد[هۀ]|(?:قرن|سده){ZWNJ}های", r"\s?(?:[0-9]{1,2}\s?(?:و|تا|-|،)\s?)?")
_YEARS_AFTER = re.compile(rf"\s?(?:{_SCALE}|سال){TAIL}")
_AM_PM = re.compile(r"\s?([AaPp])\.?[Mm](?![A-Za-z])\.?")
_LETTER_AFTER = re.compile(r"([GDxX])(?![A-Za-z0-9])")
_GENERATION = {k: _half(v) for k, v in {"2": "تو_جی", "3": "تِری_جی", "4": "فور_جی", "5": "فایو_جی", "6": "سیکس_جی"}.items()}
_AGES = (3, 7, 12, 13, 14, 15, 16, 17, 18, 21)


def _in_an_era(n: int, key: str, text: str, end: int, before: str) -> bool:
    """Is the letter behind this number an era, and not a metre or a spoon?"""
    if key == "م" and (n < 100 and not re.search("(?:سال|ده[هۀ]) ?$", before) or _LENGTH.search(before) or _LENGTH_AFTER.match(text, end) or
                       _MONTH_NEXT.match(text, end)):
        return False
    if key == "خ" and not 1000 <= n <= 1500:  # پلاک ۱۴ خ. ولیعصر
        return False
    if key == "م" and _PROPERTY.search(before):
        return False
    if _YEAR_SAID.search(before) or _LIFETIME.search(before) or _HALF_SPELLED.search(before) or 1000 <= n <= 2200 and key != "ه":
        return True
    if key == "م":
        placed = _YEAR_PLACE.search(before) or before.rstrip()[-1:] == "،"
        return n > 99 and bool(placed) and bool(_HISTORY.search(before) or _HISTORY.search(text, end, end + 60))
    return key == "ق" and 100 <= n <= 1500 or key == "ه" and 1300 <= n <= 1500  # ۲ ق شکر is a spoon, قیمتش ۲۰۰ه means است


def _ending(text: str, end: int, before: str, digits: str, words: str):
    n = int(digits)
    if digits in _WEEKDAY and (m := re.match(r"\s?شنبه", text[end:end + 5])):
        return _WEEKDAY[digits], end + m.end()
    century = 1 <= n <= 30 and _CENTURY.search(before)
    if (m := _ERA.match(text, end)) and not _ARTICLE.search(before):
        key = re.sub(r"[.\s]", "", m[1])
        if len(key) > 1 or century and text[end] == " " or _in_an_era(n, key, text, m.end(), before):  # قرن ۵ م, but قرن ۵م هجری
            return f"{_ordinal(n) if century else words} {_ERAS[key]}", m.end()
    if m := _MINUTES.match(text, end):
        return f"{words} مین", m.end()
    if re.match(f"م{END}", text[end:end + 2]) and (_LENGTH.search(before) or n > 19 and _ESTATE.search(before)):  # دوی ۱۰۰م
        return f"{words} متر", end + 1
    if n and (m := _ORDINAL.match(text, end)):
        superlative = m[1] or m[2] or m[3] or ""  # the ین of دهمین
        return _ordinal(n, "اول" if superlative else "یکم") + superlative, m.end()
    if n and (m := _ENGLISH_ORDINAL.match(text, end)):
        return _ordinal(n), m.end()
    if 1 <= n <= 31:
        if text[end:end + 1] == " " and (m := _ENGLISH_MONTH.match(text, end + 1)):
            return f"{_day(n)} {_english_month(m[1])}", m.end()
        if m := _GERMAN_MONTH.match(text, end):
            return f"{_day(n)} {_english_month(m[1])}", m.end()
        spoken_plainly = _PLACE.search(before) or _AT_HOUR.search(before)  # میدان هفت تیر; ساعت ۱۰، ۱۵ مرداد
        if _DAY.match(text, end) and not _no_month(text, end, before, n) and not spoken_plainly:
            m = _THIS_MONTH.match(text, end)
            return f"{_day(n)} {'مِی' if m[1] == 'می' else m[1]}" if m else _day(n), m.end() if m else end
    if century and not _YEARS_AFTER.match(text, end):
        return _ordinal(n), end
    if 1 <= n <= 12 and (m := _AM_PM.match(text, end)):
        return f"{words} {_day_part(n, m[1])}", m.end()
    if m := _LETTER_AFTER.match(text, end):
        if m[1] == "G" and digits in _GENERATION:
            return _GENERATION[digits], m.end()
        if m[1] == "D" and n in (2, 3, 4):
            return _half(f"{words}_بعدی"), m.end()
        if m[1] in "xX" and "=" not in before[-24:] + text[end:end + 24]:  # but y = 2x + 1
            return f"{words} برابر", m.end()
    if text.startswith("+", end) and not re.match(r"\+\s?[0-9]", text[end:end + 3]):
        return (f"مثبت {words}" if n in _AGES else f"بیش از {words}"), end + 1
    if digits in ("2", "3") and before.endswith("متر") and not _MEASURE_AFTER.match(text, end) and not _MONEY_AFTER.match(text, end):
        return _POWER[digits], end  # متر2, but «هر متر۲ میلیون»
    if digits[0] == "0" and len(digits) == 2 and _AT_HOUR.search(before):  # ساعت ۰۸
        return _say(n), end
    return None


def _english_month(name: str) -> str:
    short = name[:3].lower()
    return GREGORIAN[_ENGLISH_MONTHS.index({"mai": "may", "okt": "oct", "dez": "dec"}.get(short, short))]


def _day_part(hour: int, letter: str) -> str:
    if letter in "aA":
        return _half("نیمه_شب") if hour == 12 else "صبح"
    return "ظهر" if hour == 12 else "بعد از ظهر" if hour < 6 else "عصر" if hour < 8 else "شب"


# ---- units

_UNIT = "|".join(sorted(UNITS, key=len, reverse=True))
_WITH_UNIT = re.compile(rf"(\s?)({_UNIT})(?:\^?([23]))?(?:\s?/\s?({_UNIT})(?:\^?([23]))?)?(?![A-Za-z0-9])")
_NAMED_UNIT = re.compile(rf"\s?({'|'.join(sorted(UNIT_SOUND, key=len, reverse=True))}){END}")
_SHORT_UNIT = re.compile(rf"\s?([مه]\.\s?ت|م\.\s?ر|ق[. ]\s?[غچ]|ق\.\s?س|ک\.\s?گ|ک\.\s?م|س\.\s?م|م\.\s?م|م\.\s?ل|م\.\s?گ|گ|(?<= )م|م(?=[\^23]))"
                         rf"\^?([23])?{END}(?:\.(?=[ \t]*\S))?")
_SHORT_UNITS = {k: _half(v) for k, v in {"کگ": UNITS["kg"], "کم": UNITS["km"], "سم": UNITS["cm"], "مم": UNITS["mm"], "مل": UNITS["ml"], "مگ": UNITS["mg"],
                                         "م": UNITS["m"], "مت": "میلیون تومان", "هت": "هزار تومان", "مر": "میلیون ریال", "قغ": "قاشق غذاخوری", "قچ": "قاشق چای_خوری",
                                         "قس": "قاشق سوپ_خوری", "گ": UNITS["g"]}.items()}
_POWER = {None: "", "2": " مربع", "3": " مکعب"}
_TIMES = re.compile(r"\s?[xX×*]\s?(?=[0-9])")


def _unit(text: str, end: int, words: str):
    if (m := _WITH_UNIT.match(text, end)) and not (m[1] and m[2] in ("A", "J", "N", "t", "in")):  # «کلاس 5 A»
        words += f" {_sound(UNITS[m[2]])}{_POWER[m[3]]}"
        return (f"{words} بر {_sound(UNITS[m[4]])}{_POWER[m[5]]}" if m[4] else words), m.end()
    if m := _NAMED_UNIT.match(text, end):
        return f"{words} {UNIT_SOUND[m[1]]}", m.end()
    if m := _SHORT_UNIT.match(text, end):
        return f"{words} {_sound(_SHORT_UNITS[re.sub(r'[.\s]', '', m[1])])}{_POWER[m[2]]}", m.end()
    if m := _TIMES.match(text, end):
        product = "*" in m[0] or "=" in text[end:end + 24] or text.startswith("10^", m.end())  # not the size of a picture
        return f"{words} {'ضَربدَر' if product else 'در'}", m.end()
    if re.match(f"ی{END}", text[end:end + 2]):  # دهۀ ۶۰ی
        return words + (f"{ZWNJ}ای" if words[-1] in "یوه" else "ی"), end + 1
    return words, end


def _sound(unit: str) -> str:
    return UNIT_SOUND.get(unit, unit)


# ---- dates

_YMD = re.compile(r"([0-9]{4})\s?([/.-])\s?([0-9]{1,2})\s?\2\s?([0-9]{1,2})(?![0-9])(T(?=[0-9]{2}:))?")
_DMY = re.compile(r"([0-9]{1,2})\s?([/.-])\s?([0-9]{1,2})\s?\2\s?([0-9]{4})(?![0-9])")
_SHORT_DATE = re.compile(r"([0-9]{1,2})([/.])([0-9]{1,2})\2([0-9]{1,2})(?![0-9]|[/.][0-9])")
_YEAR_MONTH = re.compile(r"((?:1[34]|19|20)[0-9]{2})([/-])([0-9]{1,2})(?![0-9]|[/.-][0-9])")
_MONTH_YEAR = re.compile(r"([0-9]{2})/((?:1[34]|19|20)[0-9]{2})(?![0-9]|[/.-][0-9])")
_MONTH_DAY = re.compile(r"([0-9]{1,2})/([0-9]{1,2})(?![0-9]|/)")
_ON_DAY = re.compile(r"(?:شنبه|جمعه|تاریخ|مورخ[هۀ]?)\s?:?\s?$")
_SEASON = _cue(f"(?:تحصیلی|(?:نیم{ZWNJ}?)?فصل|لیگ){END}", "[^0-9]{0,12}")
_TWO_YEARS = re.compile(r"((?:1[234]|19|20)[0-9]{2})/((?:1[234]|19|20)[0-9]{2})(?![0-9/])")
_LUNAR_AFTER = re.compile(r"\s?(?:ه\.?\s?ق|هجری قمری|قمری)")


def _months(year: int) -> list[str]:
    return JALALI if 1200 <= year < 1500 else GREGORIAN if 1500 <= year < 2200 else []


def _day_of(year: int, month: int, day: int, months=None) -> str:
    """«دوازدهم مرداد», or nothing when there is no such day."""
    months = months or _months(year)
    if not months or not 1 <= month <= 12 or not 1 <= day <= (31 if months is GREGORIAN or month < 7 else 30):
        return ""
    return f"{_day(day)} {months[month - 1]}"


def _date(text: str, i: int, before: str):
    if m := _YMD.match(text, i):
        y, mo, d = int(m[1]), int(m[3]), int(m[4])
        months = LUNAR if _LUNAR_AFTER.match(text, m.end()) else None
        if day := _day_of(y, mo, d, months) or _day_of(y, d, mo, months):
            return f"{day} {_say(y)}{'،' if m[5] else ''}", m.end()
    if m := _DMY.match(text, i):
        d, mo, y = int(m[1]), int(m[3]), int(m[4])
        if day := _day_of(y, mo, d) or _day_of(y, d, mo):
            return f"{day} {_say(y)}", m.end()
    if (m := _SHORT_DATE.match(text, i)) and (m[2] == "/" or len(m[3]) == len(m[4]) == 2):
        for yy, mo, d in ((m[1], m[3], m[4]), (m[4], m[3], m[1])):  # ۹۸/۱۲/۲۹ or 29/12/98, 12.05.24
            y = int(yy)
            year = 1300 + y if y >= 40 else 1400 + y if y < 10 and yy == m[1] else 2000 + y if yy == m[4] else 0
            if len(yy) == 2 and (day := _day_of(year, int(mo), int(d))):
                return f"{day} {_say(y if y >= 40 else year)}", m.end()
    if m := _TWO_YEARS.match(text, i):
        return f"{_say(int(m[1]))}{' تا' if int(m[2]) == int(m[1]) + 1 else '،'} {_say(int(m[2]))}", m.end()
    if m := _YEAR_MONTH.match(text, i):
        y, mo = int(m[1]), int(m[3])
        next_year = mo == (y + 1) % 100 and (m[2] == "-" or mo > 12 or _SEASON.search(before))
        if next_year:  # ۲۰۲۳/۲۴, ۱۴۰۲-۰۳
            return f"{_say(y)} تا {_say(mo if mo > 12 else y + 1)}", m.end()
        if 1 <= mo <= 12 and not next_year and (m[2] == "/" or len(m[3]) == 2):
            return f"{_months(y)[mo - 1]} {_say(y)}", m.end()
    if (m := _MONTH_YEAR.match(text, i)) and 1 <= int(m[1]) <= 12:
        return f"{_months(int(m[2]))[int(m[1]) - 1]} {_say(int(m[2]))}", m.end()
    if (m := _MONTH_DAY.match(text, i)) and _ON_DAY.search(before):
        if day := _day_of(1400, int(m[1]), int(m[2])) or _day_of(1400, int(m[2]), int(m[1])):
            return day, m.end()
    return None


# ---- hours, lengths of time and ratios

_TIME = re.compile(r"([0-9]{1,2}):([0-9]{2})(?::([0-9]{2})(?:[.,][0-9]{1,6})?(?:Z|[+-][0-9]{2}:?[0-9]{2}(?![0-9:]))?)?(?![0-9]|:[0-9])")
_DOTTED_TIME = re.compile(r"([0-9]{1,2})[./]([0-9]{2})(?![0-9]|[./][0-9])()")
_AT_HOUR = _cue("ساعت", r"\s?:?\s?")
_HOUR_SAID = re.compile(rf"(?:{START}(?:ساعا?ت|ساعت{ZWNJ}های){END}[^.؟!?\n]{{0,16}}|[0-9]:[0-9]{{2}}\s?(?:تا|الی|و|-|،)\s?|[0-9]\s?(?:تا|الی|-)\s?|(?:UTC|GMT)\s?[+-])$")
_TIME_UNIT = re.compile(f"\\s?(ساعت|دقیقه)(?![{LETTERS}])")
_PART_OF_DAY = re.compile(rf"\s?(?:(صبح|بامداد|ظهر|عصر|شب|بعد از ظهر|بعدازظهر|غروب|سحر){END}|(ق)\.?\s?ظ{END}\.?|(ب)\.?\s?ظ{END}\.?)")
_LASTED = _cue(f"(?:رکورد|مدت){END}", "[^0-9]{0,16}")
_RATIO = re.compile(r"([0-9]{1,6}):([0-9]{1,6})(?![0-9:])")
_RATIO_WORD = _cue(f"(?:نسبت|مقیاس|تناسب|ضریب|ابعاد){END}", "[^0-9]{0,12}")
_VERSE = _cue(f"(?:سور[هۀ]|آی[هۀ]|آیات|قرآن){END}", "[^0-9]{0,16}")


def _clock(text: str, i: int, before: str):
    told = _AT_HOUR.search(before)
    ratio = _RATIO_WORD.search(before)
    m = _TIME.match(text, i) or told and _DOTTED_TIME.match(text, i)
    if m and int(m[1]) <= 24 and int(m[2]) < 60 and int(m[3] or 0) < 60 and not ratio:
        first, second, third, end = int(m[1]), int(m[2]), int(m[3] or 0), m.end()
        unit = _TIME_UNIT.match(text, end)
        if unit and not told and not m[3]:  # ویدیوی ۳:۴۵ دقیقه‌ای
            names = ("ساعت", "دقیقه") if unit[1] == "ساعت" else ("دقیقه", "ثانیه")
            return " و ".join(f"{_say(v)} {name}" for v, name in zip((first, second), names) if v or not first), unit.end()
        if unit and unit[1] == "دقیقه":  # ساعت ۸:۳۰ دقیقه
            end = unit.end()
        if m[3] and _LASTED.search(before):
            return " و ".join(f"{_say(v)} {name}" for v, name in zip((first, second, third), ("ساعت", "دقیقه", "ثانیه")) if v), end
        words = _say(first) + (f" و {_say(second)} دقیقه" if second else "") + (f" و {_say(third)} ثانیه" if third else "")
        part = ""
        if m := _PART_OF_DAY.match(text, end):
            part = m[1] or ("قبل از ظهر" if m[2] else "بعد از ظهر")
        elif m := _AM_PM.match(text, end):
            part = _day_part(first, m[1])
        if part:
            words, end = f"{re.sub('(دقیق|ثانی)ه$', r'\1ۀ', words)} {part}", m.end()
        return words if _HOUR_SAID.search(before) else f"ساعت {words}", end
    if m := _RATIO.match(text, i):
        joint = "،" if _VERSE.search(before) else "بر" if _SCORE.search(before) and not ratio else "به"
        return f"{_say(int(m[1]))} {joint} {_say(int(m[2]))}", m.end()
    return None


# ---- numbers that are names, not amounts: phone, card, identity, version, machine address

_MOBILE = re.compile(r"(?:(?P<land>(?:\+|00)98)[ .-]?\(?0?\)?|(?P<zero>0))?(9[0-9]{2})((?:[ .-]?[0-9]){7})(?![0-9])")
_LANDLINE = re.compile(r"(?:(?P<land>(?:\+|00)98)[ .-]?\(?0?|(?P<open>\()?(?P<zero>0))([1-8][0-9])(?(open)\)|\)?)((?: ?[/-]? ?[0-9])(?:[ .-]?[0-9]){7})(?![0-9])")
_AREA_LAST = re.compile(r"([1-9][0-9]{7})\s?[-/]\s?(0[1-8][0-9])(?![0-9])")
_ABROAD = re.compile(r"(\+|00)([1-9][0-9]{0,2})((?:[ ./-]?\(?[0-9]{1,9}\)?){1,6})(?![0-9])")
_ZERO_FIRST = re.compile(r"(0[1-9][0-9]{1,3})[ /-]([0-9]{3,8})(?:[ -]([0-9]{2,5}))?(?![0-9])|(0[0-9]{7,13})(?![0-9])")
_LOCAL = re.compile(r"([1-9][0-9]{3})[ -]?([0-9]{4})(?![0-9])|([1-9][0-9]{3,10})(?![0-9])")
_CARD = re.compile(r"([1-9][0-9]{3})([ -]?)([0-9]{4})\2([0-9]{4})\2([0-9]{4})(?![0-9])")
_LONG_CODE = re.compile(r"[0-9]{7,40}(?![0-9])")
_CALL = re.compile(rf"(?:{START}(?:تلفن|تماس|همراه|موبایل|فکس|نمابر|دورنگار|واتس.?اپ|پیامک|شمار[هۀ])(?:{ZWNJ}?[{LETTERS}]{{1,4}})?|"
                   rf"[Tt]el|[Pp]hone|[Ff]ax|[Cc]all){END}[^0-9.؟!\n]{{0,18}}$")
_AMOUNT_SAID = _cue(f"(?:مبلغ|قیمت|بودجه|درآمد|جمعیت|تعداد|فروش|سرمای[هۀ]|بدهی|ارزش){TAIL}", "[^0-9]{0,12}")
_DIAL = _cue(f"(?:تماس|تلفن|پیامک){END}", "[^0-9]{0,12}")
_CODE = _cue(f"(?:کد[{ZWNJ} ]?(?:ملی|پستی|رهگیری|پیگیری)|شناس[هۀ]|حساب|کارت|سریال|بارکد|رهگیری|پیگیری|سفارش|پروند[هۀ]|گذرنامه|پاسپورت|اشتراک|"
             f"دانشجویی|پرسنلی|شبا){END}", r"[^0-9.؟!\n]{0,14}(?:[0-9]{1,2}\s?رقمی\s?:?\s?)?")


def _identity(text: str, i: int, before: str):
    def is_amount(end):
        return _MONEY_AFTER.match(text, end) or _COUNTED_AFTER.match(text, end) or _AMOUNT_SAID.search(before)

    call = _CALL.search(before)
    if m := _MOBILE.match(text, i):
        together = re.match("[0-9]{10}", text[i:i + 10])
        if m["land"] or m["zero"] or not is_amount(m.end()) and (call or not together and " " not in m[0]):
            return _country(m["land"], m["zero"]) + f"{_say(int(m[3]))}، {_in_groups(re.sub('[^0-9]', '', m[4]))}", m.end()
    if m := _LANDLINE.match(text, i):
        return _country(m["land"], m["zero"]) + f"{_say(int(m[4]))}، {_in_groups(re.sub('[^0-9]', '', m[5]))}", m.end()
    if m := _AREA_LAST.match(text, i):  # ۸۸۷۷۶۶۵۵-۰۲۱, typed from right to left
        return f"{_group(m[2])}، {_in_groups(m[1])}", m.end()
    if m := _ABROAD.match(text, i):
        groups = re.findall("[0-9]+", m[3].replace("(0)", ""))
        size = len("".join(groups)) + len(m[2])
        if 7 <= size <= 15 and (m[1] == "+" or size > 9 and not _CODE.search(before)):
            if len(groups) == 1 and len(m[2]) == 3:  # without separators nobody knows where the country code ends
                groups, land = [m[2] + groups[0]], ""
            else:
                land = f"{_say(int(m[2]))}، "
            return ("مثبت " if m[1] == "+" else f"{_group('00')} ") + land + _in_groups(*groups), m.end()
    if (m := _CARD.match(text, i)) and not is_amount(m.end()) and (m[2] or not m[5].endswith("0000")):
        return "، ".join(f"{_group(four[:2])} {_group(four[2:])}" for four in (m[1], m[3], m[4], m[5])), m.end()
    if m := _ZERO_FIRST.match(text, i):
        return _in_groups(*filter(None, m.groups())), m.end()
    if (m := _LOCAL.match(text, i)) and not is_amount(m.end()):
        digits = "".join(filter(None, m.groups()))
        if call and (len(digits) > 6 or _DIAL.search(before)):
            return _in_groups(digits), m.end()
    if (m := _LONG_CODE.match(text, i)) and _CODE.search(before) and not is_amount(m.end()):
        return _in_groups(m[0]), m.end()
    return None


def _country(land: str | None, zero: str | None) -> str:
    if land:
        return ("مثبت " if land[0] == "+" else f"{_group('00')} ") + "نود و هشت، "
    return SPOKEN["صفر"] + " " if zero else ""


_DOTS = re.compile(r"[0-9]+(?:\.[0-9]+){2,20}(?![0-9])")
_LEVELS = re.compile(r"[0-9]{1,6}(?:-[0-9]{1,6}){2,8}(?![0-9-])")


def _dotted(text: str, i: int, before: str):
    """۲.۳.۱ is a version and 192.168.1.1 an address, but ۱.۲۵۰.۰۰۰ is an amount."""
    if m := _DOTS.match(text, i):
        parts = m[0].split(".")
        address = len(parts) == 4 and all(len(p) < 4 and int(p) < 256 and str(int(p)) == p for p in parts)
        amount = 0 < len(parts[0]) < 4 and parts[0][0] != "0" and all(len(p) == 3 for p in parts[1:])
        if amount and not (address and parts[0] in ("10", "127", "172", "192") and not _MONEY_AFTER.match(text, m.end())):
            return None
        return (" دات " if address else f" {POINT} ").join(_group(p[-9:]) for p in parts), m.end()
    if m := _LEVELS.match(text, i):  # بند ۲-۳-۱, کد ۱۲۳۴-۵۶۷۸-۹۰۱۲
        return "، ".join(map(_group, m[0].split("-"))), m.end()
    return None


_FALLING = re.compile(r"([0-9]{1,4})\s?-\s?([0-9]{1,4})(?![0-9.,/٫-])")


def _falling_range(text: str, i: int, before: str):
    """۴۰-۳۵ دقیقه and فصل ۹۹-۹۸ were typed the way they look from right to left; nobody counts down in a range."""
    m = _FALLING.match(text, i)
    a, b = map(int, m.groups()) if m else (0, 0)
    if a <= b or _SECTION.search(before) or _AT_HOUR.search(before):
        return None
    years = 1200 < b < a < 2200 and not re.match(r"\s?[قپ]\.\s?م", text[m.end():m.end() + 6])  # but ۴۷۰-۳۹۹ ق.م
    season = a - b == 1 and a > 40 and _SEASON.search(before) or 1400 <= a < 1410 and 90 <= b < 100
    if years or season or _counted(text, m.end()):
        return f"{_integer(m[2])} تا {_integer(m[1])}", m.end()
    return None


# ---- Latin letters

LETTER_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz",
                        "اِی بی سی دی ئی اِف جی اِچ آی جِی کِی اِل اِم اِن اُ پی کیو آر اِس تی یو وی دبلیو ایکس وای زِد".split()))
# Inside an acronym the bare names are read better. On 69 common acronyms, spaced and marked names gave 17.2 percent
# wrong sounds, names joined by half-spaces with these six marks 9.7 percent.
JOINED_NAMES = {c: re.sub(f"[{VOWELS}]", "", name) if c not in "ajknoz" else name for c, name in LETTER_NAMES.items()}
ACRONYMS = frozenset("ai gpt llm nlp cpu gpu ssd hdd usb hdmi gps sms mms pdf html css php sql api vpn amd phd lg hp ios bbc cnn tv dvd cd "
                     "id ip url http https xml ftp dns lcd led qr pc vip fbi cia nba dna rna hiv mri un eu usa uk".split())
LATIN = {k: _half(v) for k, v in {
    "chatgpt": "چَت جی_پی_تی", "openai": "اوپن اِی_آی", "claude": "کلُد", "anthropic": "آنتروپیک", "gemini": "جِمینای", "copilot": "کوپایلت",
    "deepseek": "دیپ_سیک", "llama": "لاما", "siri": "سیری", "google": "گوگل", "gmail": "جی_میل", "youtube": "یوتیوب", "instagram": "اینستاگرام",
    "whatsapp": "واتس_اَپ", "telegram": "تلگرام", "twitter": "توییتر", "facebook": "فیسبوک", "tiktok": "تیک_تاک", "linkedin": "لینکدین",
    "netflix": "نتفلیکس", "spotify": "اسپاتیفای", "amazon": "آمازون", "apple": "اپل", "iphone": "آیفون", "ipad": "آیپَد", "imac": "آی_مک",
    "mac": "مَک", "macbook": "مک_بوک", "macos": "مک_اُ_اس", "airpods": "ایرپادز", "android": "اندروید", "windows": "ویندوز", "linux": "لینوکس",
    "ubuntu": "اوبونتو", "microsoft": "مایکروسافت", "office": "آفیس", "word": "وُرد", "excel": "اکسل", "powerpoint": "پاورپوینت", "outlook": "اوت_لوک",
    "teams": "تیمز", "samsung": "سامسونگ", "galaxy": "گلکسی", "huawei": "هواوی", "xiaomi": "شیائومی", "sony": "سونی", "nokia": "نوکیا",
    "asus": "ایسوس", "lenovo": "لنوُو", "dell": "دِل", "playstation": "پلی_استیشن", "xbox": "ایکس_باکس", "nintendo": "نینتندو", "intel": "اینتل",
    "nvidia": "انویدیا", "ram": "رَم", "rom": "رام", "wi-fi": "وای_فای", "wifi": "وای_فای", "bluetooth": "بلوتوث", "sim": "سیم",
    "javascript": "جاوا اسکریپت", "java": "جاوا", "python": "پایتون", "json": "جِیسون", "github": "گیت_هاب", "git": "گیت", "docker": "داکر",
    "wordpress": "وردپرس", "node.js": "نُد جی_اس", "c++": "سی پلاس_پلاس", "c#": "سی شارپ", ".net": "دات_نِت", "zoom": "زوم", "skype": "اسکایپ",
    "slack": "اِسلَک", "discord": "دیسکورد", "wikipedia": "ویکی_پدیا", "firefox": "فایرفاکس", "chrome": "کروم", "safari": "سافاری",
    "photoshop": "فتوشاپ", "paypal": "پی_پَل", "visa": "ویزا", "ebay": "ای_بی", "uber": "اوبر", "tesla": "تِسلا", "toyota": "تویوتا",
    "hyundai": "هیُندای", "kia": "کیا", "bmw": "بی_ام_وِ", "mercedes": "مرسدس", "benz": "بِنز", "audi": "آئودی", "volkswagen": "فولکس_واگن",
    "peugeot": "پژو", "renault": "رنو", "ford": "فورد", "boeing": "بوئینگ", "airbus": "ایرباس", "nasa": "ناسا", "nato": "ناتو", "fifa": "فیفا",
    "uefa": "یوفا", "unesco": "یونسکو", "unicef": "یونیسف", "opec": "اوپک", "ikea": "ایکیا", "nike": "نایکی", "adidas": "آدیداس", "covid": "کووید",
    "corona": "کرونا", "ielts": "آیلتس", "toefl": "تافِل", "bitcoin": "بیتکوین", "email": "ایمیل", "e-mail": "ایمیل", "online": "آنلاین",
    "offline": "آفلاین", "website": "وب_سایت", "site": "سایت", "web": "وِب", "internet": "اینترنت", "computer": "کامپیوتر", "laptop": "لپ_تاپ",
    "mobile": "موبایل", "app": "اَپ", "software": "سافت وِر", "hardware": "هارد وِر", "update": "آپدیت", "download": "دانلود", "upload": "آپلود",
    "file": "فایل", "link": "لینک", "video": "ویدیو", "audio": "آئودیو", "podcast": "پادکست", "blog": "بلاگ", "startup": "استارتاپ",
    "marketing": "مارکتینگ", "server": "سِروِر", "cloud": "کِلاد", "data": "دِیتا", "code": "کُد", "test": "تِست", "admin": "ادمین", "user": "یوزر",
    "username": "یوزرنِیم", "login": "لاگین", "password": "پَسوُرد", "music": "موزیک", "game": "گِیم", "games": "گِیمز", "play": "پلی", "store": "اِستور",
    "shop": "شاپ", "maps": "مپز", "drive": "درایو", "home": "هوم", "news": "نیوز", "sport": "اسپورت", "live": "لایو", "show": "شو", "star": "استار",
    "art": "آرت", "cafe": "کافه", "coffee": "کافی", "pizza": "پیتزا", "burger": "بِرگر", "hotel": "هتل", "tehran": "تهران", "iran": "ایران",
    "berlin": "برلین", "london": "لندن", "paris": "پاریس", "germany": "جرمنی", "europe": "یوروپ", "america": "آمریکا", "new": "نییو", "york": "یورک",
    "the": "دِ", "of": "آو", "and": "اَند", "to": "تو", "is": "ایز", "for": "فور", "you": "یو", "on": "آن", "with": "ویذ", "by": "بای", "my": "مای",
    "we": "وی", "are": "آر", "love": "لاو", "one": "وان", "hello": "هِلو", "hi": "های", "world": "وُرلد", "good": "گود", "yes": "یِس", "no": "نو",
    "ok": "اوکی", "okay": "اوکی", "thanks": "تَنکس", "free": "فِری", "pro": "پرو", "plus": "پلاس", "max": "مَکس", "mini": "مینی", "ultra": "اولترا",
    "smart": "اسمارت", "phone": "فون", "book": "بوک", "school": "اسکول", "university": "یونیوِرسیتی", "business": "بیزینس", "team": "تیم",
    "project": "پروجِکت", "manager": "مَنیجِر", "design": "دیزاین", "machine": "ماشین", "learning": "لِرنینگ", "deep": "دیپ", "open": "اوپن",
    "source": "سورس", "voice": "وویس", "speech": "اسپیچ", "text": "تِکست", "model": "مدل", "language": "لَنگوئِیج", "human": "هیومن", "eye": "آی",
    "eyes": "آیز", "talkback": "تاک_بک", "voiceover": "وویس اوور", "example": "اِگزَمپِل", "info": "اینفو", "contact": "کانتَکت", "support": "ساپورت",
    "mail": "مِیل", "yahoo": "یاهو", "hotmail": "هات_مِیل", "koln": "کُلن", "munchen": "مونشن", "hamburg": "هامبورگ", "frankfurt": "فرانکفورت",
    "deutschland": "دویچلند", "deutsch": "دویچ", "goethe": "گوته", "strasse": "اشتراسه", "digikala": "دیجی_کالا", "aparat": "آپارات",
    "snapp": "اسنپ", "divar": "دیوار", "mp3": "ام_پی_تِری", "mp4": "ام_پی_فور", "b2b": "بی_تو_بی", "b2c": "بی_تو_سی", "p2p": "پی_تو_پی",
    "h2o": "اچ دو اُ", "co2": "سی_اُ دو", "at&t": "اِی_تی اَند تی", "r&d": "آر اَند دی", "q&a": "کیو اَند اِی", "t-shirt": "تی_شِرت", "x-ray": "اشعۀ ایکس",
    "tcp/ip": "تی_سی_پی آی_پی", "mcdonald's": "مک_دونالد", "ali": "علی", "reza": "رضا", "mohammad": "محمد", "mohammadi": "محمدی", "ahmad": "احمد",
    "ahmadi": "احمدی", "hossein": "حسین", "hosseini": "حسینی", "hassan": "حسن", "mehdi": "مهدی", "amir": "امیر", "sara": "سارا", "maryam": "مریم",
    "zahra": "زهرا", "fatemeh": "فاطمه", "salam": "سلام", "etc": "و غیره", "vs": "در برابر", "km": "کیلومتر", "kg": "کیلوگرم", "cm": "سانتی_متر",
    "story": "استوری", "direct": "دایرکت", "follow": "فالو", "follower": "فالوور", "unfollow": "آنفالو", "like": "لایک", "comment": "کامنت",
    "share": "شِر", "post": "پُست", "reels": "ریلز", "page": "پِیج", "channel": "کانال", "group": "گروپ", "bot": "بات", "chat": "چَت",
    "tag": "تَگ", "mention": "مِنشن", "block": "بلاک", "report": "ریپورت", "screenshot": "اسکرین_شات", "selfie": "سِلفی", "emoji": "ایموجی",
    "sticker": "اِستیکر", "gif": "گیف", "trend": "تِرِند", "viral": "وایرال", "fake": "فِیک", "party": "پارتی", "weekend": "ویکِند",
    "happy": "هَپی", "birthday": "بِرث_دِی", "christmas": "کریسمس", "sorry": "ساری", "please": "پلیز", "welcome": "وِلکام", "bye": "بای",
    "nice": "نایس", "cool": "کول", "best": "بِست", "top": "تاپ", "run": "ران", "sample": "سَمپِل", "tool": "تول", "clip": "کِلیپ", "requirement": "رِکوایِرمِنت", "experiment": "اِکسپِریمِنت",
    "status": "اِستِیتِس", "master": "مَستِر", "out": "اوت", "wav": "وِیو", "jsonl": "جِیسون اِل", "apache": "آپاچی", "hugging": "هاگینگ",
    "persian": "پِرشِن", "tiny": "تاینی", "transformer": "تِرَنسفورمِر", "false": "فالس", "true": "ترو", "negative": "نِگِتیو",
    "positive": "پازِتیو", "n/a": "نامشخص", "value": "وَلیو", "rate": "رِیت", "or": "اُر", "as": "اَز", "an": "اَن", "in": "این", "if": "ایف", "so": "سو",
    "up": "آپ", "am": "اَم", "me": "می", "he": "هی", "she": "شی", "his": "هیز", "de": "دِ", "la": "لا", "le": "لو", "el": "اِل", "al": "اَل",
    "du": "دو", "da": "دا", "di": "دی", "et": "اِت", "im": "ایم", "index": "ایندِکس", "issue": "ایشو", "issues": "ایشوها", "dashboard": "داشبورد",
    "note": "نوت", "tab": "تَب", "space": "اِسپِیس", "mode": "مُد", "dark": "دارک", "light": "لایت", "size": "سایز", "color": "کالِر",
    "image": "ایمِیج", "photo": "فوتو", "speaker": "اسپیکر", "headphone": "هِدفون", "tablet": "تَبلِت", "desktop": "دِسکتاپ", "virus": "وایروس",
    "hack": "هَک", "hacker": "هَکِر", "spam": "اِسپَم", "number": "نامبِر", "name": "نِیم", "address": "آدرِس", "level": "لِوِل",
    "score": "اِسکور", "total": "توتال", "average": "اَوِرِیج", "rank": "رَنک", "point": "پوینت", "minute": "مینِت", "hour": "اَوِر",
    "second": "سِکِند", "economy": "اِکونومی", "market": "مارکِت", "crypto": "کریپتو", "wallet": "والِت", "trade": "تِرِید", "trader": "تِرِیدِر",
    "stop": "اِستاپ", "loss": "لاس", "profit": "پِرافیت", "dollar": "دلار", "euro": "یورو", "vision": "ویژِن", "studio": "استودیو", "air": "اِیر",
    "watch": "واچ", "smartphone": "اِسمارت_فون", "smartwatch": "اِسمارت_واچ",
    "off": "آف", "ctrl": "کنترل", "alt": "آل_ت", "shift": "شیفت", "enter": "اینتِر", "esc": "اِسکِیپ", "delete": "دیلیت",
    "application": "اَپلیکِیشِن", "unix": "یونیکس", "ipv4": "آی_پی وی چهار", "ipv6": "آی_پی وی شِش", "us": "آس", "sale": "سِیل", "black": "بلَک", "friday": "فرای_دِی",
    "gift": "گیفت", "card": "کارت", "cash": "کَش", "cashback": "کَش_بَک", "meeting": "میتینگ", "deadline": "دِدلاین", "feedback": "فیدبَک",
    "interview": "اینترویو", "resume": "رزومه", "leader": "لیدر", "job": "جاب", "task": "تَسک", "plan": "پلَن", "brand": "بِرَند",
    "branding": "بِرَندینگ", "content": "کانتِنت", "seo": "سئو", "ads": "اَدز", "campaign": "کَمپین", "event": "ایوِنت", "workshop": "وُرک_شاپ",
    "webinar": "وبینار", "freelance": "فریلنس", "freelancer": "فریلنسر", "remote": "ریموت", "react": "ری_اکت", "django": "جَنگو",
    "flask": "فلَسک", "typescript": "تایپ اسکریپت", "kotlin": "کاتلین", "swift": "سوئیفت", "flutter": "فلاتِر", "framework": "فِریم_وُرک",
    "library": "لایبرِری", "commit": "کامیت", "push": "پوش", "pull": "پول", "merge": "مِرج", "branch": "برَنچ", "bug": "باگ", "debug": "دیباگ",
    "fix": "فیکس", "release": "ریلیز", "deploy": "دیپلوی", "database": "دیتابِیس", "backup": "بَکاپ", "mongodb": "مُنگو دی_بی",
    "postgresql": "پُستگِرِس", "redis": "رِدیس", "token": "توکِن", "prompt": "پِرامپت", "agent": "اِیجِنت", "dataset": "دِیتا_سِت",
    "training": "تِرِینینگ", "notebook": "نوت_بوک", "jupyter": "ژوپیتِر", "pytorch": "پای_تورچ", "tensorflow": "تِنسورفِلو",
    "frontend": "فرانت_اِند", "backend": "بَک_اِند", "developer": "دِوِلوپِر", "script": "اسکریپت", "shell": "شِل", "terminal": "تِرمینال",
    "root": "روت", "driver": "درایور", "plugin": "پلاگین", "template": "تِمپلِیت", "menu": "مِنو", "search": "سِرچ", "filter": "فیلتر",
    "class": "کلاس", "function": "فانکشِن", "string": "اِسترینگ", "error": "اِرور", "warning": "وارنینگ", "log": "لاگ", "readme": "رید_می",
    "license": "لایسِنس", "version": "وِرژن", "beta": "بِتا", "alpha": "آلفا", "install": "اینستال", "setup": "سِتاپ", "config": "کانفیگ",
    "reset": "ریسِت", "restart": "ریستارت", "refresh": "رِفرِش", "cache": "کَش", "cookie": "کوکی", "session": "سِشِن", "host": "هاست",
    "hosting": "هاستینگ", "domain": "دامِین", "localhost": "لوکال_هاست", "port": "پورت", "proxy": "پِراکسی", "firewall": "فایِروال",
    "router": "روتِر", "modem": "مودِم", "switch": "سوییچ", "lan": "لَن", "wan": "وَن", "ping": "پینگ", "stream": "استریم", "pixel": "پیکسل",
    "keyboard": "کیبورد", "mouse": "ماوس", "touch": "تاچ", "power": "پاوِر", "bank": "بانک", "powerbank": "پاوربانک", "charger": "شارژِر",
    "fast": "فَست", "wireless": "وایرلِس", "type": "تایپ", "gaming": "گِیمینگ", "gamer": "گِیمِر", "steam": "استیم", "call": "کال",
    "reddit": "رِدیت", "notion": "نوشِن", "figma": "فیگما", "canva": "کَنوا", "adobe": "اَدوبی", "autocad": "اتوکد", "matlab": "مَتلَب",
    "latex": "لاتِک", "ryzen": "رایزِن", "ti": "تی_آی", "esim": "ای_سیم", "py": "پای", "mov": "موو", "captcha": "کَپچا", "pin": "پین",
    "jpeg": "جِی_پِگ", "gateway": "گِیت_وِی", "request": "ریکوئِست", "access": "اَکسِس", "lexus": "لِکسوس", "nissan": "نیسان", "honda": "هُندا",
    "mazda": "مَزدا", "volvo": "وُلوو", "porsche": "پورشه", "ferrari": "فِراری", "canon": "کَنون", "nikon": "نیکون", "bosch": "بوش",
    "siemens": "زیمِنس", "philips": "فیلیپس", "pepsi": "پِپسی", "cola": "کولا", "nestle": "نِستله", "brics": "بِریکس", "iso": "ایزو",
    "aids": "اِیدز", "nafta": "نَفتا", "asean": "آسه_آن", "imax": "آی_مَکس", "restaurant": "رستوران", "latte": "لاته", "espresso": "اِسپِرِسو",
    "cappuccino": "کاپوچینو", "sandwich": "ساندویچ", "protein": "پروتئین", "gym": "جیم", "fitness": "فیتنِس", "yoga": "یوگا", "at": "اَت",
    "it": "ایت", "this": "دیس", "that": "دَت", "your": "یور", "be": "بی", "from": "فِرام", "all": "آل", "how": "هاو", "what": "وات", "can": "کَن",
    "do": "دو", "make": "مِیک", "go": "گو", "get": "گِت", "have": "هَو", "not": "نات", "found": "فاند", "day": "دِی", "night": "نایت",
    "time": "تایم", "life": "لایف", "man": "مَن", "woman": "وومَن", "baby": "بِیبی", "girl": "گِرل", "boy": "بوی", "friend": "فِرِند",
    "house": "هاوس", "city": "سیتی", "street": "اِستریت", "water": "واتِر", "food": "فود", "car": "کار", "money": "مانی", "price": "پِرایس",
    "big": "بیگ", "red": "رِد", "blue": "بِلو", "green": "گِرین", "white": "وایت", "gold": "گُلد", "king": "کینگ", "queen": "کویین",
    "super": "سوپِر", "zurich": "زوریخ", "wien": "وین", "stuttgart": "اِشتوتگارت", "dusseldorf": "دوسِلدورف", "leipzig": "لایپزیگ",
    "hannover": "هانوفِر", "bremen": "بِرِمِن", "kassel": "کاسِل", "giessen": "گیسِن", "heidelberg": "هایدِلبِرگ", "universitat": "اونیورزیتِت",
    "hochschule": "هوخ_شوله", "bahnhof": "بان_هوف", "herr": "هِر", "frau": "فِراو", "danke": "دانکه", "bitte": "بیته", "guten": "گوتِن",
    "ausbildung": "آوسبیلدونگ", "anmeldung": "آنمِلدونگ", "termin": "تِرمین", "visum": "ویزوم", "kurs": "کورس", "prufung": "پروفونگ",
    "nein": "ناین"}.items()}
_LATIN_PHRASE = re.compile("|".join(re.escape(k) + "(?![A-Za-z0-9])" * k[-1].isalnum()  # but C++17
                                    for k in sorted(LATIN, key=len, reverse=True) if not k.isalpha()), re.I)
_LATIN_WORD = re.compile("[A-Za-z]+(?:'(?:s|t|re|ll|ve|m|d)(?![A-Za-z]))?")
_GERMAN_STREET = re.compile(r"((?:[A-Za-z]+[ -])?[A-Za-z]{0,30}?)[ -]?(?:[Ss]tr\.|[Ss]trasse(?![A-Za-z]))(?=\s?[0-9])")  # Bahnhofstr. 12
_TITLES = {"dr": "دکتر", "mr": "آقای", "mrs": "خانم", "ms": "خانم", "prof": "پروفسور", "eng": "مهندس", "no": "شمارۀ", "e.g": "برای مثال",
           "i.e": "یعنی", "etc": "و غیره", "vs": "در برابر", "et al": "و همکاران", "p": "صفحۀ", "pp": _half("صفحه_های"), "vol": "جلد", "fig": "شکل"}
_TITLE = re.compile(r"((?:no|pp?|vol|fig)(?=\.\s?[0-9])|" + "|".join(re.escape(t) for t in _TITLES if t not in ("no", "p", "pp", "vol", "fig")) +
                    r")\.(?![A-Za-z])", re.I)
_INITIALS = re.compile(r"(?:[A-Z]\.\s?){1,7}[A-Z](?![A-Za-z0-9])\.?|(?:[A-Z]\.){2,8}|[A-Z]\.(?=\s?[A-Z][a-z])")  # U.S.A., J. K., F. Kennedy
_CAMEL = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_ROMAN = re.compile(r"X{0,3}(?:IX|IV|V?I{0,3})(?![A-Za-z0-9])")
_ROMAN_ORDINAL = _cue("جنگ جهانی|لویی|پاپ|قرن|سد[هۀ]|شاه|هانری|ژان پل")
_FRENCH = {"A": "آ", "B": "بِ", "C": "ثِ", "D": "دِ", "E": "اِ", "K": "کا", "O": "اُ", "AB": "آ بِ"}
_FRENCH_LETTER = re.compile(r"(AB|[ABCDEKO])(?![A-Za-z])(?:\s?([+-])(?![0-9]))?")
_FRENCH_BEFORE = _cue("ویتامین|هپاتیت|گروه خونی?|خون", r"\s?(?:[A-Z][0-9]{0,2}\s?(?:و|،|یا)\s?)?")
_PAPER = re.compile(f"A(?=[0-6](?![0-9A-Za-z])| (?:سه|چهار|پنج){END})")
_ENGLISH_DATE = re.compile(_ENGLISH_NAMES + r"\s([0-9]{1,2})(?:st|nd|rd|th)?,?(?:\s([0-9]{4}))?(?![0-9])", re.I)
_SHEBA = re.compile(r"IR[ -]?([0-9]{2})((?:[ -]?[0-9]{4}){5})[ -]?([0-9]{2})(?![0-9])")
_CODE_FIRST = re.compile(rf"({'|'.join(CODES)})\s?(?=[0-9])")

_SOUNDS = [  # tried in this order at every position; the first that fits wins
    ("tion$", "شِن"), ("sion$", "ژِن"), ("ture$", "چِر"), ("ight", "ایت"), ("tsch", "چ"), ("sch", "ش"), ("tch", "چ"), ("sh", "ش"), ("ch", "چ"),
    ("kh", "خ"), ("gh", "ق"), ("zh", "ژ"), ("ph", "ف"), ("th", "ت"), ("ck", "ک"), ("wh", "و"), ("^kn", "ن"), ("^wr", "ر"), ("qu", "کو"),
    ("^x", "ز"), ("x", "کس"), ("ee", "ی"), ("ea", "ی"), ("ie", "ی"), ("oo", "و"), ("ou", "و"), ("ow", "و"), ("^au", "او"), ("au", "و"), ("aw", "ا"),
    ("oa", "و"), ("ai", "ِی"), ("ay", "ِی"), ("ei", "ای"), ("ey$", "ی"), ("ew", "یو"), ("ue$", "و"), ("oy", "وی"), ("oi", "وی"),
    ("i(?=[bcdfgklmnprstvz]e$|[nl]d$|gns?$)", "ای"), ("a(?=[bcdfgklmnprstvz]e$)", "ِی"), ("u(?=[bcdfgklmnprstvz]e$)", "یو"),
    ("(?<=[a-z][a-z])e$", ""), ("e$", "ی"), ("sc(?=[eiy])", "س"), ("^s(?=[ptkmnlcw])", "اس"), ("c(?=[eiy])", "س"), ("c", "ک"), ("g(?=e)", "ج"),
    ("^aa?", "آ"), ("aa?", "ا"), ("^e", "اِ"), ("e", "ِ"), ("^i", "ای"), ("i", "ی"), ("^o", "او"), ("o", "و"), ("^u(?=n[ivy])", "یو"), ("^u", "آ"),
    ("(?<=^[a-z])u(?=[a-z]$)", "ا"), ("(?<=^[a-z]{2})u(?=[a-z]$)", "ا"), ("u", "و"), ("y", "ی"), *zip("bdfghjklmnpqrstvwz", "بدفگهجکلمنپقرستووز"),
]
_SOUND = re.compile("|".join(f"(?P<s{k}>{pattern})" for k, (pattern, _) in enumerate(_SOUNDS)))


def _transliterate(word: str) -> str:
    """A readable guess at an unknown Latin word."""
    word = re.sub(r"([bcdfghjklmnpqrstvwxz])\1", r"\1", word.lower())
    out = _SOUND.sub(lambda m: _SOUNDS[int(m.lastgroup[1:])][1], word)
    return re.sub("(^|[اوی])ِ", lambda m: m[1] or "ا", out)  # a vowel mark needs a consonant to stand on


def _spell(word: str) -> str:
    return ZWNJ.join(JOINED_NAMES[c] for c in word.lower()) if len(word) > 1 else LETTER_NAMES[word.lower()]


def _latin_word(word: str) -> str:
    known = LATIN.get(word.lower())
    acronym = word.isupper() and (len(word) == 2 and word not in ("OK", "NO", "HI", "MY", "TI") or word == "ALT")  # IT, US; but «it works»
    if known and not acronym:
        return known
    if word[-1] == "s" and len(word) > 2 and word[:-1].isupper():  # PCs
        return f"{_latin_word(word[:-1])}{ZWNJ}ها"
    short = len(word) == 1 or len(word) == 2 and word.islower() or word.isupper() and len(word) < 6 and (len(word) < 4 or word[:-1].lower() not in LATIN)
    if short or word.lower() in ACRONYMS or len(word) < 7 and not re.search("[aeiouyAEIOUY]", word):
        return _spell(word)
    if word[-1] in "sS" and (word[:-1].lower() in LATIN or word[:-1].lower() in ACRONYMS):
        return f"{_latin_word(word[:-1])}{ZWNJ}ها"
    parts = _CAMEL.findall(word)
    if len(parts) > 1:
        return " ".join(map(_latin_word, parts))
    return " ".join(_transliterate(word[k:k + 40]) for k in range(0, len(word), 40))


def _latin(text: str, i: int, before: str):
    if m := _SHEBA.match(text, i):
        digits = re.sub("[^0-9]", "", m[0])
        fours = [digits[k:k + 4] for k in range(2, 26, 4)]
        return f"{_spell('IR')} {_group(digits[:2])}، " + "، ".join(f"{_group(f[:2])} {_group(f[2:])}".strip() for f in fours), m.end()
    if (m := _ENGLISH_DATE.match(text, i)) and 1 <= int(m[2]) <= 31:
        return f"{_day(int(m[2]))} {_english_month(m[1])}" + (f" {_say(int(m[3]))}" if m[3] else ""), m.end()
    if (m := _ENGLISH_MONTH.match(text, i)) and m[1][0].isupper() and (len(m[1]) > 3 or re.match(r"\s[0-9]{4}", text[m.end():m.end() + 5])):
        return _english_month(m[1]), m.end()
    if m := _TITLE.match(text, i):
        return _TITLES[m[1].lower()], m.end() - bool(_AT_END.match(text, m.end()))
    if m := _LATIN_PHRASE.match(text, i):
        return LATIN[m[0].lower()], m.end()
    if m := _GERMAN_STREET.match(text, i):
        return " ".join([*map(_latin_word, re.findall("[A-Za-z]+", m[1])), LATIN["strasse"]]), m.end()
    if before[-1:] == "(" and (m := _WITH_UNIT.match(text, i)) and text[m.end():m.end() + 1] == ")" and (len(m[2]) > 1 or m[4] or m[2] == "W"):
        return f"{UNITS[m[2]]}{_POWER[m[3]]}" + (f" بر {UNITS[m[4]]}{_POWER[m[5]]}" if m[4] else ""), m.end()
    if m := _INITIALS.match(text, i):
        end = m.end() - 1 if m[0][-1] == "." and _AT_END.match(text, m.end()) else m.end()  # the last dot also ends the sentence
        return _spell(re.sub("[^A-Z]", "", m[0])), end
    if (m := _ROMAN.match(text, i)) and len(m[0]) > 1:
        value = sum({"X": 10, "V": 5, "I": 1}[c] for c in m[0]) - 2 * ("IX" in m[0] or "IV" in m[0])
        return (_ordinal(value) if _ROMAN_ORDINAL.search(before) else _say(value)), m.end()
    if (m := _FRENCH_LETTER.match(text, i)) and _FRENCH_BEFORE.search(before):  # ویتامین ث, گروه خونی آ مثبت
        return _FRENCH[m[1]] + {"+": " مثبت", "-": " منفی", None: ""}[m[2]], m.end()
    if text[i] in "vV" and text[i + 1:i + 2].isdigit():
        return "" if _VERSION.search(before) else "نسخۀ", i + 1
    if m := _PAPER.match(text, i):
        return "آ", m.end()
    if m := _CODE_FIRST.match(text, i):
        return _price(text, m.end(), CODES[m[1]])
    m = _LATIN_WORD.match(text, i)
    words, end = _latin_word(m[0].replace("'s", "").replace("'", "")), m.end()
    if text.startswith("++", end):
        return f"{words} {LATIN['c++'].split(' ')[1]}", end + 2
    if text.startswith("+", end) and not re.match(r"\+\s?[0-9A-Za-z]", text[end:end + 3]):
        return f"{words} پِلاس", end + 1
    if re.match(r"\.[A-Za-z0-9]", text[end:end + 2]):  # report.pdf
        return f"{words} دات", end + 1
    return words, end


# ---- addresses on the web

_TLD = {"com": "کام", "org": "اُرگ", "net": "نِت", "gov": "گاو", "co": "کو", "me": "می", "info": "اینفو", "app": "اَپ", "dev": "دِو", "shop": "شاپ",
        "online": "آنلاین", "site": "سایت", "blog": "بلاگ", **{c: _spell(c) for c in "ir de edu io ai uk tv fr eu us ac ru ca tr at ch nl".split()}, "ly": "لی"}
_LABELS = r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.){1,4}"
_PATH = r"[^\s<>«»،؛()\"]{0,2000}"
_MAIL = re.compile(rf"([A-Za-z0-9][A-Za-z0-9._%+-]{{0,63}})@({_LABELS}[A-Za-z]{{2,12}})(?![A-Za-z0-9])")
_URL = re.compile(rf"(?:(?:https?|ftp)://(?:www\.)?|www\.)({_LABELS}[A-Za-z]{{2,12}})(?![A-Za-z0-9])(?::[0-9]{{1,5}})?([/?#]{_PATH})?|"
                  rf"({_LABELS}(?:{'|'.join(_TLD)}))(?![A-Za-z0-9-]|\.[A-Za-z])(/{_PATH})?", re.I)
_SCHEME = re.compile(r"(?:https?|ftp)://")
_ADDRESS_SIGNS = {".": "دات", "_": "آندِرلاین", "-": "خط تیره", "+": "پِلاس", "%": ""}


def _name(label: str) -> str:
    """One part of an address: words, letters, numbers and the signs between them."""
    parts = re.findall("[A-Za-z]+|[0-9]+|[._+%-]", label)
    return " ".join(_latin_word(p) if p.isalpha() else _integer(p) if p.isdigit() else _ADDRESS_SIGNS[p] for p in parts)


def _host(host: str) -> str:
    *labels, last = host.split(".")
    known = [_TLD.get(label.lower(), "") if k else "" for k, label in enumerate(labels)]
    return " دات ".join([a or _name(b) for a, b in zip(known, labels)] + [_TLD.get(last.lower()) or _name(last)])


def _web(text: str, i: int, before: str):
    if re.search(r"[A-Za-z0-9._%+@-]$", before):  # only at the start of a word, or long runs would cost quadratic time
        return None
    if m := _MAIL.match(text, i):
        return f"{_name(m[1])} اَت {_host(m[2])}", m.end()
    if m := _URL.match(text, i):
        raw = m[2] or m[4] or ""
        path = raw.rstrip(".,;:!?'")
        words, parts = _host(m[1] or m[3]), [p for p in path.split("/") if p]
        if len(path) <= 40 and all(w in LATIN for p in parts for w in re.split("[_-]", p.lower())):  # codes are not worth hearing
            words += "".join(f" اسلش {_name(p)}" for p in parts)
        return words, m.end() - len(raw) + len(path)
    if m := _SCHEME.match(text, i):
        return "", m.end()
    return None


# ---- signs

_NUMBER_WORD = f"{START}(?:" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + f"){END}"
_WORDS_AFTER = re.compile(rf"\s*({_NUMBER_WORD}(?:\s(?:و\s)?{_NUMBER_WORD}){{0,12}})")
_WORD_BEFORE = re.compile(rf"{_NUMBER_WORD}\s*$")
_SMALL_WORDS = {number_to_words(n): str(n) for n in range(1, 100)}
_USSD = re.compile(r"\*([0-9*]{1,30})#")
_TAGGED = re.compile(rf"#[{W}A-Za-z0-9_]+\s*$")
_BUTTON, _SYMBOL = _cue("کلید|دکم[هۀ]", r"\s"), _cue("علامت|نماد|نشان|کاراکتر", r"\s")
_UNIT_BEFORE = _cue(f"(?:(?:کیلو|سانتی|میلی|دسی){ZWNJ}?)?(?:متر|گرم|لیتر)|کیلو|(?:کیلو|مگا|گیگا|ترا)?(?:بایت|بیت)|(توما?ن|ریال|دلار|یورو)")
_PER = re.compile(rf"\s?(?:ساعت|ثانیه|دقیقه|(?:کیلو|سانتی|میلی|دسی)?{ZWNJ}?(?:متر|گرم|لیتر)|روز|هفته|ماه|سال|نفر){END}")
_DIGITS_BEFORE, _DIGITS_AFTER = re.compile(r"([0-9]{1,9})[%°]?\s*$"), re.compile(r"\s*([0-9]{1,9})")
_NUMBER_TAIL = re.compile(r"[0-9.,/٫]{1,30}[%°]?\s*$")


def _sign(text: str, i: int, before: str):
    c, after, end = text[i], text[i + 1:i + 25], i + 1
    left, right = _DIGITS_BEFORE.search(before), _DIGITS_AFTER.match(after)
    nxt = after[:1] or " "

    if c in "+(" and (found := _identity(text, i, before)):
        return found
    if c in MONEY:
        return _price(text, end + right.start(1), MONEY[c]) if right and right.start(1) < 2 else (MONEY[c], end)
    if c == "%":
        if right and (nxt != " " or not left):
            words, end = _amount(text, end + right.start(1), "")
            return (words if words.endswith("درصد") or re.match(r"\s?درصد", text[end:end + 6]) else f"{words} درصد"), end
        if not left and not _WORD_BEFORE.search(before) and (m := _WORDS_AFTER.match(text, end)):  # ٪ شصت و هفت این افراد
            return f"{m[1]} درصد", m.end()
        return "درصد", end
    if c == "-":
        return _dash(text, i, before, after, left, right)
    if c == "*":
        if m := _USSD.match(text, i):
            code = re.sub("[0-9]+|[*]+", lambda p: " ستاره " if p[0][0] == "*" else _group(p[0][-9:]), m[1])
            return f"ستاره {code} مربع", m.end()
        return "ضَربدَر" if left and right else "ستاره" if _BUTTON.search(before) or _SYMBOL.search(before) else "", end
    if c == "×":
        return "در" if left and "=" not in after else "ضَربدَر", end
    if c == "+":
        alone = not before.strip() or not after.strip()
        return "مثبت" if nxt.isdigit() and not left and before[-1:] in ("", " ", "(") else "" if alone else _half("به_علاوۀ"), end
    if c == "=":
        end = i + len(re.match("=+>?", text[i:i + 9])[0])
        return "،" if text[end - 1] == ">" else "مساوی است با" if before.strip() and text[end:end + 24].strip() else "", end
    if c in "<>":
        if not re.match(r"=?\s*-?[0-9A-Za-z]", after):
            return "", end
        return _half("کوچک_تر" if c == "<" else "بزرگ_تر") + (" یا مساوی" if nxt == "=" else " از"), end + (nxt == "=")
    if c == "~":
        between = left and right and not (before[-1:] == " " and nxt.isdigit())  # «5~10», but «2026 ~00:28»
        return "تا" if between else "حدود" if right else "", end
    if c == "^":
        if nxt in "23" and _UNIT_BEFORE.search(before):
            return _POWER[nxt], end + 1
        if not re.match("-?[0-9A-Za-z(]", after):
            return "", end
        return ("به توان منفی", end + 1) if nxt == "-" else ("به توان", end)
    if c == "/":
        return _stroke(text, i, before, after, left, right)
    if c == "#":
        if nxt.isdigit() and not re.match(rf"[0-9]+[_{LETTERS}A-Za-z]", after):
            return "شمارۀ", end
        if re.match(rf"[{LETTERS}A-Za-z0-9_]", nxt):
            return "، هشتگ" if _TAGGED.search(before) else "هشتگ", end
        return "مربع" if _BUTTON.search(before) else "هشتگ" if _SYMBOL.search(before) else "", end
    if c == "@":
        return "اَت" if re.match("[A-Za-z0-9_]", nxt) else "اَت ساین", end
    return {"°": "درجه", "&": "و", "µ": "مو", "|": "،", "•": "،"}.get(c, ""), end


def _scaled(text: str, start: int):
    """A number of money with its scale: 5m, 1.5 billion, ۱٫۵ میلیون."""
    n = _number(text, start, "")
    if m := _PRICE_SCALE.match(text, n.end):
        return _Number(f"{n.words} {_LETTER_SCALES.get(m[1].lower(), m[1])}", m.end())
    return n


def _price(text: str, start: int, name: str):
    n = _scaled(text, start)
    if m := _PRICE_TO.match(text, n.end):  # $10-20
        more = _scaled(text, m.end())
        return f"{n.words} تا {more.words} {UNIT_SOUND.get(name, name)}", more.end
    return _money(n, n.words, name), n.end


def _stroke(text: str, i: int, before: str, after: str, left, right):
    if re.search(rf"{START}و\s?$", before) and re.match(r"\s?یا", after):  # و/یا
        return "", i + 1
    if left and right:
        return "تقسیم بر" if "=" in after else "،", i + 1
    if _WORD_BEFORE.search(before) and (m := _WORDS_AFTER.match(text, i + 1)) and m[1] in _SMALL_WORDS:  # نود و هشت / دو درصد
        return "و " + _decimal("0", _SMALL_WORDS[m[1]]), m.end()
    if (unit := _UNIT_BEFORE.search(before)) and _PER.match(after):  # کیلومتر/ساعت, تومان/ماه
        return "در" if unit[1] else "بر", i + 1
    office = left and re.match(rf"\s?[{LETTERS}]{{1,3}}{END}", after)  # نامۀ ۱۲۳۴/ص/۱۴۰۳
    return "،" if office or re.search(rf"[{W})»]\s*$", before) else "", i + 1


_AIRCRAFT = re.compile(rf"(?:{START}(?:بوئینگ|ایرباس|فالکن|توپولف|ایلیوشین)|Boeing|Airbus)\s?$", re.I)
_SCALE_SAID = _cue(f"(?:سن|سنی|رد[هۀ]|باز[هۀ]|مقیاس|بین|از|محدود[هۀ]|طیف|سطح|عدد|اعداد|رقم|ارقام|کد|درج[هۀ]){TAIL}", "[^0-9]{0,8}")


def _dash(text: str, i: int, before: str, after: str, left, right):
    """A hyphen is a minus, a range, a result, a section number, a pause or nothing at all."""
    end, prev, nxt = i + 1, before[-1:] or " ", after[:1] or " "
    if left and right:
        a, b = int(left[1]), int(right[1])
        tail = _NUMBER_TAIL.search(before)
        further, stop = before[:tail.start()], end + right.end()
        if re.search("[A-Za-z]-?$", further):  # i7-13700, CVE-2024-3094
            return "", end
        if "=" in after or re.search(r"[+×*=]\s*$", further):
            return "منهای", end
        if _SECTION.search(further):  # شکل ۲-۳
            return "،", end
        if _AIRCRAFT.search(further):  # بوئینگ ۷۴۷-۴۰۰
            return "", end
        if len(left[1]) == 3 and re.search(rf"(?<![0-9])[0-9]{{2}}\s?[{LETTERS}]\s?$", further):  # the plate of a car
            return "،", end
        sport = _SPORT.search(further) or _SPORT.search(text, stop, stop + 30)
        teams = _TEAM_AFTER.match(text, stop) or _TEAM_BEFORE.search(further) and _RESULT_SAID.match(text, stop)
        result = b == 0 or a == b or b <= a < 10 or re.match(r"\s?به (?:نفع|سود)", text[stop:stop + 9]) or a == 0 and b < 10 and not _SCALE_SAID.search(further) and (
            teams or sport or _RESULT_SAID.match(text, stop)) or a < 200 and b < 200 and (
            _SCORE.search(further) and (b < a or _RESULT_ENDS.match(text, stop)) or
            teams and (a < 10 and b < 10 or sport) or _set_scores(further, a, b, text, stop) or b < a and sport)
        broken = re.search("[./٫]", tail[0]) or re.match("[./٫][0-9]", text[stop:stop + 2])  # ۲-۲/۵ ساعت
        if result and not broken and not _counted(text, stop) and not _AT_HOUR.search(further):
            return "بر", end
        return "" if re.match(rf"\s*[0-9]+\s?تا{END}", after) else "تا", end  # ۲-۳ تا کتاب
    if nxt.isdigit() and (not re.match(rf"[{W}A-Za-z0-9)]", prev) or before.endswith(("UTC", "GMT"))):
        return "منفی", end
    if prev != " " and nxt != " " or not after.strip():  # علمی-تخیلی, کووید-۱۹
        return "", end
    return "،", end


# ---- the scan

_STOP = re.compile(rf"[0-9A-Za-z{''.join(MONEY)}@#%*×=<>~/&°µ|•_\\\[\]{{}}'^+-]|\((?=\+|0[1-8][0-9]\))|(?<![^\s(«'/،])\.(?=[A-Za-z])|(?<=[0-9])\.(?=[a-z][a-z0-9]{{1,4}}(?![A-Za-z0-9]))|"
                   r"\.(?=[Nn][Ee][Tt](?![A-Za-z]))")
_BRACKETS = {"[": "(", "]": ")", "{": "(", "}": ")"}
_NUMBER_RULES = (_web, _date, _clock, _identity, _dotted, _falling_range, _amount)
_BEFORE = 60  # characters of context to the left
_LEADING_POINT = re.compile(r"(?<![^\s(])\.(?=[0-9])")
_LABEL = re.compile(rf"{START}(صص|[صجشپطخچ]|ک(?=\.))\.?\s?(?=[0-9])")
_LABELS_FA = {"ص": "صفحۀ ", "صص": _half("صفحه_های "), "ج": "جلد ", "ش": "شمارۀ ", "چ": "چاپ ", "پ": "پلاک ", "ط": "طبقۀ ", "ک": "کوچۀ ", "خ": "خیابان "}
_ON_A_CAR = re.compile(rf"(?<=[0-9][0-9] )[{LETTERS}]\s?[0-9]{{3}}\s?(?:-|ایران)\s?[0-9]{{2}}(?![0-9])")
_OPTION = _cue(f"گزین[هۀ]|گزینه{ZWNJ}ی|بند|مورد|قسمت|کلاس|گروه|حرف|ردیف|بخش|مجموع[هۀ]|تیم|نوع|پاسخ|جواب|سؤال|سوال|ویتامین|هپاتیت|"
               "نقط[هۀ]|ضلع|زاوی[هۀ]|نمون[هۀ]|شکل|طرح|پلن|فاز|مدل|دست[هۀ]|رأس|محور|سناریو|بلوک|سالن")


def _is_option(m: re.Match) -> bool:
    """The letter names a choice, as in «گزینۀ ج»."""
    return bool(_OPTION.search(m.string[max(0, m.start() - 12):m.start()]))


def _extension(text: str, i: int):
    return (LATIN[".net"], i + 4) if re.match("net(?![A-Za-z])", text[i + 1:i + 5], re.I) else ("دات", i + 1)


def _scan(text: str) -> str:
    if not _STOP.search(text):
        return text
    text = _LEADING_POINT.sub("0.", text)
    text = _LABEL.sub(lambda m: m[0] if _is_option(m) or _ON_A_CAR.match(text, m.start()) else _LABELS_FA[m[1]], text)
    out, at = [], 0
    while m := _STOP.search(text, at):
        i, c = m.start(), m[0]
        out.append(text[at:i])
        before = text[max(0, i - _BEFORE):i]
        if c in _BRACKETS:
            words, at = _BRACKETS[c], i + 1
        elif c.isdigit():
            words, at = next(found for rule in _NUMBER_RULES if (found := rule(text, i, before)))
        elif c == "." or c != "µ" and c.isalpha():
            words, at = _web(text, i, before) or (_latin(text, i, before) if c != "." else _extension(text, i))
        elif c == "(":
            words, at = _identity(text, i, before) or (c, i + 1)
        else:
            words, at = _sign(text, i, before)
        out.append(f" {words}" if text.startswith(ZWNJ, at) else f" {words} ")
    out.append(text[at:])
    return "".join(out)


# ---------------------------------------------------------------- step 3: Persian text

LETTER_NAMES_FA = dict(zip("ابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهی",
                           "الف بِ پِ تِ ثِ جیم چِ حِ خِ دال ذال رِ زِ ژِ سین شین صاد ضاد طا ظا عین غین فِ قاف کاف گاف لام میم نون واو هِ یِ".split()))
_HONORIFICS = {k: _half(v) for k, v in {  # صَلَّ_الله is how the phoneme model comes closest to the spoken form
    "ع": "علیه_السلام", "ص": "صَلَّ_الله علیه و آله", "س": "سلام_الله علیها", "ره": "رحمت_الله علیه", "عج": "عجل_الله تعالی فَرَجَه",
    "رض": "رضی_الله عنه", "صلوات": "صَلَّ_الله علیه و آله"}.items()}
_HONORIFIC = re.compile(rf"(?<=[{LETTERS}{VOWELS}])\s?\(\s?({'|'.join(_HONORIFICS)})\s?\)")
_DOTTED_FA = {"هش": "هجری شمسی", "هخ": "هجری خورشیدی", "هق": "هجری قمری", "قم": "قبل از میلاد", "پم": "پیش از میلاد", "بم": "بعد از میلاد", "قظ": "قبل از ظهر",
              "بظ": "بعد از ظهر", "رک": "رجوع کنید به", "نک": "نگاه کنید به", "پن": _half("پی_نوشت"), "جاا": "جمهوری اسلامی ایران", "جا": "جمهوری اسلامی", "قا": "قانون اساسی", "قما": "قانون مجازات اسلامی", "صپ": "صندوق پستی"}
_ARTICLE_NUMBER = _cue(rf"(?:ماد[هۀ]|مواد|تبصر[هۀ]|اصل)(?:\s(?:و\s|تا\s)?{_NUMBER_WORD}){{1,9}}", r"\s")
_LETTER_DOTS = re.compile(rf"{START}(?:[{LETTERS}]\s?\.\s?){{1,7}}(?!و{END}(?!\.))[{LETTERS}]{END}(?:\s?\.)?")  # not the و of «ق.م. و»
_TITLES_FA = re.compile(rf"{START}([{LETTERS}])(?<!و)\. ?(?=[{LETTERS}]{{2}}|و )")
_PERSON = _cue("خانم|آقای?|دکتر|مهندس|استاد", r"\s")
_POETS = re.compile(f"(?:امید|آزاد|سرشک|بامداد|سایه|آذین|به[{ZWNJ} ]?آذین){END}")  # م. امید is a pen name
_LATIN_NAME = "(?:ا?ئی|اِ?ی|بی|سی|دی|اِ?ف|جی|اِ?چ|آی|جِی|کِ?ی|ال|اِل|ام|اِم|ان|اِن|او|اُ|پی|کیو|آر|اس|اِس|تی|یو|وی|دبلیو|دابلیو|ایکس|وای|زِ?د|زی)"
_ACRONYM_FA = re.compile(rf"{START}{_LATIN_NAME}(?:\.{_LATIN_NAME}){{1,7}}(?:\.(?:تری|فور))?{END}")  # بی.بی.سی
_BMW = re.compile(rf"{START}بی?\.ا?م\.و{END}")
_INITIALS_FA = re.compile(rf"{START}((?:{_LATIN_NAME}\. ){{1,4}})(?=[{LETTERS}]{{2}})")  # جان اف. کندی, تی. اس. الیوت
_ONLY_LETTERS = frozenset("بی اف جی اچ اِچ اِف ال اِل آر اس اِس تی کیو دبلیو دابلیو ایکس".split())  # the others are words too: او, سی, کی, وی, دی
_LATIN_NAME_BEFORE = re.compile(rf"{START}{_LATIN_NAME}[{ZWNJ} ]$")
_AFTER_A_STOP = re.compile(  # such a word opens a sentence and is nobody's surname: «جواد س. در ادامه»
    rf"(?:در|به|از|با|بر|برای|که|تا|این|آن|او|ما|من|شما|هم|یا|اما|ولی|سپس|بعد|پس|اگر|چون|است|بود|شد|هر|همه|یک|وی|نیز|البته|همچنین|حالا|الان|ن?می){END}")
_LIST_OF_LETTERS = re.compile(rf"{START}الف\. (?=.{{1,300}}? ب\. )")
_LIST_ITEM = re.compile(r"[.؛،]? ([بپتثجده])\. (?=[^ .])")
_NEXT_LETTERS = {"الف": "ب", "ب": "جپ", "ج": "د", "پ": "ت", "د": "ه", "ت": "ث"}
_ADDRESS = re.compile(rf"{START}(?:خ|خیابان|بلوار|میدان|کوچ[هۀ]|پلاک|طبق[هۀ]|محل[هۀ]|شهرک|بزرگراه|اتوبان|جنب|نبش|نرسیده|چهارراه|سه{ZWNJ}?راه|فلکه|کوی|زنگ|آدرس|"
                      rf"نشانی|کد{ZWNJ}?\s?پستی|تقاطع){END}")
_SQUARE = re.compile(rf"{START}م\. (?=(?:آزادی|انقلاب|ولیعصر|ونک|فردوسی|تجریش|امام|رسالت|شوش|راه{ZWNJ}?\s?آهن|صادقیه|توحید|قدس|شهدا|بهارستان|خراسان){END})")
_STREET = re.compile(rf"{START}([خک])(\.?) (?=[{LETTERS}]{{2}})")
_HOLY = re.compile(rf"({START}(?:امام|حضرت|پیامبر|پیغمبر|رسول)(?: [{LETTERS}]{{2,12}}){{0,2}}) (ع|ص|س|عج|ره){END}(?!\))")
_WORD_FIXES = [(re.compile(pattern), new) for pattern, new in (
    (f"{START}(?:ه{{3,}}|خ{{3,}}){END}", "هه هه"),  # written laughter
    (f"([{LETTERS}])\\1{{2,}}", r"\1"),  # سلاااام
    (rf"{START}وغیره{END}", "و غیره"),
    (rf"{START}الخ{END}", "الی آخر"),
    (rf"(?:^|(?<=[(،؛.] )|(?<=\())(?:رک|نک)\s?[.:]\s?(?=[{LETTERS}])", "نگاه کنید به "),
    (rf"(هزار|میلیون|میلیارد) ت{END}", r"\1 تومان"),
    (rf"{START}({'|'.join(ONES[1:13])}): ?(?=[{LETTERS} ]{{2,14}} دقیقه)", r"\1 و "),  # ساعت ده:سی دقیقه
    (rf"{START}ق ظ{END}", "قبل از ظهر"),
    (rf"{START}ب ظ{END}", "بعد از ظهر"),
    (r"(?:^|(?<=[.؟!…] ))س\s?:", "سؤال:"),
    (r"(?:^|(?<=[.؟!…] ))ج\s?:", "جواب:"),
    (rf"{START}سی[{ZWNJ} ]ام(?=(?:ین)?{END})", _half("سی_اُم")),  # read as si-am otherwise
    (rf"{START}هفده(?=م(?:ین)?{END}|[^{LETTERS}{VOWELS}]|$)", "هِفدَه"),  # read as hafdah otherwise
    (rf"(?<=[{LETTERS}]ه) ی{END}", f"{ZWNJ}ی"),  # خانه ی ما
    (rf"(?<=[{LETTERS}][{LETTERS}]ه)(?=ها(?:ی(?:ی|م|ت|ش|مان|تان|شان)?)?{END})", ZWNJ),  # بچهها
)]

# Verb forms that can follow می and نمی. Only these are joined, so that میز, میدان and the name «ترزا می» stay as they are.
_PRESENT = ("کن شو رو ده دار گوی گیر آی خواه توان دان بین شنو خور زن بر آور گذار گذر نویس خوان رس مان ساز پرداز انداز یاب کش پوش فروش خر خند ترس "
            "لرز پرس فهم شناس آموز سوز دوز پز ریز خیز گریز آویز آمیز انگیز بند پسند نشین چین بخش کوش جوش نوش فرست ایست خواب تاب شتاب رقص چرخ چسب "
            "گرد گردان پرور پرست شکن افکن فزای افزای آرای پیمای سرای گشای نمای ربای ستای فرمای آزمای زای بار سپار شمار فشار انگار کار گمار آزار خراش "
            "تراش پاش باش تاز ناز نواز گداز افروز جوی شوی روی مال نال بال خز وز پر چر گستر کوب روب آشوب فریب رم دو تپ کاه افت لنگ پیچ پذیر رسان "
            "کشان گذران ترسان خوران پوشان چرخان سوزان پندار اندیش انجام طلب جنگ لغز ارز نام مک بوس گنج نگر ران پیوند میر چشان نشان "
            "تون دون خون مون شین ذار زار رسون گردون چرخون سوزون پوشون ترسون گذرون فهمون چسبون کشون پرون لرزون پیچون شکون "
            "باف جه نه ره کاو بلع سنج گز چک جنب زدای آلای آسای آغاز قاپ دزد خار خاران خشک پوس درخش هراس شکاف شکف تکان رهان پران خندان گریان لرزان رقصان فهمان "
            "جوشان خوابان گنجان چسبان پیچان ترک ترکان غلت خروش ستیز گرای پای پوی بوی پالای آشام فرسای تراو شمر سپر فشر ساب شکان خندون خوابون رقصون جوشون تکون "
            "نشون ترکون شور لیس").split()
_SHORT_PRESENT = "گ ر ش د خوا".split()  # می‌گم, می‌ره, می‌شه, می‌دن, می‌خوام
_PAST = ("کرد شد داد گفت گرفت رفت آمد اومد خواست توانست تونست دانست دونست دید شنید خورد زد برد آورد گذاشت گذشت نوشت خواند خوند رسید ماند موند "
         "ساخت پرداخت انداخت باخت یافت کشید کشت پوشید فروخت خرید خندید گریست ترسید لرزید پرسید فهمید شناخت آموخت سوخت دوخت پخت ریخت گریخت آویخت "
         "آمیخت انگیخت بست پسندید نشست چید بخشید کوشید نوشید جوشید فرستاد ایستاد خوابید تابید شتافت رقصید چرخید چسبید گشت گردید پرورد پرستید شکست "
         "افکند افزود آراست پیمود سرود گشود نمود ربود ستود فرمود آزمود زیست بارید سپرد شمرد فشرد انگاشت پنداشت کاشت گماشت آزرد خراشید تراشید پاشید "
         "تاخت نواخت گداخت افروخت جست شست رویید مالید نالید بالید خزید وزید پرید چرید گسترد کوبید فریفت دوید تپید کاست افتاد لنگید پیچید پذیرفت رساند "
         "رسوند گذراند گذروند کشاند ترساند چرخاند سوزاند اندیشید انجامید طلبید جنگید لغزید ارزید نامید بوسید گنجید نگریست راند پیوست بود داشت "
         "بافت جهید نهاد کاوید بلعید سنجید گزید چکید جنبید زدود آلود آسود قاپید دزدید خارید خاراند خشکید پوسید درخشید هراسید شکافت شکفت تکاند رهاند پراند "
         "خنداند گریاند لرزاند رقصاند فهماند جوشاند خواباند گنجاند چسباند پیچاند ترکید ترکاند غلتید خروشید ستیزید گرایید پایید پویید بویید پالود آشامید "
         "فرسود تراوید سابید شکاند خندوند خوابوند ذاشت لیسید").split()
_PAST_STEMS = frozenset(_PAST)
VERBS = frozenset([stem + end for stem in _PRESENT for end in "م ی د یم ید ند ه ین ن".split()]
                  + [stem + end for stem in _SHORT_PRESENT for end in "م ی ه یم ین ن".split()] + ["خواد", "خوای", "آم", "آد"]
                  + [stem + end for stem in _PAST for end in ("", *"م ی یم ید ند ه ین ن".split())]
                  + ["توان", "بایست", "بایستی", "باید"])
_PERFECT = re.compile(rf"ه( ?)(ام|ای(?! کاش)|ایم|اید|اند){END}")
_PURE_PAST = frozenset("کرد رفت شد بود داد گفت گرفت آمد زد آورد نوشت خواند ماند کشید انداخت فروخت شنید فهمید پرسید فرستاد دانست توانست".split())  # no nouns
# «بیا ها!»: here ها is a warning, not a plural.
_WARNED = frozenset([stem + end for stem in _PAST for end in "م ی یم ید ند ین ن".split()] + "بیا نیا باشه آره نه خب هست نیست داره دارم خوبه بده".split())
# Joined spellings that are, or can also be, other words.
_NOT_VERBS = frozenset("میدانی میزان میان میانه میانی میری میریم نمیرم نمیری نمیره نمیرد نمیریم نمیرید نمیرند نمیرن میدین میشان مینا میدون".split())
_CHOICE = re.compile(rf"(?<![(«{W}])(?<!\( )(الف|[{LETTERS}])\)(?= )")  # الف) سیب ب) موز
_OBJECT = re.compile("(?:ت|ش|تون|شون|مون|تان|شان|مان)$")
_VERB = re.compile(rf"{START}((?:بر|در|وا|فرا|فرو|باز)?ن?می)( ?)([{LETTERS}]+)")

_ADJECTIVES = frozenset(
    "آرام بزرگ کوچک کوچیک صمیمی اصلی واضح قوی سریع ضعیف مشکل پیش بیش مهم قدیمی طولانی سنگین ساده طبیعی وحشی نزدیک دور فعال پایین گسترده راحت دقیق "
    "پیچیده وخیم جذاب مطمئن مستقل کامل پررنگ تنگ عقب کم آسان آسون اساسی دیر زود بالا وسیع شیرین شفاف مفصل مناسب لایق گرم سرد شلوغ خلوت جامع جالب پیشرفته "
    "موفق محکم عمیق عادی کاربردی جوان پیر باارزش ایمن مثبت منفی مطلوب جدی رایج ابتدایی محبوب تخصصی سالم شاداب سخت بد خوب ارزان گران گرون ارزون ارزنده "
    "سازنده ضروری ژرف درونی دشوار عمومی نهایی بنیادی عالی منعطف روشن تاریک برجسته مسلط متفاوت تازه کهنه آگاه مصمم کلیدی روان منطقی شایع آهسته محسوس پست "
    "کثیف تمیز خصوصی درست عمده مفید جزئی خوشحال ناراحت غنی فقیر کلی منسجم لطیف عجیب زیاد سبک شجاع باهوش مهلک جدید ملموس خطرناک خشک نازک ضخیم کلفت مسن "
    "واقعی مخوف درخشان صحیح تلخ آسوده حساس شایسته راضی زنده کوتاه بلند پهن باریک خام معتبر نمایان داغ خنک خلاق متنوع محروم زیبا قشنگ زشت چاق لاغر پرکار "
    "کمرنگ نرم زبر تند کند شور ترش پخته خسته خوشمزه مهربان عزیز نو کهن عاقل ثروتمند قدرتمند نیرومند ارزشمند هوشمند بهداشتی اقتصادی".split())
_COMPARATIVE = re.compile(rf"{START}([{LETTERS}{ZWNJ}]{{2,20}}) (تر(?:ین|ی)?){END}(?! و (?:تازه|خشک|تمیز))")  # but لباس تر و تمیز
_PLURAL_FA = re.compile(rf"{START}([{W}]{{2,30}}) (ها(?:ی(?:ی|م|ت|ش|مان|تان|شان)?|ش|شون|تون)?){END}")  # not هامون or هاست


def _join_verb(m: re.Match) -> str:
    prefix, space, verb = m.groups()
    known = verb in VERBS or _OBJECT.sub("", verb) in VERBS  # می‌بینمت
    return prefix + ZWNJ + verb if known and (space or prefix + verb not in _NOT_VERBS) else m[0]


def _join_perfect(m: re.Match) -> str:
    """رفته ام and رفتهاند. A glued ام or ایم is joined only behind a stem that is no noun: خریدهایم are also my purchases."""
    stem = re.search(f"[{LETTERS}]*$", m.string[max(0, m.start() - 12):m.start()])[0]
    stem = stem[1:] if stem[:1] == "ن" and stem[1:] in _PAST_STEMS else stem
    sure = stem in _PAST_STEMS and (m[1] or m[2] in ("اند", "اید")) or stem in _PURE_PAST and m[2] in ("ام", "ایم")
    return f"ه{ZWNJ}{m[2]}" if sure else m[0]


def _join_plural(m: re.Match) -> str:
    word, ending = m.groups()
    warning = ending == "ها" and (word in _WARNED or word[-1] == "ه" and word[:-1] in _ADJECTIVES or re.match(f"ن?می{ZWNJ}", word) or word[0] in "بن" and word[1:] in VERBS)  # نری ها!
    return m[0] if warning or word in ("ها", "های", "هه") else word + ZWNJ + ending


def _join_comparative(m: re.Match) -> str:
    return m[1] + ZWNJ + m[2] if m[2] == "ترین" or m[1] in _ADJECTIVES else m[0]


def _expand_dots(m: re.Match) -> str:
    letters = re.sub(f"[^{LETTERS}]", "", m[0])
    last = m[0][-1] == "." and _AT_END.match(m.string, m.end())  # the last dot of the text also ends the sentence
    civil = letters == "قم" and _ARTICLE_NUMBER.search(re.sub(f"[{VOWELS}]", "", m.string[max(0, m.start() - 60):m.start()]))
    known = "قانون مدنی" if civil else _DOTTED_FA.get(letters)
    return (known or " ".join(LETTER_NAMES_FA.get(c, c) for c in letters)) + ("." if last else "")


def _expand_title(m: re.Match) -> str:
    """د. رضایی is a doctor, ر. اعتمادی has an initial."""
    person = _PERSON.search(m.string[max(0, m.start() - 8):m.start()])  # «خانم م. گفت»
    if _is_option(m) or not person and _AFTER_A_STOP.match(m.string, m.end()):  # گزینۀ د. درست است
        return m[0]
    title = {"د": "دکتر ", "م": "مهندس ", "خ": "خیابان "}.get(m[1])
    return title if title and not person and not _POETS.match(m.string, m.end()) and not m.string.startswith("و ", m.end()) else LETTER_NAMES_FA.get(m[1], m[1]) + " "


def _expand_street(m: re.Match) -> str:
    """خ آزادی ک شهید رضایی, when the text around is an address. A bare ک is also how people type که."""
    around = [bool(_ADDRESS.search(m.string, *span)) for span in ((max(0, m.start() - 60), m.start()), (m.end(), m.end() + 60))]
    sure = any(around) if m[1] == "خ" or m[2] else all(around)
    return ("خیابان " if m[1] == "خ" else "کوچۀ ") if sure and not _is_option(m) else m[0]


def _join_names(m: re.Match) -> str:
    """بی.بی.سی, but «خسته ام.او رفت» are two sentences."""
    names = m[0].split(".")
    words = len(names) == 2 and not {*_ONLY_LETTERS, "پی", "آی", "یو", "زد"} & set(names) and m[0] != "سی.دی"
    return m[0] if words or names[0] == "ام" and m.string[max(0, m.start() - 2):m.start()] == "ه " else ZWNJ.join(names)


def _drop_dots(m: re.Match) -> str:
    """The dots of foreign initials end no sentence, but those of «فایل پی دی اف. بعد» and «روز مرگ او. پنج» do."""
    initials = not _ONLY_LETTERS.isdisjoint(m[1].replace(".", "").split()) and not _LATIN_NAME_BEFORE.search(m.string[max(0, m.start() - 8):m.start()])
    return m[1].replace(".", "") if initials else m[0]


def _letter_list(text: str) -> str:
    """«الف. سیب ب. موز» lists choices; its letters are no initials."""
    first = _LIST_OF_LETTERS.search(text)
    if not first or _is_option(first):
        return text
    last = "الف"

    def item(m):
        nonlocal last
        if m[1] not in _NEXT_LETTERS.get(last, ""):
            return m[0]
        last = m[1]
        return f". {last}، "

    return f"{text[:first.start()]}الف، " + _LIST_ITEM.sub(item, text[first.end():])


_FOREIGN = re.compile(f"[^{W}{MARKS} ]+")
_RUN = re.compile(r"[،.؟!؛:…](?:\s*[،.؟!؛:…])+")
_HOLLOW = re.compile(r"[(«][\s،.؟!؛:…()«»]*+")  # possessive, so that a long run costs linear time
_SPACING = [(re.compile(pattern), new) for pattern, new in (
    (r"([(«])[\s،.؟!؛:…]+", r"\1"),
    (r"[\s،؛:]+([)»])", r"\1"),
    (r"\s+(?=[،.؟!؛:…])", ""),
    (f"([،.؟!؛:…)»])(?=[{LETTERS}(«])", r"\1 "),
    (f"(?<=[{LETTERS}{VOWELS}])(?=[(«])", " "),
    (r"^[\s،.؟!؛:…)»]+", ""),
    (r" {2,}", " "),
)]


def _one_mark(m: re.Match) -> str:
    s = m[0] + "…" * (m[0].count(".") > 2)
    return "؟!" if "؟" in s and "!" in s else next(c for c in "؟!….:؛،" if c in s)


def _cancel(m: re.Match) -> str:
    """Drop the brackets of a run of marks that have nothing between them, with the marks inside."""
    out, opened = [], []
    for c in m[0]:
        if c in ")»" and opened:
            del out[opened.pop():]
            out += [" "] * (out[-1:] != [" "])  # one is enough: patterns for spaces get slow on long runs
            continue
        if c in "(«":
            opened.append(len(out))
        out.append(c)
    return "".join(out)


def _marks(text: str) -> str:
    text = text.replace(",", "،").replace(";", "؛").replace("?", "؟")
    text = _FOREIGN.sub(" ", text)
    for pattern, new in _REPAIRS:
        text = pattern.sub(new, text)
    text = _RUN.sub(_one_mark, _HOLLOW.sub(_cancel, text))
    for pattern, new in _SPACING:
        text = pattern.sub(new, text)
    return text.strip() if re.search(f"[{LETTERS}]", text) else ""


def _persian(text: str) -> str:
    if "." in text:  # before a space goes behind the dots
        text = _ACRONYM_FA.sub(_join_names, _BMW.sub(LATIN["bmw"], text))
    text = _marks(text)
    if "(" in text:
        text = _HONORIFIC.sub(lambda m: m[0] if _is_option(m) else f" {_HONORIFICS[m[1]]}", text)
    text = _STREET.sub(_expand_street, _SQUARE.sub("میدان ", _HOLY.sub(lambda m: f"{m[1]} {_HONORIFICS[m[2]]}", text)))
    if "." in text:
        text = _INITIALS_FA.sub(_drop_dots, _letter_list(text))
        text = _TITLES_FA.sub(_expand_title, _LETTER_DOTS.sub(_expand_dots, text))
    for pattern, new in _WORD_FIXES:
        text = pattern.sub(new, text)
    text = _CHOICE.sub(lambda m: m[0] if _in_bracket(m) else f"{'' if _is_option(m) else '. '}{m[1]}، ", text)
    text = _VERB.sub(_join_verb, text)
    text = _PERFECT.sub(_join_perfect, text)
    text = _PLURAL_FA.sub(_join_plural, text)
    return _COMPARATIVE.sub(_join_comparative, text)


# ---------------------------------------------------------------- the public functions

def normalize(text: str) -> str:
    """The text as a reader would say it. Never raises, and is stable under a second call."""
    text = _scan(_clean(text))
    for _ in range(9):  # two rounds are the rule; the limit only guards against a cycle
        new = _persian(text)
        if new == text:
            break
        text = new
    return text


_SENTENCE = re.compile(r"[^.؟!]*(?:[.؟!]+[)»]*|$)")
_JOINT = re.compile(" (?=(?:و|که|اما|ولی|زیرا|چون|تا|اگر|یا|بلکه|سپس|همچنین|وقتی|هنگامی) )")


def split_sentences(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Sentences ready to speak. One longer than `limit` is cut at its best pause, and every piece gets a final mark."""
    return [piece for piece, _ in sentence_pieces(text, limit)]


def sentence_pieces(text: str, limit: int = MAX_CHARS) -> list[tuple[str, str]]:
    """The same with what stood at each cut: a mark (، ؛ :), a space, or nothing where the sentence really ends."""
    out, limit = [], max(20, limit)                                                    # a piece must hold at least a word
    for m in _SENTENCE.finditer(normalize(text)):
        rest = m[0].strip()
        while re.search(f"[{LETTERS}]", rest):
            at = _pause(rest, limit) if len(rest) > limit else len(rest)
            cut = rest[at - 1:at] if re.search(f"[{LETTERS}]", rest[at:]) else ""
            piece, rest = rest[:at].strip("،؛: "), rest[at:]
            piece = re.sub(r"([.؟!…]+)([)»]+)$", r"\2\1", piece)  # «بیا.» becomes «بیا».
            if re.search(f"[{LETTERS}]", piece):
                out.append((piece if piece[-1] in ".؟!…" else piece + ".", cut if cut in "،؛:" else " "))
    return out


def _pause(sentence: str, limit: int) -> int:
    """Where to break a sentence that is too long to speak in one go: at a mark, before a conjunction, at a space."""
    window = sentence[:limit]
    for marks in ("؛", ":…", "،"):
        at = max(window.rfind(c) for c in marks)
        if at > limit * 0.3:
            return at + 1
    spaces = [m.start() for m in re.finditer("(?<=.) ", window)]
    whole = [at for at in spaces if not _inside_number(sentence, at)]
    joints = [at for at in whole if at > limit * 0.4 and _JOINT.match(sentence, at)]
    return (joints or whole or [at for at in spaces if sentence.startswith(" و ", at)] or spaces or [limit])[-1]


def _inside_number(sentence: str, at: int) -> bool:
    around = sentence[max(0, at - 16):at].split(" ")[-1], sentence[at + 1:at + 17].split(" ")[0]
    return all(w == "و" or re.sub(f"[{VOWELS}]", "", w) in NUMBER_WORDS for w in around)


def main() -> None:
    import argparse
    import sys

    p = argparse.ArgumentParser(description="Write Persian text out in words.")
    p.add_argument("text", nargs="*", help="read from standard input when left out")
    p.add_argument("--sentences", action="store_true", help="one sentence per line, as it is spoken")
    a = p.parse_args()
    text = " ".join(a.text) or sys.stdin.read()
    print("\n".join(split_sentences(text)) if a.sentences else normalize(text))


if __name__ == "__main__":
    main()
