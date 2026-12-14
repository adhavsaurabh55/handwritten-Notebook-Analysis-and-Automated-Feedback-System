# Project Description

## Title
Handwritten Notebook Analysis and Syllabus-Grounded Answer Grading

## Objective
A web application that recognises student answers (typed or handwritten PDFs) and proposes marks and evidence-based
feedback by comparing them with the assigned English, Maths or EVS chapters. A teacher reviews and finalises every mark.

## System components
- **React + Vite frontend:** student portal (upload, quick check, results, feedback, history) and teacher portal
  (results review, syllabus management, analytics, similarity check, reports).
- **FastAPI backend:** authentication (JWT, roles, teacher invite code), submissions, OCR and grading orchestration, teacher review, analytics, CSV export.
- **Reading answers:** PDF text layer; scanned/handwritten pages are deskewed, split into text lines and read with **TrOCR**
  (Tesseract fallback) with a per-line confidence estimate.
- **Syllabus RAG:** chapter PDFs are chunked, embedded and stored in SQLite with subject/chapter/topic/page metadata; retrieval is subject-scoped.
- **Grading:** an offline rubric grader (default) or a LoRA-fine-tuned small LLM (optional, trained on Google Colab) produces a
  validated JSON result; a deterministic arithmetic checker covers Maths. The LLM path falls back to the rubric grader on failure.
- **SQLite:** users, submissions, evaluations, teacher reviews, and the syllabus vector index.

## Knowledge and grading approach
Subject knowledge comes from retrieval over the chapter PDFs, so adding or replacing a chapter needs no retraining.
Marks range 0-5 in half-mark steps with correct / missing / incorrect points, feedback, suggestions, chapter and page
references, and OCR uncertainty warnings. Meaning, completeness and reasoning are assessed rather than keywords.

## Final-year version additions
Dual grading models (Microsoft Phi / Meta Llama + trained LoRA adapters, selectable per request), FAISS-based RAG with subject/chapter identification,
per-question marks with expected answers and marking schemes, a validated teacher-style dataset, evaluation harness and Colab notebooks. See `README.md`.

## Honest scope statement
No model has been calibrated to a particular teacher. Optional fine-tuning on synthetic chapter-derived examples teaches the
output format and rubric; calibration requires real teacher-marked answers (supported through a CSV in the Colab notebook).
Marks are suggestions; the application records AI marks next to teacher marks so agreement can be measured.

## Main project paths
- `backend/` API, OCR, retrieval, graders, training code, tests
- `frontend/` React application
- `ncert_data/english|maths|evs/` bundled chapter PDFs
- `demo_data/` generated demo answer sheets
- `README.md` setup and demo guide, `FIXES.md` changes from the previous version
