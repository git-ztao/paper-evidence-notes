"""Optional offline fallback for empty or broken native PDF text pages."""
import re

from pdfread import Run


def is_weak(runs):
    value = "".join(r.text for r in runs)
    visible = re.sub(r"\s+", "", value)
    return not visible or visible.count("\ufffd") >= max(2, len(visible) // 5)


def recover(path, doc, lang=None, tessdata=None, max_ocr=12):
    candidates = [p for p in doc.pages if is_weak(p.runs)]
    if not candidates:
        return {}
    try:
        import pymupdf as fitz
    except ImportError:
        return {p.index: {"mode": "native", "reason": "optional PyMuPDF unavailable"} for p in candidates}
    methods = {}
    ocr_attempts = 0
    try:
        with fitz.open(path) as pdf:
            if pdf.needs_pass and not pdf.authenticate(""):
                return methods
            for info in candidates:
                if not 1 <= info.index <= len(pdf):
                    continue
                page = pdf[info.index - 1]
                method, reason = "alternate_text_layer", ""
                try:
                    text = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
                    native_chars = sum(len(s["text"].strip()) for b in text["blocks"] for l in b.get("lines", []) for s in l["spans"])
                    use_ocr = bool(lang and native_chars < 12 and page.get_image_info() and ocr_attempts < max_ocr)
                    if use_ocr:
                        ocr_attempts += 1
                        method = "ocr"
                        tp = page.get_textpage_ocr(language=lang, dpi=200, full=True, tessdata=tessdata)
                        text = page.get_text("dict", textpage=tp)
                    elif lang and native_chars < 12 and page.get_image_info() and ocr_attempts >= max_ocr:
                        reason = "OCR page limit reached"
                    runs = []
                    for block in text["blocks"]:
                        for line in block.get("lines", []):
                            for span in line["spans"]:
                                if not span["text"].strip():
                                    continue
                                box = fitz.Rect(span["bbox"]) * page.rotation_matrix
                                pos = fitz.Point(span["origin"]) * page.rotation_matrix
                                if box.width <= 0.0:
                                    continue
                                runs.append(Run(box.x0, page.rect.height - pos.y,
                                                box.x1, span["size"], span["text"], span["font"]))
                    if runs and not is_weak(runs):
                        info.runs = runs
                        info.width, info.height = page.rect.width, page.rect.height
                        info.rules = []
                        methods[info.index] = {"mode": method, "engine": fitz.VersionBind,
                                               **({"language": lang, "dpi": 200, "needs_visual_review": True} if use_ocr else {})}
                    elif reason or use_ocr:
                        methods[info.index] = {"mode": "native", "reason": reason or "OCR yielded no usable text"}
                except (ValueError, RuntimeError, OSError) as exc:
                    methods[info.index] = {"mode": "native", "reason": f"{method} unavailable: {type(exc).__name__}"}
    except (ValueError, RuntimeError, OSError):
        pass
    return methods
