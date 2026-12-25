# LeadScout - Copyright (c) 2026 Suryansh Singh. https://codingsuru.github.io/  See LICENSE.
"""Optional: read text out of images (emails/phones shown as pictures). pip install rapidocr-onnxruntime pillow"""
import io

_eng = None


def available():
    try:
        import rapidocr_onnxruntime  # noqa
        import PIL  # noqa
        return True
    except Exception:
        return False


def text_from_image(data):
    global _eng
    try:
        import numpy as np
        from PIL import Image
        from rapidocr_onnxruntime import RapidOCR
        if _eng is None:
            _eng = RapidOCR()
        img = Image.open(io.BytesIO(data)).convert("RGB")
        if img.width * img.height > 6_000_000:
            return ""
        res, _ = _eng(np.array(img))
        return " ".join(r[1] for r in (res or []))
    except Exception:
        return ""
