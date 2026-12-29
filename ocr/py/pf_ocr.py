"""Text out of an image, in the browser (Persian Formatter, December 2026).

Ketab OCR's page path without its layout model: the line finder (PP-OCRv5 mobile det) finds the lines, Ketab OCR's
reader reads each one, and lines that come out Latin are read again by the English reader, whose text is kept when it
is surer. Every step is Ketab's own code (ketab_ocr/); only the three network calls are awaited here, because in the
browser onnxruntime-web answers asynchronously. ``run(name, feeds)`` is that call: name is "lines", "reader" or
"english", feeds a dict of numpy arrays, and it returns the outputs as a list of numpy arrays.

Without the layout model the reading order is worked out from the boxes alone: blocks parted by a wide empty strip are
columns, read right to left; inside one, rows from top to bottom, the lines of one row from right to left (left to right
when they are all English), and a blank line where the gap between rows is wide.
"""
from __future__ import annotations

import io
import math

import cv2
import numpy as np
from PIL import Image, ImageOps

from ketab_ocr import ocr as K
from ketab_ocr.bidi import logical_from_visual
from ketab_ocr.book.lines.boxes import part_overlaps
from ketab_ocr.book.models import english as E
from ketab_ocr.book.models import text_lines as T

MAX_SIDE = 4000          # a bigger photo is scaled down first: the finder works at 960 anyway
PARAGRAPH_GAP = 1.0      # rows farther apart than this many line heights start a new paragraph
GUTTER = 1.5             # an empty vertical strip this many line heights wide, through a whole block, parts columns
UNSURE = 0.7             # a "line" of at most three letters read with less confidence than this is an icon, not text


def line_crop(gray: np.ndarray, b) -> np.ndarray:
    """ketab_ocr.book.lines.detect.line_crop (that module imports the layout model, so it is copied here unchanged):
    the line with a margin of 0.3 line heights left and right and 0.1 above and below, filled with paper at the edges."""
    height, width = gray.shape
    h = max(4.0, b[3] - b[1])
    want = (round(b[0] - 0.3 * h), round(b[1] - 0.1 * h), round(b[2] + 0.3 * h), round(b[3] + 0.1 * h))
    x0, y0, x1, y1 = max(0, want[0]), max(0, want[1]), min(width, want[2]), min(height, want[3])
    crop = gray[y0:y1, x0:x1]
    pad = (y0 - want[1], want[3] - y1, x0 - want[0], want[2] - x1)
    if crop.size and any(p > 0 for p in pad):
        paper = int(np.percentile(crop, 90))
        crop = cv2.copyMakeBorder(crop, *(max(0, p) for p in pad), cv2.BORDER_CONSTANT, value=paper)
    return crop


class Engine:
    def __init__(self, run, alphabet: list[str], english_characters: list[str], line_height: int = 48):
        self.run = run
        self.alphabet = alphabet
        self.english = ["", *english_characters, " "]          # CTC blank first, space last (PaddleOCR)
        self.line_height = line_height

    # --- the three networks, as Ketab's classes call them ---

    async def find_lines(self, gray: np.ndarray) -> list:
        """TextLineDetector.detect."""
        height, width = gray.shape
        if height >= T.SMALL:
            return await self._find(gray)
        padded = cv2.copyMakeBorder(gray, T.MARGIN, T.MARGIN, T.MARGIN, T.MARGIN, cv2.BORDER_REPLICATE)
        scale = min(T.MAX_ZOOM, T.SMALL / padded.shape[0])
        big = cv2.resize(padded, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1 else padded
        boxes = []
        for b in await self._find(big):
            x0, y0 = max(0.0, b[0] / scale - T.MARGIN), max(0.0, b[1] / scale - T.MARGIN)
            x1, y1 = min(float(width), b[2] / scale - T.MARGIN), min(float(height), b[3] / scale - T.MARGIN)
            if x1 - x0 >= 2 and y1 - y0 >= 2:
                boxes.append((x0, y0, x1, y1))
        return boxes

    async def _find(self, gray):
        settings = T.DBSettings()
        prob = (await self.run("lines", {"x": T.preprocess(gray, settings.long_side)}))[0][0, 0]
        return [T._axis_box(q) for q in T.boxes_from_map(prob, gray.shape[1], gray.shape[0], settings)]

    async def read_lines(self, crops: list[np.ndarray]) -> list[K.Recognition]:
        """KetabOCR.recognize(crops, split=False): each crop is one line."""
        inputs = [K.scale_to_height(K.line_crops(K.to_gray(c), False, None)[0], self.line_height) for c in crops]
        results = [K.Recognition("", "", 0.0)] * len(inputs)
        for batch in K._batches(inputs):
            width = K._round_up(max(inputs[i].shape[1] for i in batch) + K.PAD_RIGHT, 4)
            x = np.zeros((len(batch), 1, self.line_height, width), np.float32)
            for row, i in enumerate(batch):
                x[row, 0, :, : inputs[i].shape[1]] = inputs[i]
            widths = np.array([inputs[i].shape[1] for i in batch], np.int64)
            logprobs, lengths = await self.run("reader", {"image": x, "widths": widths})
            for row, i in enumerate(batch):
                visual, confidences = K.KetabOCR._decode(self, logprobs[row, : int(lengths[row])])
                visual = visual.strip()
                confidence = float(np.mean(confidences)) if confidences else 0.0
                results[i] = K.Recognition(logical_from_visual(visual).strip(), visual, confidence)
        return results

    async def read_english(self, gray: np.ndarray) -> tuple[str, float]:
        """EnglishReader.read."""
        probs = (await self.run("english", {"x": E._preprocess(gray)}))[0][0]
        best, conf = probs.argmax(-1), probs.max(-1)
        keep = np.ones(len(best), bool)
        keep[1:] = best[1:] != best[:-1]
        keep &= best != 0
        text = "".join(self.english[k] for k in best[keep])
        return text.strip(), float(conf[keep].mean()) if keep.any() else 0.0

    # --- a whole image ---

    async def lines(self, pixels: np.ndarray) -> list[dict]:
        """Every line: box, text, which reader's text was kept, and its confidence (detect._read of Ketab's book path)."""
        boxes = part_overlaps(await self.find_lines(pixels), pixels)
        crops = [line_crop(pixels, b) for b in boxes]
        reads = await self.read_lines(crops) if crops else []
        out = []
        for b, crop, r in zip(boxes, crops, reads):
            line = {"box": [float(v) for v in b], "text": r.text, "reader": "ketab", "confidence": r.confidence}
            if E.looks_english(r.visual):
                text, confidence = await self.read_english(crop)
                if text and confidence > r.confidence:
                    line.update(text=text, reader="english", confidence=confidence)
            if line["text"] and not (len(line["text"].replace(" ", "")) <= 3 and line["confidence"] < UNSURE):
                out.append(line)
        return out

    async def image(self, data: bytes) -> dict:
        pixels = gray_image(data)
        found = await self.lines(pixels)
        return {"width": pixels.shape[1], "height": pixels.shape[0], "lines": found, "text": arrange(found)}


def gray_image(data: bytes) -> np.ndarray:
    """Image file bytes -> 2-D uint8, turned upright by its EXIF tag (phone photos) and at most MAX_SIDE pixels."""
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, image)            # transparent screenshots: text on white, not on black
    image = image.convert("L")
    if max(image.size) > MAX_SIDE:
        scale = MAX_SIDE / max(image.size)
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
    return np.asarray(image)


