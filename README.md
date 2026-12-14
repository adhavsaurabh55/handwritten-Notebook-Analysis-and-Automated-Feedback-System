# AI-Based Handwritten Answer Evaluation System (final-year project)

Reads student answer sheets (typed or handwritten PDFs and PNG/JPEG/WEBP images), retrieves the relevant **English / Maths / EVS** syllabus passages (**RAG**),
and grades each answer against an expected answer and marking scheme with a **Microsoft (Phi)** or **Meta (Llama)** language model
(your trained adapters), or the built-in offline **rule-based** grader. Marks, justification, missing concepts and teacher-style feedback are shown
in the web app; a teacher can review and override every mark.

* Frontend: React + Vite · Backend: FastAPI + SQLite + FAISS · OCR: PDF text layer or raster image → TrOCR (line by line) → Tesseract fallback

## Honest status (please read before the demonstration)

| Requirement | Status |
|---|---|
| RAG over all three subjects (62 chapter PDFs, FAISS), duplicate-aware retrieval, subject/chapter identification, weak-evidence flag, add chapters without a rebuild | **Done and measured** |
| Teacher-style grading dataset (2,263 records, 1/2/3/5 marks, 11 answer types) + validator + generator | **Done; validated (0 errors)**. Labels are rubric-derived, not human-teacher marks |
| Dual-model architecture: Microsoft + Meta, model selector (UI + API), shared RAG/prompt/rubric/JSON schema, sequential load/unload, adapter compatibility checks, 4-bit auto | **Done and unit-tested with fakes** |
| **Your trained Microsoft and Meta models actually loading and grading** | **NOT verified: I never received the model files and the development sandbox has no GPU / Hugging Face access.** Run `scripts/verify_models.py` (or Colab notebook 1) to verify; steps in `COLAB_GUIDE.md` |
| Microsoft/Meta accuracy, speed and memory numbers | **None exist yet.** `backend/reports/MODEL_TEST_RESULTS.md` has the harness, the measured rule-based/RAG numbers and an empty table for yours |
| Handwriting recognition (TrOCR) on real handwriting | Code path implemented and unit-tested with fakes; **not run on real handwriting** here |
| Full workflow in the browser (upload → OCR → RAG → grading → teacher review) | **Tested end to end** on the offline configuration (typed and synthetic scanned PDFs) |

## 1. Quick start (about 5 minutes, no GPU needed)
Prerequisites: Python 3.10+, Node.js 18+. Optional: Tesseract OCR (only for the scanned demo PDF when the neural models are not installed).

**Windows (PowerShell, project folder):**
```powershell
.\setup.ps1              # venv + packages + demo PDFs + npm install        (add -Neural for TrOCR / MiniLM / LLM libraries)
.\start-backend.ps1      # terminal 1  -> http://localhost:8000  (API docs: /docs)
.\start-frontend.ps1     # terminal 2  -> http://localhost:5173
```
(If scripts are blocked: `Set-ExecutionPolicy -Scope Process Bypass`.) **macOS/Linux:** `bash setup.sh`, `bash start-backend.sh`, `bash start-frontend.sh`.

Open http://localhost:5173 and use **Quick test login** (student `student@demo.com` / `Student@123`, teacher `teacher@demo.com` / `Teacher@123`).
The first start indexes the 62 PDFs in the background (~15 s, progress on the teacher dashboard).
Verify the installation: `cd backend && python -m scripts.smoke_test` (backend running) and `python -m pytest tests` (109 tests, offline).

## 2. Using your Microsoft and Meta models
1. Copy your adapter folders to `backend/models/adapters/microsoft/` and `backend/models/adapters/meta/` (back them up first; the app never modifies them). A single legacy `backend/models/grader_adapter/` is also detected.
2. `pip install -r backend/requirements-llm.txt`, set `HF_TOKEN` (environment variable; never in files) and accept the Llama licence on huggingface.co.
3. `cd backend && python -m scripts.verify_models` - checks adapter/base compatibility, loads each model one after the other, runs real cases, reports time and GPU memory.
4. Restart the backend. Open **Quick Check** or **Upload** and pick *Microsoft*, *Meta*, *Rule-based* or *Automatic* in "Grading model". `http://localhost:8000/models` shows availability and the reason when something is missing.
Details, memory table, prompt-template override and troubleshooting: **`MODEL_SETUP.md`**. No GPU on your PC? Use Google Colab: **`COLAB_GUIDE.md`**.

