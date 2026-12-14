# Backend

FastAPI service. Start with `python -m uvicorn api.main:app --port 8000` from this folder (see the root `README.md`).

* `api/` - app, auth, DB models, routes
* `src/` - OCR for PDF and PNG/JPEG/WEBP answer sheets (`ocr.py`, `line_segmenter.py`), retrieval (`syllabus.py`, `embeddings.py`), graders (`heuristic_grader.py`, `llm_grader.py`, `evaluator.py`), `arithmetic.py`, `plagiarism.py`
* `training/` - `build_dataset.py`, `train_grader.py`, `metrics.py` (used by `notebooks/Colab_Train_Grader.ipynb`)
* `scripts/` - `make_demo_pdfs.py`, `smoke_test.py`
* Tests: `python -m pytest tests` (offline, no GPU). Build the syllabus index manually: `python -m api.index_syllabus`.
* Dependencies: `requirements.txt` (core) / `requirements-llm.txt` (TrOCR, MiniLM, LLM + adapter).