def arrange(lines: list[dict]) -> str:
    """The text in reading order: columns right to left, rows top to bottom, blank lines between paragraphs."""
    if not lines:
        return ""
    heights = sorted(l["box"][3] - l["box"][1] for l in lines)
    unit = heights[len(heights) // 2]
    blocks = [_rows(block, unit) for block in _columns(lines, unit)]
    return "\n\n".join(b for b in blocks if b)


def _columns(lines: list[dict], unit: float) -> list[list[dict]]:
    """Cuts the page at empty vertical strips that run through all of it, then each part at empty horizontal strips,
    and so on (a recursive XY cut); columns come right to left, parts top to bottom."""
    def gaps(spans, low, high, least):
        spans = sorted(spans)
        out, reach = [], spans[0][1]
        for a, b in spans[1:]:
            if a - reach >= least:
                out.append((reach, a))
            reach = max(reach, b)
        return out

    def cut(group, depth=0):
        if len(group) < 2 or depth > 12:
            return [group]
        across = gaps([(l["box"][0], l["box"][2]) for l in group], 0, 0, GUTTER * unit)
        if across:
            edges = [g[1] for g in across]
            parts = [[l for l in group if sum(l["box"][0] >= e for e in edges) == k] for k in range(len(edges) + 1)]
            return [c for part in reversed(parts) if part for c in cut(part, depth + 1)]       # right to left
        down = gaps([(l["box"][1], l["box"][3]) for l in group], 0, 0, 1.5 * unit)
        if down:
            edges = [g[1] for g in down]
            parts = [[l for l in group if sum(l["box"][1] >= e for e in edges) == k] for k in range(len(edges) + 1)]
            if len([p for p in parts if p]) > 1:
                return [c for part in parts if part for c in cut(part, depth + 1)]
        return [group]

    return cut(lines)


def _rows(lines: list[dict], unit: float) -> str:
    """Rows from top to bottom; within a row right to left (left to right if all English); blank lines between
    paragraphs."""
    rows: list[list[dict]] = []
    for line in sorted(lines, key=lambda l: (l["box"][1] + l["box"][3]) / 2):
        b = line["box"]
        for row in rows:
            top, bottom = min(x["box"][1] for x in row), max(x["box"][3] for x in row)
            if min(bottom, b[3]) - max(top, b[1]) >= 0.5 * min(bottom - top, b[3] - b[1]):
                row.append(line)
                break
        else:
            rows.append([line])
    out, previous = [], None
    for row in rows:
        english = all(l["reader"] == "english" for l in row)
        row.sort(key=lambda l: l["box"][0], reverse=not english)
        top = min(l["box"][1] for l in row)
        if previous is not None and top - previous > PARAGRAPH_GAP * unit:
            out.append("")
        out.append("  ".join(l["text"] for l in row))
        previous = max(l["box"][3] for l in row)
    return "\n".join(out)