## 3. How a handwritten answer is graded
```
PDF → text layer? ──yes──► text (100 % confidence)
        │ no (scan/handwriting)
        ▼
 deskew · remove ruled lines · split into text lines → TrOCR per line (confidence) [fallback: Tesseract, flagged low]
        ▼
 split into questions/answers ("Q1 … (3 marks) Answer: …") · subject & chapter identified if not given
        ▼
 RAG: FAISS search in the chosen subject → duplicate-free diverse passages (+ whole-chapter support) → evidence strength
        ▼
 expected answer + marking scheme derived from clean syllabus sentences (or supplied by the teacher)
        ▼
 Microsoft | Meta | rule-based   → validated JSON: marks (0 … max, half steps), justification, missing/incorrect points, feedback, suggestions, page references
        ▼
 consistency rules (never above max, never full marks if points are missing, arithmetic re-checked) → teacher review → analytics
```
* Per-question marks: set a default on the Upload page or write "(3 marks)" after a question. Any maximum from 0.5 to 20 works; the dataset covers 1, 2, 3 and 5.
* An **explicit** model choice is never silently replaced: if it cannot run you get a clear error. Only *Automatic* falls back to the rule-based grader (and says so).
* Low OCR confidence or weak syllabus evidence → the mark is flagged for the teacher; unreadable answers become *Needs review*, never an automatic zero.

## 4. Documentation map
| File | Contents |
|---|---|
| `MODEL_SETUP.md` | adapters, compatibility rules, prompt templates, memory, HF token, settings, troubleshooting |
| `COLAB_GUIDE.md` | step-by-step Colab instructions (verify/evaluate, optional training with resume + Drive backup) |
| `DEPLOYMENT.md` | laptop demo, shared server, security checklist |
| `DEMO_TEST_CASES.md` | demo inputs with **real** sample outputs, live-demo script |
| `backend/reports/MODEL_TEST_RESULTS.md` | what was measured, what was not, all metrics; `RESULTS_TABLES.md` and the JSON files behind them |
| `backend/reports/END_TO_END_TEST_REPORT.md` | what was tested end to end and the results |
| `backend/reports/dataset_review_sample.md` | 40 dataset records for human spot-checking |
| `FIXES.md` | problems found in the earlier version and the fixes |

## 5. Project layout
```
backend/api/        FastAPI app, auth, routes (student, teacher, syllabus, evaluate, models, system)
backend/src/        OCR + line segmentation · syllabus index (FAISS) · model_registry · llm_grader (manager) · evaluator · heuristic_grader · marking_scheme · clauses · grader_prompt
backend/training/   teacher_dataset (generator) · validate_dataset · evaluate_grader · evaluate_retrieval · train_grader (optional LoRA/QLoRA)
backend/data/teacher_dataset/   records_*.jsonl (human-readable) and sft_*.jsonl (prompt/answer pairs for training)
backend/notebooks/  Colab_1_Verify_And_Evaluate · Colab_2_Optional_FineTune · Colab_3_Inference_Demo
backend/scripts/    verify_models · smoke_test · run_all_reports.sh · make_demo_pdfs · demo_cases · summarize_reports
backend/reports/    evaluation outputs and reports        frontend/ React app        ncert_data/ 62 chapter PDFs        demo_data/ sample sheets
```

## 6. Configuration (all optional; see `backend/.env.example`)
`GRADER_BACKEND` (auto|llm|heuristic) · `DEFAULT_MODEL_FAMILY` · `MAX_LOADED_MODELS` · `LLM_LOAD_4BIT` · `OCR_BACKEND` · `EMBEDDING_BACKEND` · `TEACHER_INVITE_CODE` · `SEED_DEMO_USERS` · `JWT_SECRET_KEY` · `CORS_ORIGINS`. Runtime data (database, uploads, index) is in `backend/storage/`; delete it to reset.

## 7. Limitations
* The offline grader is a transparent baseline; it is clearly weaker than a good LLM when students rephrase (see the report). Neither it nor the models are calibrated to a particular teacher: **marks are suggestions** and agreement with your teachers must be measured (Analytics → *AI vs teacher agreement*, CSV export).
* The dataset teaches format and rubric consistency; it cannot replace teacher-marked children's answers. Add real labelled answers (`training/build_dataset.py --teacher-csv`) for calibration.
* The scanned demo page is synthetic (text on ruled paper). Test with real notebooks before drawing conclusions about handwriting accuracy.
* Single-process design (SQLite, one model manager): suited to a class or a demonstration, not to hundreds of concurrent users.

## 8. Security note
A Hugging Face token was pasted into the project chat during development. **Revoke it** (huggingface.co/settings/tokens) and create a new one; the project contains no tokens and reads `HF_TOKEN` only from the environment or Colab Secrets.
