# Flaws found in the previous version and how they were fixed

Each item was checked against the uploaded code (`handwriitten-project-updatedvs`). "Test" says how the fix is verified.

## Blocking: the project could not run on a normal machine

| # | Problem | Fix |
|---|---------|-----|
| 1 | `evaluator.py` and `ocr.py` imported `torch`, `transformers`, `peft` at module level, so **the whole API (even login) crashed** unless the full GPU stack was installed. | Neural libraries are imported lazily; the core app needs only `requirements.txt` (light, no GPU). *Test: clean virtualenv run, 53 tests + live smoke test.* |
| 2 | Default grader was **Llama-3.1-8B** (gated on Hugging Face, ~16 GB+ RAM or a 4-bit GPU). On any laptop grading simply failed. | New default is an **offline rubric grader** (no downloads). An optional small open LLM (Llama-3.2-3B) + LoRA adapter plugs in via `GRADER_BACKEND=auto`, with automatic fallback if it cannot load. |
| 3 | `requirements.txt` was missing `email-validator` (required by `EmailStr`), and listed unused heavy packages (`spacy`, `datasets`, ...). | Requirements rewritten: `requirements.txt` (core) and `requirements-llm.txt` (optional neural). |
| 4 | OCR needed the TrOCR download to do anything; scanned pages with no model = hard failure. | Layered reader: PDF text layer -> TrOCR -> Tesseract fallback, with clear error messages. |
| 5 | The Login page's **"Quick test login" buttons used accounts that did not exist** (`student@test.com`). | Demo accounts `student@demo.com` / `teacher@demo.com` are created at startup and the buttons use them. |

## Grading / ML correctness

| # | Problem | Fix |
|---|---------|-----|
| 6 | **TrOCR was fed whole pages.** TrOCR is a *single-line* recogniser, so page images produce garbage. | New line segmenter (deskew, ruled-line and margin removal, line splitting) -> TrOCR per line. *Test: tilted ruled page -> exactly the written lines.* |
| 7 | No OCR confidence was produced, so the documented "low-confidence warning" could not work. | Per-line confidence from token probabilities; low confidence is flagged to the teacher and never graded silently as wrong. |
| 8 | The Colab notebook trained Llama on **raw chapter text** (next-token), which cannot teach marking, and could take many hours. | New `Colab_Train_Grader.ipynb`: LoRA fine-tune of a small model on (prompt -> JSON grade) examples built from the chapters, optional real teacher CSV, held-out evaluation (base vs tuned). *Test: dataset builder, prompt/schema match, label masking.* |
| 9 | Retrieval re-checked nothing when the embedding model changed, so stale vectors from another model could be compared silently. | Index records the encoder; a change re-queues all documents automatically. *Test found and fixed this.* |
| 10 | Chapter titles were file names such as `eesa101`; first request indexed 62 PDFs **inside the HTTP request**. | Titles are derived from the PDF; indexing runs in a background thread at startup, with progress on the dashboard. |
| 11 | Maths answers were never checked arithmetically. | Safe arithmetic checker (no `eval`): `12 x 3 = 35` is flagged; pure arithmetic questions (`What is 20 / 4?`) are graded exactly. |
| 12 | Strict JSON schema: one missing optional key from a small model failed the whole submission. | Lenient normalisation (marks snapped to 0.5 steps, missing lists defaulted); invalid output falls back to the rubric grader. |
| 13 | Concurrent scanned uploads crashed with **"Attempt to use Leptonica from 2 threads at once"** (found in the browser test). | Tesseract and model inference are serialised with locks. *Test reproduces and guards it.* |

## Security and robustness

| # | Problem | Fix |
|---|---------|-----|
| 14 | **Login tokens expired after 15 minutes** (the 7-day constant was never used), so a demo session died mid-presentation. | Tokens last 7 days (`TOKEN_EXPIRE_MINUTES`). |
| 15 | JWT secret hard-coded as `"supersecretkey"`; CORS `allow_origins=["*"]` with credentials. | Random per-install secret (or `JWT_SECRET_KEY`); CORS limited to the app's origins. |
| 16 | Anyone could register as a **teacher**. | Teacher registration needs an invite code (`TEACHER_INVITE_CODE`). Passwords must be 8+ characters. |
| 17 | `/evaluate` was unauthenticated; uploads were only checked by file extension. | `/evaluate` needs login; uploads are checked for the real PDF signature, and PDFs are limited to 20 pages. |
| 18 | Submissions stuck in `PROCESSING` forever after a crash/restart; no way to retry. | Stale jobs are marked failed at startup; students can **Retry**; unexpected errors are stored on the submission. |
| 19 | Relative `./app.db` depended on the working directory; moving the folder broke the syllabus index paths. | All data under `backend/storage/` with absolute paths; bundled PDF paths are refreshed automatically. |

