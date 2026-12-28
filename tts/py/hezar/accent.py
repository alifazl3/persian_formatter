"""Which vowel of a Persian word carries the accent.

Nouns, adjectives, participles and bare past verbs take it on the last syllable. Everything that is only hung on
behind takes none: personal endings (RAFtam, KOnand), possessive pronouns (keTAbaS, xoDEmAn), the copula. The verbal
prefixes mi-, nemi-, na- and be- pull it to the front. A few adverbs and conjunctions have it on the first syllable.
Checked against the pitch of 13 hours of speech: see reports/experiments.md, experiment 012.
"""
from __future__ import annotations

import re
from functools import lru_cache

# Words that carry no accent of their own: they lean on a neighbour, as short function words do in English.
UNACCENTED = frozenset(("o", "va", "ke", "rA", "ro", "be", "az", "?az", "dar", "bA", "tA", "bar", "?ast", "?and", "yA"))

PAST = ("کرد|بود|شد|گفت|رفت|داد|زد|دید|آمد|اومد|خواست|توانست|تونست|دانست|دونست|داشت|گرفت|نوشت|خورد|گذاشت|ذاشت|نشست|رسید|کشید|شنید|پرسید|فهمید|خرید|"
        "ماند|موند|آورد|اورد|یافت|ساخت|انداخت|افتاد|گذشت|شناخت|فروخت|پذیرفت|خواند|خوند|ریخت|آموخت|ایستاد|خندید|ترسید|خوابید|چرخید|پوشید|بخشید|کوشید|رساند|رسوند|"
        "برگشت|گشت|پرداخت|فرستاد|جنگید|لرزید|دوید|پرید|چسبید|بوسید|نامید|سوخت|دوخت|پخت|شکست|بست|شست|جست|هست|نیست|بایست|شایست")
PRESENT = ("کن|شو|رو|گوی|گو|دار|خواه|توان|تون|دان|دون|بین|آی|ده|زن|گیر|خور|نویس|خوان|خون|باش|گذار|ذار|مان|مون|یاب|ساز|پرس|فهم|فرست|نشین|شین|خواب|پوش|فروش|"
           "کش|شناس|شنو|پذیر|گرد|رس|رسان|رسون|انداز|افت|ایست|خند|ترس|چرخ|بخش|کوش|آموز|آور|بر|خر|پرداز|بند|شکن|ریز|سوز|دوز|پز|جنگ|لرز|چسب|نام|گزار|گستر|افزا|کار")
ENDING = "(م|ی|د|ه|یم|ید|ین|ند|ن)"
BARE_PAST = re.compile(f"({PAST})")
# Not here, because nouns look the same: raftan (to go), CarxE (cycle), paziri (-ability).
FINITE = re.compile(f"({PAST})(م|ی|یم|ید|ین|ند)|({PRESENT})(م|د|یم|ید|ین|ند|ن)|(کن|دار|گیر|خور|باش|تون)ه|(کن|شو|دار|باش|خواه|خوا|توان|تون|دان|دون|گیر)ی")
NEGATIVE = re.compile(f"ن(ی?)({PAST}|{PRESENT}|خوا|یا|یای|یفت|یاور|یار|ش|ر|گ|د){ENDING}?")
WISH = re.compile(f"ب(ی?)({PRESENT}|خوا|یا|یای|یفت|یاور|یار|یاموز|ا?یست|ش|ر|گ|د|ذار|ین){ENDING}?")
NOT_VERBS = frozenset("کنی زنی رسی بری کاری کارم کارد کاره کاری دارم‌ مانی نامی نامه نامم بندی بنده بندم بدن بدی برد برده بردن نرم نرمی نان ناد نگه نرخ نگین گردن گرده گردی گردم دهی ده دهه دهم خری خرم کشی کشم روی رویم روم گویی خوابی خوابم پوشه پوشی پزی سوزن سوزی سازه سازی سازم بخشی بخشم بخشه جنگی جنگم رسم شکنه خنده ترسم کوشی زنم زنده بینی خون خونی خونم بیرون بدون بیدار بیداری نمونه مانند نهان نشان بیمار بیماری بیان بینم بندد خواب کشند".split())
FIRST = frozenset("چیزی کسی کمی خیلی چرا چنین شاید باید زیرا همین آری بله".split())   # by the narrator's pitch; ولی, اگر, یعنی, وقتی are not
NOUN_AM = frozenset("آدم قدم مریم قلم شکم عدم محرم مسلم مقدم منظم مصمم جهنم شبنم درهم فراهم باهم متهم مرهم پرچم حرم کرم ورم رستم ستم برهم ماتم خاتم حاتم اعظم معظم محکم مستحکم عالم اعلم متورم مجسم "
                   "سلم بیستم ماتم حکم خرم اکرم مکرم ادهم خم نم دم سم غم هم کم بم رحم توهم رقم ملزم محترم کم‌کم کمکم پیشقدم مغتنم مبرم لازم".split())
NOUN_ASH = frozenset("آتش عطش حبش غش".split())
NOUN_MAN = re.compile("(ساخت|گفت|پارل|راند|چید|زای|آپارت|دود|ریز|سیستم|درخ|کهک|فش|ف|ن|پر|خرو|اف)(مان|شان)|.*(معلم|مترجم|عالم|حاکم|ظالم|منجم|خادم|متکلم|مجرم|ناظم|مسلم|مهاجم|مزاحم|متهم|محرم|محکوم)ان|.*(قهرمان|المان|پانسمان|مبلمان|ستان|آسمان|نشان|کهکشان|فشان|گفتمان|ساختمان|آپارتمان|پارلمان|چیدمان|زایمان|راندمان)")
I_IS_ACCENTED = frozenset("برتری مشتری کلانتری دفتری کبوتری".split())


