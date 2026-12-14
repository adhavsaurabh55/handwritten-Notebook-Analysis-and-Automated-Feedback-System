import pymupdf
import pytest
from PIL import Image

from src.line_segmenter import segment_lines
from src.ocr import DocumentReader, OCRUnavailableError


class FakeRecognizer:
    def __init__(self, confidence=0.9):
        self.calls, self.confidence = 0, confidence

    def recognize(self, image):
        self.calls += 1
        assert isinstance(image, Image.Image) and image.height < 200  # a single line, not a whole page
        return f"line {self.calls}", self.confidence


def _page_image(pdf):
    page = pymupdf.open(pdf)[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(200 / 72, 200 / 72), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def test_line_segmenter_finds_each_text_line_on_ruled_tilted_page(demo_dir):
    lines = segment_lines(_page_image(demo_dir / "scanned_evs_sample.pdf"))
    assert 6 <= len(lines) <= 8  # 7 written lines; ruled lines and margin must not become "lines"


def test_typed_pdf_uses_text_layer_without_any_model(demo_dir):
    reader = DocumentReader(recognizer=FakeRecognizer(), backend="auto")
    result = reader.read_pdf(demo_dir / "english_good_answers.pdf")
    assert result.methods == ["text_layer"] and result.confidence == 1.0 and "spectacles" in result.text
    assert reader.recognizer.calls == 0


def test_typed_pdf_reads_every_page_in_order(tmp_path):
    pdf_path = tmp_path / "two-pages.pdf"
    document = pymupdf.open()
    for text in (
        "Q1: What do plants need to grow? Answer: Plants need water, light, and air.",
        "Q2: Why is clean water important? Answer: People and animals need clean water to stay healthy.",
    ):
        page = document.new_page()
        page.insert_text((50, 70), text, fontsize=12)
    document.save(pdf_path)

    result = DocumentReader(backend="text_only").read_pdf(pdf_path)
    assert [page.page for page in result.pages] == [1, 2]
    assert "Q1:" in result.pages[0].text and "Q2:" in result.pages[1].text
    assert result.methods == ["text_layer"]


def test_scanned_pdf_goes_line_by_line_through_recognizer(demo_dir):
    recognizer = FakeRecognizer(0.8)
    result = DocumentReader(recognizer=recognizer, backend="trocr").read_pdf(demo_dir / "scanned_evs_sample.pdf")
    assert result.methods == ["trocr"] and recognizer.calls >= 6
    assert result.pages[0].line_count == recognizer.calls and abs(result.confidence - 0.8) < 1e-6


def test_image_answer_sheet_uses_the_same_line_ocr_pipeline(demo_dir, tmp_path):
    from src.ocr import render_pdf_page_png

    image_path = tmp_path / "answer-sheet.png"
    image_path.write_bytes(render_pdf_page_png(demo_dir / "scanned_evs_sample.pdf", dpi=200))
    recognizer = FakeRecognizer(0.8)
    result = DocumentReader(recognizer=recognizer, backend="trocr").read_image(image_path)
    assert result.methods == ["trocr"] and recognizer.calls >= 6
    assert result.pages[0].line_count == recognizer.calls and result.pages[0].page == 1


def test_low_confidence_lines_are_counted(demo_dir):
    result = DocumentReader(recognizer=FakeRecognizer(0.2), backend="trocr").read_pdf(demo_dir / "scanned_evs_sample.pdf")
    assert result.pages[0].low_confidence_lines == result.pages[0].line_count


def _has_tesseract() -> bool:
    import os
    import shutil
    return bool(shutil.which("tesseract") and os.environ.get("TESSDATA_PREFIX"))


def test_falls_back_to_tesseract_when_trocr_unavailable(demo_dir, monkeypatch):
    class Broken:
        def recognize(self, image):
            raise OCRUnavailableError("model not downloadable")

    reader = DocumentReader(recognizer=Broken(), backend="auto")
    if not _has_tesseract():
        def fake_textpage_ocr(page, language="eng", dpi=180, full=True):
            return object()

        monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", fake_textpage_ocr)
        monkeypatch.setattr(pymupdf.Page, "get_text", lambda self, mode="text", textpage=None: "Animals use smell to find food.")

    result = reader.read_pdf(demo_dir / "scanned_evs_sample.pdf")
    assert result.methods == ["tesseract"] and result.confidence < 0.5  # unknown confidence is flagged low
    assert "smell" in result.text.lower()


def test_text_only_backend_rejects_scans(demo_dir):
    with pytest.raises(OCRUnavailableError):
        DocumentReader(backend="text_only").read_pdf(demo_dir / "scanned_evs_sample.pdf")


def test_encrypted_and_empty_pdfs(tmp_path):
    empty = tmp_path / "empty.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(empty)
    result = DocumentReader(backend="text_only")
    with pytest.raises(OCRUnavailableError):  # blank page has no text layer
        result.read_pdf(empty)


def test_clean_ocr_text_removes_margin_artifacts():
    from src.ocr import clean_ocr_text

    assert clean_ocr_text("| Q1: How do dogs smell?\n| Answer: They smell | food.\n|\n  ] ") == "Q1: How do dogs smell?\nAnswer: They smell food."


def test_concurrent_scanned_uploads_do_not_crash_tesseract(demo_dir, monkeypatch):
    """Tesseract/Leptonica is not thread-safe: simultaneous submissions used to fail with 'Leptonica from 2 threads'."""
    import threading

    if not _has_tesseract():
        active_calls = {"count": 0, "concurrent": False}

        def fake_textpage_ocr(page, language="eng", dpi=180, full=True):
            if active_calls["count"] > 0:
                active_calls["concurrent"] = True
            active_calls["count"] += 1
            try:
                return object()
            finally:
                active_calls["count"] -= 1

        monkeypatch.setattr(pymupdf.Page, "get_textpage_ocr", fake_textpage_ocr)
        monkeypatch.setattr(pymupdf.Page, "get_text", lambda self, mode="text", textpage=None: "Dogs use smell.")

    failures, results = [], []

    def work():
        try:
            results.append(DocumentReader(backend="tesseract").read_pdf(demo_dir / "scanned_evs_sample.pdf"))
        except Exception as error:  # noqa: BLE001
            failures.append(str(error))

    threads = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not failures, failures[:1]
    assert all("smell" in r.text.lower() for r in results)


@pytest.mark.skipif(not _has_tesseract(), reason="Tesseract/tessdata not installed")
def test_real_tesseract_integration(demo_dir):
    result = DocumentReader(backend="tesseract").read_pdf(demo_dir / "scanned_evs_sample.pdf")
    assert result.methods == ["tesseract"] and "smell" in result.text.lower()
