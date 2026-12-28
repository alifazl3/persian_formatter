# خواندن متن با صدا (هزاردستان در مرورگر)

دکمهٔ «خواندن» بالای خروجی، متن را با صدای فارسی [هزاردستان](https://alifazl3.github.io/hezardastan/) می‌خواند. همهٔ کار روی دستگاه خود کاربر انجام می‌شود: Python هزاردستان در [Pyodide](https://pyodide.org/) (نسخهٔ 0.28.3، از jsDelivr) و درون یک Web Worker (`tts-worker.js`) اجرا می‌شود و متن به هیچ سروری فرستاده نمی‌شود.

- `py/hezar` و `py/vendor/tiny_voca`: کد هزاردستان از Release آن. پردازش متن (عدد، کلمهٔ انگلیسی، کسرهٔ اضافه، تلفظ) دست‌نخورده است. فقط پنج فایلی که PyTorch لازم داشتند (`t5.py`، `ezafe.py`، `pace.py`، `intonation.py`، `voice.py`) و `model.py` با numpy بازنویسی شده‌اند. ضرب ماتریس‌ها با OpenBLAS (از scipy) انجام می‌شود. `web.py` متن را تکه‌تکه می‌سازد تا پخش بی‌درنگ شروع شود.
- `py/weights`: وزن‌ها، ساخته‌شده با `tools/convert.py` از Release. دو شبکهٔ متن float16 هستند و صدا float32 (روی هم حدود ۴۰ مگابایت). بار اول دانلود می‌شوند و service worker آن‌ها را در کش جدای `pf-voice-v1` نگه می‌دارد که با انتشار نسخهٔ تازه پاک نمی‌شود.
- `py/manifest.json`: فهرست فایل‌ها با hash محتوا، ساخته‌شده با `python3 tts/tools/manifest.py`. تست `server/test/tts.test.ts` اگر کهنه باشد رد می‌شود.

## بررسی در برابر نسخهٔ اصلی

```
PYTHONPATH=<release>:<release>/vendor python tts/tools/reference.py ref.npz   # با PyTorch، روی tools/corpus.txt
OPENBLAS_NUM_THREADS=1 python tts/tools/check.py ref.npz --torch-noise         # همان تلفظ، همان آواها، همان موج
```

روی ۲۵ جملهٔ `tools/corpus.txt` تلفظ و آواها یکسان‌اند و بیشترین اختلاف موج ۰٫۰۰۰۸ است (با نویز تنفس از همان مولد تصادفی torch). در مرورگر نویز تنفس از مولد numpy می‌آید و فقط از نظر آماری یکی است.

## مجوز

برنامه و صدا، طبق `NOTICE-hezardastan.txt`، فقط برای کار شخصی و پژوهشی است. صدا ساختگی است و از ضبط‌های یک گویندهٔ واقعی (ManaTTS، CC0) یاد گرفته شده؛ به نام هیچ آدم واقعی‌ای پخش نشود. این تذکر زیر پخش‌کننده هم نشان داده می‌شود. tiny-voca با Apache 2.0 (`py/vendor/tiny_voca/LICENSE`) و persian-g2p-tiny با MIT (`licenses/`) است.