## Missing / stub features

| # | Problem | Fix |
|---|---------|-----|
| 20 | Teacher **Analytics, Plagiarism and Reports pages were empty placeholders** (one line each). | Implemented with real data: score distribution chart, per-subject averages, AI-vs-teacher agreement, similarity findings, per-student table and CSV export (formula-injection safe). |
| 21 | Teachers could not change marks, so AI marks were final. | **Teacher review** (final marks + comment, original PDF viewer); students see the final marks and comment; agreement statistics are collected. |
| 22 | The teacher layout had **no sign-out**, no active-link highlight; lists showed "Student #3" instead of names. | New navigation with sign-out; student names everywhere. |
| 23 | No way to try the grader without a PDF; no system visibility. | **Quick Check** page; `/system/status` and a dashboard panel (grader, OCR, embeddings, indexing). |
| 24 | `npm run lint` (advertised in the README) failed with **17 errors**; AuthContext set state inside an effect. | Lint is clean (0 errors, 0 warnings); session restored synchronously. |
| 25 | Plagiarism used a model that had to be downloaded and flagged topical similarity. | Works offline; a pair is flagged only if both meaning **and** wording are nearly identical. |
| 26 | Old exploration notebooks and `train.py` targeted APIs that no longer exist. | Removed; replaced by `training/` and the Colab notebook. |

## What could NOT be verified in the development sandbox
The sandbox had no GPU and no access to Hugging Face, so the following were **not executed end-to-end**: TrOCR inference,
the MiniLM encoder, loading the Llama-3.2-3B model/adapter, and the Colab training run itself. Their code paths are small, follow
the standard Hugging Face APIs, and the surrounding logic (prompts, dataset, label masking, JSON parsing, fallbacks,
line segmentation, confidence handling) is unit-tested with fakes. Expect to spend a few minutes on first-run
downloads when you enable them; `/system/status` and the dashboard show exactly what is active.


---

# Additions and fixes in the final-year version (`final-year-project-cl`)

| # | Problem found | Fix |
|---|---|---|
| 27 | Only one LLM option (Llama-8B default); no way to use a Microsoft model, no adapter checks | Model registry for **Microsoft (Phi)** and **Meta (Llama)** families, adapters read from `models/adapters/<family>` (or legacy `grader_adapter`), compatibility verified from `adapter_config.json` (family, base model, target modules, weights, PEFT type); incompatible adapters are refused, never forced; nothing is ever written to adapter folders |
| 28 | Loading a second large model would exhaust a small GPU | `ModelManager`: one model resident at a time (sequential load/unload, `MAX_LOADED_MODELS`), automatic 4-bit when memory is small, per-model memory/time reporting |
| 29 | Fixed 0-5 marking; no expected answer, scheme or justification | Per-question maximum marks (0.5-20, "(3 marks)" in the notebook), question types, expected answer + marking scheme from clean syllabus sentences (or teacher-supplied), justification, evidence-strength flag |
| 30 | Retrieval was a NumPy scan with fixed top-k | FAISS index (NumPy fallback, same results), duplicate removal + diversity (MMR), subject/chapter identification, whole-chapter support for open-ended questions (MAE 1.15 -> 0.36 in the ablation), weak-evidence handling |
| 31 | Small models return markdown, strings for marks, marks above the maximum | Lenient parsing, retry once on invalid JSON, marks above the maximum are rejected (not clamped), full marks capped when the model itself lists missing points, arithmetic re-check for Maths |
| 32 | The marking scheme could contain exercises, spelling drills, quotations and verse | Shared clause-quality filter (`src/clauses.py`) for the app and the dataset builder; a verse-only chapter yields no scheme instead of a misleading one |
| 33 | Feedback wording contradicted the mark for 1-mark questions ("very brief" on 1/1) | Wording uses the fraction of the maximum |
| 34 | No dataset of teacher-style marking situations, no evaluation tooling | Dataset generator (grounded in PDF pages) + validator (marks recomputed, grounding, duplicates, length bands) + model/retrieval evaluation harness + review sample + reproducible report pipeline |
| 35 | Colab notebook only for the old training approach | Three notebooks: verify/evaluate both models, optional fine-tuning with checkpoints on Drive and automatic resume (QLoRA, continue-from-adapter without overwriting), inference demo; token only from Colab Secrets |
| 36 | A bug in my own list-item counting (compared each item with its own sentence) and in a notebook root path | Found by examples/tests and fixed |

Not verified in the sandbox (no GPU, no Hugging Face access, no model files): loading and inference of your Microsoft and Meta models, TrOCR on real handwriting, the Colab runs themselves. See `backend/reports/MODEL_TEST_RESULTS.md`.
