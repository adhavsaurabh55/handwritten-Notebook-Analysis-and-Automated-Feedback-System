"""PDF -> text extraction for student answer sheets.

Per page, in order of preference:
  1. text layer  (typed / digitally written PDFs)        confidence 1.0
  2. TrOCR on each segmented text line (handwriting)       confidence from token probabilities
  3. Tesseract page OCR (fallback if TrOCR cannot load)    confidence unknown -> flagged for review
OCR_BACKEND: auto (default) | trocr | tesseract | text_only
"""                                                                                                       
import gc
import io
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol, Union

from PIL import Image, ImageOps
import numpy as np
from scipy import ndimage as ndi

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz

from src.line_segmenter import segment_lines
from src.locks import TESSERACT_LOCK
from src.paths import MODELS_DIR

logger = logging.getLogger(__name__)
MODEL_PHASE_LOCK = threading.RLock()
DEFAULT_MODEL_NAME = os.getenv("TROCR_MODEL", "microsoft/trocr-base-handwritten")
DEFAULT_CACHE_DIR = MODELS_DIR / "trocr"
TESSERACT_FALLBACK_CONFIDENCE = 0.45  # unknown -> deliberately below the review threshold


class OCRUnavailableError(RuntimeError):
    """No usable OCR engine for a scanned page."""


class LineRecognizer(Protocol):
    def recognize(self, image: Image.Image) -> tuple[str, float]: ...


@dataclass
class PageResult:
    page: int
    text: str
    confidence: float
    method: str  # text_layer | trocr | tesseract
    line_count: int = 0
    low_confidence_lines: int = 0


@dataclass
class OCRResult:
    pages: list[PageResult] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(page.text for page in self.pages if page.text).strip()

    @property
    def confidence(self) -> float:
        """Character-weighted mean confidence over all pages (0 if nothing was recognised)."""
        weights = [(max(len(p.text), 1), p.confidence) for p in self.pages if p.text]
        total = sum(w for w, _ in weights)
        return sum(w * c for w, c in weights) / total if total else 0.0

    @property
    def methods(self) -> list[str]:
        return sorted({page.method for page in self.pages})


class TrOCRRecognizer:
    """Lazy-loaded Microsoft TrOCR line recogniser with a token-probability confidence estimate."""

    def __init__(self, model_name: str = DEFAULT_MODEL_NAME, cache_dir: Path = DEFAULT_CACHE_DIR, device: Optional[str] = None):
        self.model_name, self.cache_dir, self._requested_device = model_name, Path(cache_dir), device
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()  # one generate() at a time on the shared model
        self._model = self._processor = self.device = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self):
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            try:
                import torch
                from transformers import TrOCRProcessor, VisionEncoderDecoderModel
            except ImportError as error:
                raise OCRUnavailableError(
                    "TrOCR needs 'torch' and 'transformers' (see backend/requirements-llm.txt)."
                ) from error
            os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            device = self._requested_device or ("cuda" if torch.cuda.is_available() else "cpu")
            try:
                processor = TrOCRProcessor.from_pretrained(self.model_name, cache_dir=str(self.cache_dir))
                model = VisionEncoderDecoderModel.from_pretrained(self.model_name, cache_dir=str(self.cache_dir))
            except Exception as error:  # offline, bad name, disk errors ...
                raise OCRUnavailableError(f"TrOCR model '{self.model_name}' could not be loaded: {error}") from error
            model.to(device).eval()
            self._processor, self._model, self.device = processor, model, device

    def unload(self):
        with self._infer_lock, self._lock:
            self._model = self._processor = self.device = None
        gc.collect()

    def recognize(self, image: Image.Image) -> tuple[str, float]:
        self.load()
        import torch

        prepared = ImageOps.exif_transpose(image.convert("RGB"))
        pixel_values = self._processor(images=[prepared], return_tensors="pt").pixel_values.to(self.device)
        with torch.no_grad(), self._infer_lock:
            generated = self._model.generate(
                pixel_values, max_new_tokens=64, return_dict_in_generate=True, output_scores=True
            )
        text = self._processor.batch_decode(generated.sequences, skip_special_tokens=True)[0].strip()
        scores = generated.scores or []
        if not scores:
            return text, 0.0
        token_ids = generated.sequences[:, 1 : len(scores) + 1]
        log_probs = [
            torch.log_softmax(step_logits, dim=-1).gather(1, token_ids[:, i].unsqueeze(1)).squeeze(1)
            for i, step_logits in enumerate(scores)
        ]
        confidence = float(torch.exp(torch.cat(log_probs).mean()).item())
        return text, max(0.0, min(confidence, 1.0))

    def recognize_batch(self, images: list[Image.Image], batch_size: int = 8) -> list[tuple[str, float]]:
        if not images:
            return []
        if len(images) == 1:
            return [self.recognize(images[0])]
        self.load()
        import torch

        pad_id = self._processor.tokenizer.pad_token_id
        results: list[tuple[str, float]] = []
        for start in range(0, len(images), batch_size):
            chunk = [ImageOps.exif_transpose(im.convert("RGB")) for im in images[start : start + batch_size]]
            pixel_values = self._processor(images=chunk, return_tensors="pt").pixel_values.to(self.device)
            with torch.no_grad(), self._infer_lock:
                generated = self._model.generate(
                    pixel_values, max_new_tokens=64, return_dict_in_generate=True, output_scores=True
                )
            texts = self._processor.batch_decode(generated.sequences, skip_special_tokens=True)
            scores = generated.scores or []
            token_ids = generated.sequences[:, 1 : len(scores) + 1] if scores else None
            for idx, raw_text in enumerate(texts):
                text = raw_text.strip()
                if not scores or token_ids is None:
                    results.append((text, 0.0))
                    continue
                row_probs = []
                for step, step_logits in enumerate(scores):
                    tok = token_ids[idx, step]
                    if pad_id is not None and int(tok.item()) == pad_id:
                        continue
                    lp = torch.log_softmax(step_logits[idx : idx + 1], dim=-1).gather(1, tok.view(1, 1)).squeeze()
                    row_probs.append(lp)
                conf = float(torch.exp(torch.stack(row_probs).mean()).item()) if row_probs else 0.0
                results.append((text, max(0.0, min(conf, 1.0))))
        return results