NOUN_ESH = re.compile("(آموز|پرور|ورز|افزا|پذیر|دان|کاه|نما|چال|گزار|پرس|پژوه|آرام|ارز|پوش|سنج|نگر|آزما|سفار|گستر|واکن|هما|بار|ویرا|گزین|گرا|نگار|پرداز|پیما|خواه|سرزن|آرا|درخش|کوش|جنب|تاب|شمار|فاح|نواز|خور|"
                      "خوان|پیدا|پا|بین|کشمک|کن|رنج|داع|فرما|آسا|غر|پو|گرما|سرما|رو|روی|چرخ|بخش|جوش|لرز|ریز|سوز|کش|پیچ|جه|ده|بر|خار|مال|نرم|ساز|گرد|آفرین|ستا|نیا|زا|فرسا|آلا|پالا|آمیز|انگیز|ران|تن|چین|گو|گوی|بال|نال|تپ|"
                      "شور|یور|پرست|کرن|پرتن|کم‌?تن|من|توان|تراو|ش|کشم|ارت|ترک|فل|مک|فروک|چاو|مفت|منا|ساز|کاو|خل|وز|خیز|لغز|آویز|گداز|نکوه|آمرز|گوار|پاش|پر|غلت|رام|بند|زاد)(ش|یش)|.*(ایش|کش|پرورش|آموزش|پذیرش|چالش|گزارش|پرسش|ارزش|روش|واکنش|سنجش)")

LAST_ESH = re.compile("(لغز|پرداز|پوش|کن|دان|گزین|آفرین)ش")


@lru_cache(maxsize=1)
def listed() -> frozenset:
    """Names keep their last syllable accented, whatever their ending looks like: تفرش, میثم, سیاوش."""
    from .lexicon import names                                  # not at the top: lexicon needs persian, persian needs this file
    return frozenset(names())


def his(word: str, stem: str) -> bool:
    """noun + ش, "his" or "her": ketAbaS or ketAbeS, but not dAneS (knowledge) or ?AtaS (fire)."""
    if word in listed():
        return False
    plain = re.sub("[\u064b-\u0652\u0670]", "", word)                                    # شِش is six, not "his"
    bare, last = plain.replace("\u200c", ""), plain.split("\u200c")[-1]
    if stem.endswith("eS") and "\u200c" in plain and (len(last) < 3 or last == "شش" or LAST_ESH.fullmatch(last)):
        return False                                                             # پیش‌پردازش, تحت‌پوشش, پنج‌شش
    return (bare.endswith("ش") and len(bare) > 2 and stem[-2:] in ("aS", "eS") and bare not in NOUN_ASH and bare not in ("کشاکش", "پیش", "بیش")
            and not (stem.endswith("eS") and NOUN_ESH.fullmatch(bare)))


def accent(stem: str, word: str) -> int | None:
    """Index in the stem of the accented vowel."""
    vowels = [i for i, c in enumerate(stem) if c in "aAeoiu"]
    if not vowels or stem in UNACCENTED:
        return None
    if len(vowels) == 1:
        return vowels[0]
    if word in listed():
        return vowels[-1]
    if re.match("ن?می\u200c", word):
        return vowels[0]
    bare = word.replace("\u200c", "")

    def before(n):
        """The vowel in front of n unaccented ones."""
        return vowels[max(0, len(vowels) - 1 - n)]

    if word in FIRST:
        return vowels[0]
    if BARE_PAST.fullmatch(bare) or bare == "شدید" and stem.startswith("Sad"):
        return vowels[-1]
    if bare not in NOT_VERBS:
        if stem[:2] in ("na", "ne", "ni") and NEGATIVE.fullmatch(bare) or stem[:2] in ("be", "bo", "bi") and WISH.fullmatch(bare):
            return vowels[0]
        if FINITE.fullmatch(bare) and stem[-1:] in tuple("midaen"):
            return before(1)
    # Pronouns and the copula behind a noun
    if re.search("ها\u200c?ی?(م|ت|ش)$", word) and not bare.endswith("نهایت") and re.search("hA(y|\\?)?[ae][mtS]$", stem):
        return before(1)
    if re.search("ها\u200c?ی?(مان|تان|شان|مون|تون|شون)$", word):
        return before(2 if re.search("[ae](m|t|S)[Au]n$", stem) else 1)
    if re.search("\u200c(ام|ات|اش|اند|ایم|اید)$", word):
        return before(1)
    if re.search("(\u200c|[^\u200c]{2})(مان|تان|شان|مون|تون|شون)$", word) and re.search("e(m|t|S)[Au]n$", stem) and not NOUN_MAN.fullmatch(bare):
        return before(2)
    if his(word, stem) or bare.endswith("م") and stem.endswith("am") and bare not in NOUN_AM and bare != "برایم" or bare == "خودت" or bare.endswith("تت"):
        return before(1)
    if bare.endswith("تری") and stem.endswith("tari") and bare not in I_IS_ACCENTED:
        return before(1)
    return vowels[-1]
