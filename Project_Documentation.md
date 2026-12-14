# Project Documentation

See `README.md` for installation, running, demo script, configuration and troubleshooting, and `FIXES.md` for the list of changes.

## End-to-end flow
1. A student signs in and uploads an answer PDF with the subject and a chapter and/or question (or writes `Q1: ... Answer: ...` in the notebook for several questions).
2. The backend stores the PDF under a random name and starts a background job.
3. **Reading:** pages with a text layer are used directly (confidence 100%). Other pages are deskewed, ruled lines are removed, lines are segmented and recognised by TrOCR; if TrOCR is unavailable Tesseract is used and confidence is marked low.
4. **Splitting:** `Q/Answer` labels split the text into question-answer pairs; otherwise the typed question is used for the whole text.
5. **Retrieval:** passages are retrieved from the selected subject only (embedding similarity + keyword overlap + chapter boost).
6. **Grading:** the active grader (rubric grader or fine-tuned LLM) returns marks 0-5 in 0.5 steps, correct/missing/incorrect points, feedback, suggestions and the passages used. Maths answers also pass a deterministic arithmetic check.
7. The result is validated and saved. Low OCR confidence is flagged; unreadable or un-gradable answers become **Needs review**, never an automatic zero.
8. The teacher compares the recognised text with the original PDF and confirms or overrides the marks; students see the final marks and comment. AI vs teacher agreement is computed for the analytics page.

## API summary (full interactive docs at `http://localhost:8000/docs`)
| Area | Endpoints |
|------|-----------|
| Auth | `POST /auth/register` (teacher needs `invite_code`), `POST /auth/login`, `POST /auth/refresh` |
| Student | `POST /student/upload`, `GET /student/submissions/{id}/status`, `POST /student/submissions/{id}/retry`, `GET /student/marks`, `GET /student/feedback/{id}`, `GET /student/dashboard` |
| Typed grading | `POST /evaluate` (any signed-in user) |
| Teacher | `GET /teacher/dashboard`, `GET /teacher/class-results`, `PUT /teacher/submissions/{id}/review`, `GET /teacher/submissions/{id}/pdf`, `GET /teacher/analytics`, `GET /teacher/plagiarism`, `GET /teacher/reports/summary`, `GET /teacher/reports/export.csv` |
| Syllabus (teacher) | `GET/POST /teacher/syllabus/{subject}/documents`, `PUT/DELETE /teacher/syllabus/{subject}/documents/{id}` |
| System | `GET /system/status` (active grader, OCR, embeddings, indexing progress) |

Subjects: `english`, `maths`, `evs`.

## Training (optional, Google Colab)
`backend/notebooks/Colab_Train_Grader.ipynb` -> LoRA adapter -> `backend/models/grader_adapter/`. Details and honesty notes are in `README.md` section 4.

## Limitations and validation
OCR confidence is an estimate. The rubric grader is a transparent baseline and the LLM is not calibrated to any teacher unless trained with teacher labels.
Before using marks for consequential assessment, compare them with independently teacher-graded answers (Analytics -> AI vs teacher agreement, or the CSV export) and measure agreement.

Tests: `cd backend && python -m pytest tests` (53 offline tests). Live check: `python -m scripts.smoke_test`. Frontend: `npm run lint && npm run build`.