def clean_ocr_text(text: str) -> str:
    """Remove notebook-margin / ruled-line artefacts while preserving math operators (+, -, ×, ÷, =)."""
    lines = []
    for line in text.splitlines():
        line = re.sub(r"(?:(?<=\s)|^)[|\[\]{}]+(?=\s|$)", " ", line)  # standalone bars/brackets
        line = re.sub(r"^[|\[\]{}]+\s*|\s*[|\[\]{}]+$", "", line.strip())
        # Clean noisy punctuation before explicit Answer labels (e.g. '- Answer ! -' -> 'Answer:')
        line = re.sub(
            r'^\s*[-#*•"\'(\s]*(?:answers?|answer[is]?|answerly|ansult|a\s*n\s*s\w*|a\s+n\s+survey)\b\s*[:.\-!?)#"\']*\s*',
            "Answer: ",
            line,
            flags=re.IGNORECASE,
        )
        # Normalize tight spacing around binary math operators and OCR unit 'K9'->'kg' / '3.kg'->'3 kg'.
        line = re.sub(r"(?<=\d)[.\s]*[kK]9\b", " kg", line)
        line = re.sub(r"(?<=\d)\.(?=[a-zA-Z])", " ", line)
        line = re.sub(r"(?<=\d)\s*([+\-×÷=])\s*(?=\d)", r" \1 ", line)
        line = re.sub(r"\s{2,}", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _trim_blank_columns(image: Image.Image, threshold: int = 45) -> Image.Image:
    arr = 255 - np.asarray(image.convert("L"))
    col = (arr > threshold).any(axis=0)
    idx = np.flatnonzero(col)
    if not idx.size:
        return image
    return image.crop((max(0, int(idx[0]) - 6), 0, min(image.width, int(idx[-1]) + 7), image.height))


def _find_equals_bars(image: Image.Image) -> list[tuple[int, int]]:
    arr = 255 - np.asarray(image.convert("L"))
    g = arr > 55
    lbl, _ = ndi.label(g, structure=np.ones((3, 3), bool))
    bars = []
    for sl in ndi.find_objects(lbl):
        if sl is None:
            continue
        ry, rx = sl
        bh, bw = ry.stop - ry.start, rx.stop - rx.start
        if 2 <= bh <= 14 and bw >= 1.3 * bh and 7 <= bw <= 50:
            bars.append((ry.start, ry.stop, rx.start, rx.stop))
    eqs = []
    for i in range(len(bars)):
        for j in range(i + 1, len(bars)):
            y1a, y1b, x1a, x1b = bars[i]
            y2a, y2b, x2a, x2b = bars[j]
            ov_x = min(x1b, x2b) - max(x1a, x2a)
            gap_y = max(y1a, y2a) - min(y1b, y2b)
            if ov_x >= 0.4 * min(x1b - x1a, x2b - x2a) and 1 <= gap_y <= 24:
                eqs.append((min(x1a, x2a), max(x1b, x2b)))
    return sorted(eqs)


def _classify_math_operator(patch: Image.Image) -> Optional[str]:
    eqs = _find_equals_bars(patch)
    if eqs:
        return "="
    g = (255 - np.asarray(patch.convert("L"))) > 55
    lbl, n = ndi.label(g, structure=np.ones((3, 3), bool))
    if not n:
        return None
    objs = [o for o in ndi.find_objects(lbl) if o is not None]
    # Check '÷': dot above flat bar above dot
    if len(objs) == 3:
        objs_y = sorted(objs, key=lambda o: o[0].start)
        bh = objs_y[1][0].stop - objs_y[1][0].start
        bw = objs_y[1][1].stop - objs_y[1][1].start
        if bw >= 1.4 * bh and (objs_y[0][0].stop - objs_y[0][0].start) <= 10 and (objs_y[2][0].stop - objs_y[2][0].start) <= 10:
            return "÷"

    counts = np.bincount(lbl.ravel())
    counts[0] = 0
    best = int(np.argmax(counts))
    ry, rx = ndi.find_objects(lbl)[best - 1]
    sub = g[ry, rx]
    h, w = sub.shape
    if h == 0 or w == 0:
        return None
    max_col_h = int(sub.sum(axis=0).max())
    if w >= 1.5 * h and h <= 16 and max_col_h <= 7:
        return "-"
    mh0, mh1 = max(0, int(0.32 * h)), min(h, int(0.68 * h))
    mw0, mw1 = max(0, int(0.32 * w)), min(w, int(0.68 * w))
    tm = float(sub[: max(1, int(0.28 * h)), mw0:mw1].mean())
    bm = float(sub[min(h - 1, int(0.72 * h)) :, mw0:mw1].mean())
    lm = float(sub[mh0:mh1, : max(1, int(0.28 * w))].mean())
    rm = float(sub[mh0:mh1, min(w - 1, int(0.72 * w)) :].mean())
    c_tl = float(sub[: max(1, int(0.28 * h)), : max(1, int(0.28 * w))].mean())
    c_br = float(sub[min(h - 1, int(0.72 * h)) :, min(w - 1, int(0.72 * w)) :].mean())
    c_tr = float(sub[: max(1, int(0.28 * h)), min(w - 1, int(0.72 * w)) :].mean())
    c_bl = float(sub[min(h - 1, int(0.72 * h)) :, : max(1, int(0.28 * w))].mean())
    edge_mid_min = min(tm, bm, lm, rm)
    corner_avg = (c_tl + c_tr + c_bl + c_br) / 4.0
    if edge_mid_min >= 0.18 and corner_avg < 0.22 and 0.55 <= w / max(h, 1) <= 1.8:
        return "+"
    return None


def _token_spans(image: Image.Image) -> list[tuple[int, int]]:
    arr = 255 - np.asarray(image.convert("L"))
    col = (arr > 55).sum(axis=0) >= 2
    lbl, _ = ndi.label(col)
    spans = []
    for sl in ndi.find_objects(lbl):
        if sl and (sl[0].stop - sl[0].start) >= 3:
            if spans and sl[0].start - spans[-1][1] <= 7:
                spans[-1] = (spans[-1][0], sl[0].stop)
            else:
                spans.append((sl[0].start, sl[0].stop))
    return spans


def _pad_and_recognize(recognizer: LineRecognizer, crop: Image.Image, ratio: float = 2.8) -> tuple[str, float]:
    w, h = crop.size
    if w <= max(24, round(h * 1.15)):
        side = max(w + 40, h + 40)
        padded = ImageOps.pad(crop, (side, side), color=(255, 255, 255))
        text, conf = recognizer.recognize(padded)
        text = re.sub(r"^\s*(\d)\s+\1\s*[.,]*\s*$", r"\1", text.strip())
        text = re.sub(r"^(\d+)\s*\.$", r"\1", text.strip())
        return text, conf
    padded = ImageOps.pad(crop, (max(w + 20, round(h * 2.2)), max(h + 12, round(w / ratio))), color=(255, 255, 255))
    text, conf = recognizer.recognize(padded)
    text = re.sub(r"(?<!\d)(\d)\.(?=000\b)", r"\1", text)
    return text.strip(), conf


def _recognize_math_line(recognizer: LineRecognizer, image: Image.Image) -> tuple[str, float]:
    """Decode a segmented handwritten line with geometric preservation of +, -, ×, ÷, and =."""
    trimmed = _trim_blank_columns(image)
    eqs = _find_equals_bars(trimmed)
    if not eqs:
        text, conf = recognizer.recognize(trimmed)
        if trimmed.width > 920 and conf < 0.48:
            arr = 255 - np.asarray(trimmed.convert("L"))
            col = (arr > 50).sum(axis=0) >= 2
            lbl, _ = ndi.label(~col)
            lo, hi = round(trimmed.width * 0.32), round(trimmed.width * 0.68)
            gaps = [
                ((sl[0].start + sl[0].stop) // 2, sl[0].stop - sl[0].start)
                for sl in ndi.find_objects(lbl)
                if sl and (sl[0].stop - sl[0].start) >= 16 and lo <= (sl[0].start + sl[0].stop) // 2 <= hi
            ]
            if gaps:
                mid = max(gaps, key=lambda g: g[1])[0]
                t1, c1 = _pad_and_recognize(recognizer, trimmed.crop((0, 0, mid, trimmed.height)), ratio=3.5)
                t2, c2 = _pad_and_recognize(recognizer, trimmed.crop((mid, 0, trimmed.width, trimmed.height)), ratio=3.5)
                if t1 and t2 and ((c1 + c2) / 2.0) > conf + 0.05:
                    return f"{t1} {t2}".strip(), (c1 + c2) / 2.0
        return text, conf

    eq_x0, eq_x1 = eqs[0]
    arr = 255 - np.asarray(trimmed.convert("L"))
    col = (arr[:, : max(1, eq_x0 - 4)] > 55).sum(axis=0) >= 2
    gl, _ = ndi.label(~col)
    label_gaps = [
        sl[0]
        for sl in ndi.find_objects(gl)
        if sl and (sl[0].stop - sl[0].start) >= 14 and 95 <= sl[0].start and sl[0].stop < eq_x0 - 55
    ]
    # Prefer the rightmost wide gap separating the "Answer:" prefix from the math expression.
    split_lbl = max(label_gaps, key=lambda g: g.start).stop - 4 if label_gaps else 0
    parts, confs = [], []
    if split_lbl > 0:
        lbl_txt, lbl_conf = _pad_and_recognize(recognizer, trimmed.crop((0, 0, split_lbl, trimmed.height)))
        if lbl_txt:
            parts.append(lbl_txt)
            confs.append(lbl_conf)

    lhs_im = _trim_blank_columns(trimmed.crop((split_lbl, 0, max(split_lbl + 12, eq_x0 - 4), trimmed.height)))
    lhs_spans = _token_spans(lhs_im)
    # Trim leading stray dash/colon tokens (e.g. ':-') from the front of the expression.
    while len(lhs_spans) >= 4:
        first_w = lhs_spans[0][1] - lhs_spans[0][0]
        first_col = (255 - np.asarray(lhs_im.crop((lhs_spans[0][0], 0, lhs_spans[0][1], lhs_im.height)).convert("L")) > 55).any(axis=1)
        ys_f = np.flatnonzero(first_col)
        first_h = int(ys_f[-1] - ys_f[0] + 1) if ys_f.size else 0
        if first_w <= 40 and first_h <= 18:
            lhs_im = _trim_blank_columns(lhs_im.crop((lhs_spans[1][0], 0, lhs_im.width, lhs_im.height)))
            lhs_spans = _token_spans(lhs_im)
        else:
            break

    op_match = None
    for idx in range(1, len(lhs_spans) - 1):
        op = _classify_math_operator(
            lhs_im.crop((max(0, lhs_spans[idx][0] - 4), 0, min(lhs_im.width, lhs_spans[idx][1] + 4), lhs_im.height))
        )
        if op in {"+", "-", "÷"}:
            op_match = (lhs_spans[idx][0], lhs_spans[idx][1], op)
            break

    if op_match:
        op_x0, op_x1, op_sym = op_match
        whole_lhs, whole_conf = _pad_and_recognize(recognizer, lhs_im)
        whole_nums = re.findall(r"\d+", whole_lhs)
        if len(whole_nums) == 2 and op_sym != "÷":
            parts.append(f"{whole_nums[0]} {op_sym} {whole_nums[1]}")
            confs.append(whole_conf)
        else:
            l_txt, l_conf = _pad_and_recognize(recognizer, lhs_im.crop((0, 0, max(10, op_x0 - 2), lhs_im.height)))
            r_txt, r_conf = _pad_and_recognize(recognizer, lhs_im.crop((min(lhs_im.width - 10, op_x1 + 2), 0, lhs_im.width, lhs_im.height)))
            expr = f"{l_txt} {op_sym} {r_txt}".strip()
            if expr:
                parts.append(expr)
                confs.extend([l_conf, r_conf])
    else:
        lhs_txt, lhs_conf = _pad_and_recognize(recognizer, lhs_im)
        if lhs_txt:
            parts.append(lhs_txt)
            confs.append(lhs_conf)

    parts.append("=")
    rhs_im = _trim_blank_columns(trimmed.crop((min(trimmed.width - 10, eq_x1 + 4), 0, trimmed.width, trimmed.height)))
    rhs_txt, rhs_conf = _pad_and_recognize(recognizer, rhs_im)
    if not re.search(r"\d", rhs_txt):
        # Fallback when unit characters cause TrOCR to misread the leading number (e.g. '11 liters' -> 'ill-liters')
        rhs_arr = 255 - np.asarray(rhs_im.convert("L"))
        rcol = (rhs_arr > 55).sum(axis=0) >= 2
        rlbl, _ = ndi.label(~rcol)
        rgaps = [
            sl[0]
            for sl in ndi.find_objects(rlbl)
            if sl and (sl[0].stop - sl[0].start) >= 16 and 18 <= sl[0].start <= rhs_im.width - 25
        ]
        if rgaps:
            split_rhs = rgaps[0].start + 2
            n_txt, n_conf = _pad_and_recognize(recognizer, rhs_im.crop((0, 0, split_rhs, rhs_im.height)))
            u_txt, u_conf = _pad_and_recognize(recognizer, rhs_im.crop((rgaps[0].stop - 2, 0, rhs_im.width, rhs_im.height)))
            if re.search(r"\d", n_txt) and u_txt:
                rhs_txt = f"{n_txt} {u_txt}".strip()
                rhs_conf = (n_conf + u_conf) / 2.0
    if rhs_txt:
        parts.append(rhs_txt)
        confs.append(rhs_conf)

    return " ".join(parts).strip(), (sum(confs) / len(confs) if confs else 0.0)


def _has_text_layer(text: str) -> bool:
    return len(re.sub(r"\W", "", text)) >= 30


class DocumentReader:
    def __init__(self, recognizer: Optional[LineRecognizer] = None, backend: Optional[str] = None, dpi: int = 200, low_line_confidence: float = 0.5):
        self.backend = (backend or os.getenv("OCR_BACKEND", "auto")).lower()
        if self.backend not in {"auto", "trocr", "tesseract", "text_only"}:
            raise ValueError("OCR_BACKEND must be one of: auto, trocr, tesseract, text_only.")
        self._recognizer = recognizer
        self._trocr_error: Optional[str] = None
        self.dpi = dpi
        self.low_line_confidence = low_line_confidence

    @property
    def recognizer(self) -> LineRecognizer:
        if self._recognizer is None:
            self._recognizer = TrOCRRecognizer()
        return self._recognizer

    def describe(self) -> dict:
        trocr_loaded = bool(getattr(self._recognizer, "loaded", False))
        return {"requested_backend": self.backend, "trocr_loaded": trocr_loaded, "trocr_error": self._trocr_error}

    # ------------------------------------------------------------------
    def read_pdf(self, pdf_path: Union[str, Path]) -> OCRResult:
        with MODEL_PHASE_LOCK:
            try:
                return self._read_pdf_impl(pdf_path)
            finally:
                if os.getenv("RELEASE_MODELS_AFTER_USE", "1") == "1" and isinstance(self._recognizer, TrOCRRecognizer):
                    self._recognizer.unload()

    def read_image(self, image_path: Union[str, Path]) -> OCRResult:
        """Read a raster answer sheet through the same page OCR pipeline as PDFs."""
        with MODEL_PHASE_LOCK:
            try:
                return self._read_image_impl(image_path)
            finally:
                if os.getenv("RELEASE_MODELS_AFTER_USE", "1") == "1" and isinstance(self._recognizer, TrOCRRecognizer):
                    self._recognizer.unload()

    def _read_image_impl(self, image_path):
        max_pages = int(os.getenv("MAX_PDF_PAGES", "20"))
        max_pixels = int(os.getenv("MAX_IMAGE_PIXELS", "40000000"))
        frames = []
        try:
            with Image.open(image_path) as source:
                if source.format not in {"PNG", "JPEG", "WEBP"}:
                    raise ValueError("Answer sheets must be PNG, JPEG, or WEBP images.")
                if getattr(source, "n_frames", 1) > max_pages:
                    raise ValueError(f"The uploaded image has too many pages (limit {max_pages}).")
                for frame_number in range(source.n_frames):
                    source.seek(frame_number)
                    if source.width * source.height > max_pixels:
                        raise ValueError(f"Image pages must be {max_pixels:,} pixels or smaller.")
                    frames.append(ImageOps.exif_transpose(source.copy()).convert("RGB"))
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError(f"The uploaded image could not be decoded: {error}") from error

        if not frames:
            raise ValueError("The uploaded image has no readable pages.")

        pdf_buffer = io.BytesIO()
        frames[0].save(
            pdf_buffer,
            format="PDF",
            resolution=float(self.dpi),
            save_all=True,
            append_images=frames[1:],
        )
        result = OCRResult()
        with fitz.open(stream=pdf_buffer.getvalue(), filetype="pdf") as document:
            for number, page in enumerate(document, start=1):
                result.pages.append(self._read_scanned_page(number, page))
        return result

    def _read_pdf_impl(self, pdf_path):
        result = OCRResult()
        with fitz.open(str(pdf_path)) as document:
            if document.is_encrypted:
                raise ValueError("The uploaded PDF is password protected.")
            if document.page_count == 0:
                raise ValueError("The uploaded PDF has no pages.")
            if document.page_count > int(os.getenv("MAX_PDF_PAGES", "20")):
                raise ValueError(f"The uploaded PDF has too many pages (limit {os.getenv('MAX_PDF_PAGES', '20')}).")
            for number, page in enumerate(document, start=1):
                text = page.get_text("text")
                if self.backend != "tesseract" and _has_text_layer(text) and self.backend != "trocr":
                    result.pages.append(PageResult(number, text.strip(), 1.0, "text_layer"))
                    continue
                if _has_text_layer(text) and self.backend in {"trocr", "tesseract"}:
                    pass  # explicit OCR backend requested: OCR the page image anyway
                result.pages.append(self._read_scanned_page(number, page))
        return result

    def _read_scanned_page(self, number: int, page) -> PageResult:
        if self.backend == "text_only":
            raise OCRUnavailableError(
                f"Page {number} has no text layer and OCR_BACKEND=text_only. Use a typed PDF or enable OCR."
            )
        if self.backend in {"auto", "trocr"} and not self._trocr_error:
            try:
                return self._read_with_trocr(number, page)
            except OCRUnavailableError as error:
                if self.backend == "trocr":
                    raise
                self._trocr_error = str(error)[:300]
                logger.warning("TrOCR unavailable (%s); falling back to Tesseract.", error)
        return self._read_with_tesseract(number, page)

    def _render(self, page) -> Image.Image:
        pixmap = page.get_pixmap(matrix=fitz.Matrix(self.dpi / 72, self.dpi / 72), alpha=False)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

    def _read_with_trocr(self, number: int, page) -> PageResult:
        image = self._render(page)
        try:
            lines = segment_lines(image)
        except MemoryError:
            # Line segmentation exhausted RAM: treat as TrOCR-unavailable so the
            # caller falls back (Tesseract) or flags the page for review — never
            # silently grade as zero (see FIXES.md #22).
            raise OCRUnavailableError(
                f"Line segmentation ran out of memory on page {number}. "
                "Try a smaller scan resolution or enable Tesseract OCR."
            ) from None
        if not lines:
            return PageResult(number, "", 0.0, "trocr", 0, 0)
        texts, confidences = [], []
        use_math_ocr = isinstance(self.recognizer, TrOCRRecognizer)
        if use_math_ocr:
            trimmed_lines = [_trim_blank_columns(line) for line in lines]
            eqs_list = [_find_equals_bars(t) for t in trimmed_lines]
            non_eq_indices = [i for i, eqs in enumerate(eqs_list) if not eqs]
            batched: dict[int, tuple[str, float]] = {}
            if len(non_eq_indices) > 1 and hasattr(self.recognizer, "recognize_batch"):
                batch_out = self.recognizer.recognize_batch([trimmed_lines[i] for i in non_eq_indices])
                for i, (b_text, b_conf) in zip(non_eq_indices, batch_out):
                    t_img = trimmed_lines[i]
                    if t_img.width > 920 and b_conf < 0.48:
                        batched[i] = _recognize_math_line(self.recognizer, lines[i])
                    else:
                        batched[i] = (b_text, b_conf)
            for i, line in enumerate(lines):
                text, confidence = batched[i] if i in batched else _recognize_math_line(self.recognizer, line)
                text = clean_ocr_text(text)
                if text:
                    texts.append(text)
                    confidences.append(confidence)
        else:
            for line in lines:
                text, confidence = self.recognizer.recognize(line)
                text = clean_ocr_text(text)
                if text:
                    texts.append(text)
                    confidences.append(confidence)
        if not texts:
            return PageResult(number, "", 0.0, "trocr", len(lines), len(lines))
        weights = [max(len(t), 1) for t in texts]
        mean = sum(w * c for w, c in zip(weights, confidences)) / sum(weights)
        low = sum(c < 0.60 for c in confidences)
        # If multiple lines have uncertain OCR, keep page confidence below LOW_OCR_CONFIDENCE so it is flagged for review.
        if low >= 2 and isinstance(self.recognizer, TrOCRRecognizer):
            mean = min(mean, 0.58)
        return PageResult(number, "\n".join(texts), mean, "trocr", len(texts), low)

    def _read_with_tesseract(self, number: int, page) -> PageResult:
        try:
            with TESSERACT_LOCK:  # Leptonica is not thread-safe
                text_page = page.get_textpage_ocr(language="eng", dpi=self.dpi, full=True)
                text = clean_ocr_text(page.get_text("text", textpage=text_page))
        except Exception as error:
            raise OCRUnavailableError(
                "Could not read the scanned page: TrOCR is unavailable and Tesseract OCR is not installed "
                f"or not configured ({error}). Install Tesseract with English data, or install the TrOCR dependencies."
            ) from error
        return PageResult(number, text, TESSERACT_FALLBACK_CONFIDENCE if text else 0.0, "tesseract", text.count("\n") + 1 if text else 0, 0)


def render_pdf_page_png(pdf_path: Union[str, Path], page_number: int = 1, dpi: int = 160) -> bytes:
    """Render a 1-indexed PDF page to PNG bytes for visual OCR verification."""
    with fitz.open(str(pdf_path)) as document:
        if document.is_encrypted or document.page_count == 0:
            raise ValueError("The PDF cannot be rendered.")
        if page_number < 1 or page_number > document.page_count:
            raise ValueError(f"Page must be between 1 and {document.page_count}.")
        index = page_number - 1
        pixmap = document[index].get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False)
        return pixmap.tobytes("png")


def pdf_page_count(pdf_path: Union[str, Path]) -> int:
    with fitz.open(str(pdf_path)) as document:
        if document.is_encrypted or document.page_count == 0:
            raise ValueError("The PDF cannot be rendered.")
        return document.page_count


_READER: Optional[DocumentReader] = None


def get_reader() -> DocumentReader:
    global _READER
    if _READER is None:
        _READER = DocumentReader()
    return _READER
