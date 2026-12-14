"""PDF -> text extraction for student answer sheets.

Per page, in order of preference:
  1. text layer  (typed / digitally written PDFs)        confidence 1.0
  2. TrOCR on each segmented text line (handwriting)       confidence from token probabilities
  3. Tesseract page OCR (fallback if TrOCR cannot load)    confidence unknown -> flagged for review
OCR_BACKEND: auto (default) | trocr | tesseract | text_only
"""
import gc
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol, Union

from PIL import Image, ImageOps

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
                pixel_values, max_new_tokens=96, return_dict_in_generate=True, output_scores=True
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


def clean_ocr_text(text: str) -> str:
    """Remove notebook-margin / ruled-line artefacts that OCR engines read as '|', '[' or ']'."""
    lines = []
    for line in text.splitlines():
        line = re.sub(r"(?:(?<=\s)|^)[|\[\]{}]+(?=\s|$)", " ", line)  # standalone bars/brackets
        line = re.sub(r"^[|\[\]{}]+\s*|\s*[|\[\]{}]+$", "", line.strip())
        line = re.sub(r"\s{2,}", " ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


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
        lines = segment_lines(image)
        if not lines:
            return PageResult(number, "", 0.0, "trocr", 0, 0)
        texts, confidences = [], []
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
        low = sum(c < self.low_line_confidence for c in confidences)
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


_READER: Optional[DocumentReader] = None


def get_reader() -> DocumentReader:
    global _READER
    if _READER is None:
        _READER = DocumentReader()
    return _READER
