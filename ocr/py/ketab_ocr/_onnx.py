"""Persian Formatter, December 2026: in the browser the networks run in onnxruntime-web, called from pf_ocr.py."""


def session(model_path, threads=None):
    raise RuntimeError("no onnxruntime in the browser: pf_ocr.py runs the models")
