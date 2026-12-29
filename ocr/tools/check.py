"""The browser glue (ocr/py/pf_ocr.py) against Ketab OCR itself, and both against the true text.

  python ocr/tools/check.py <ketab models dir> <images dir>

Needs ketab-ocr installed (pip install ketab-ocr) and onnxruntime. Each image <name>.png/.jpg has its text in <name>.txt.
For every image: the glue's lines must be Ketab's lines, word for word; and the character error rate of the arranged
text against the true text, with all whitespace and the order of lines ignored (letters only).
"""
import asyncio
import json
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

here = Path(__file__).resolve().parent.parent / "py"
import ketab_ocr as original  # noqa: E402  (installed package)
from ketab_ocr.book.lines.boxes import part_overlaps  # noqa: E402
from ketab_ocr.book.lines.detect import line_crop  # noqa: E402
from ketab_ocr.book.models.english import EnglishReader, looks_english  # noqa: E402
from ketab_ocr.book.models.text_lines import TextLineDetector  # noqa: E402

sys.path.insert(0, str(here))
sys.modules.pop("ketab_ocr", None)
for name in [m for m in sys.modules if m.startswith("ketab_ocr.")]:
    sys.modules.pop(name)
import pf_ocr  # noqa: E402  (uses the copy in ocr/py)

models, images = Path(sys.argv[1]), Path(sys.argv[2])
sessions = {"lines": ort.InferenceSession(str(models / "book/lines.onnx")), "reader": ort.InferenceSession(str(models / "models/v10.onnx")),
            "english": ort.InferenceSession(str(models / "book/english.onnx"))}


async def run(name, feeds):
    return sessions[name].run(None, feeds)


meta = sessions["reader"].get_modelmeta().custom_metadata_map
english_meta = sessions["english"].get_modelmeta().custom_metadata_map
engine = pf_ocr.Engine(run, json.loads(meta["alphabet"]), json.loads(english_meta["characters"]), int(meta["line_height"]))

reader = original.KetabOCR(models / "models/v10.onnx")
finder, english = TextLineDetector(models / "book/lines.onnx"), EnglishReader(models / "book/english.onnx")


def reference(pixels):
    """Ketab's own book path for one page (detect._read), without the layout model."""
    boxes = part_overlaps(finder.detect(pixels), pixels)
    crops = [line_crop(pixels, b) for b in boxes]
    reads = reader.recognize(crops, split=False) if crops else []
    texts = []
    for crop, r in zip(crops, reads):
        text = r.text
        if english is not None and looks_english(r.visual):
            t, c = english.read(crop)
            if t and c > r.confidence:
                text = t
        if text:
            texts.append(text)
    return texts


def letters(text):
    return "".join(ch for ch in text if not ch.isspace() and ch != "\u200c")


def cer(got, want):
    a, b = letters(got), letters(want)
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[-1] / max(1, len(b))


bad = 0
for path in sorted(p for p in images.iterdir() if p.suffix in (".png", ".jpg")):
    data = path.read_bytes()
    truth = path.with_suffix(".txt").read_text().strip()
    t = time.perf_counter()
    result = asyncio.run(engine.image(data))
    dt = time.perf_counter() - t
    mine = [l["text"] for l in result["lines"]]
    theirs = reference(pf_ocr.gray_image(data))
    same = mine == theirs
    bad += not same
    score = cer(result["text"].replace("\n", ""), truth.replace("\n", ""))
    print(f"{path.name:12} lines {len(mine):2}  same as Ketab: {same}  CER {score * 100:5.2f}%  {dt:.2f}s")
    if not same or score > 0.02 or "--show" in sys.argv:
        for line in result["text"].split("\n"):
            print("   got :", line)
        for line in truth.split("\n"):
            print("   want:", line)
sys.exit(1 if bad else 0)
