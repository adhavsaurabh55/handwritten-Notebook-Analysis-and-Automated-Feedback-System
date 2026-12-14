# Deployment guide

## A. Demonstration on one laptop (what the README describes)
Backend `uvicorn` on port 8000, frontend `npm run dev` on 5173. Needs only `requirements.txt`; the rule-based grader and Tesseract/typed PDFs work offline.
Optional neural models: `pip install -r backend/requirements-llm.txt` (see `MODEL_SETUP.md`).

## B. A small shared server (university lab / cloud VM)  *(instructions written but not executed in the development sandbox)*
1. **Machine:** Linux, 4 vCPU / 8 GB RAM is enough for the rule-based grader. For the Microsoft/Meta models use a machine with an NVIDIA GPU (16 GB for both families in 4-bit, one at a time).
2. **Install:** Python 3.10+, Node 18+, `tesseract-ocr` (optional fallback OCR). `cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt` (+ `requirements-llm.txt` for models).
3. **Configure** (environment variables or `backend/.env`):
   ```
   JWT_SECRET_KEY=<long random string>        # python -c "import secrets;print(secrets.token_urlsafe(48))"
   TEACHER_INVITE_CODE=<a secret only teachers know>
   SEED_DEMO_USERS=0                          # no demo accounts in real use
   CORS_ORIGINS=https://your-site.example     # the exact origin(s) of the frontend
   HF_TOKEN=<token>                           # only if you use Llama; keep it out of files in the repo
   ```
4. **Frontend:** `cd frontend && VITE_API_BASE_URL=https://your-site.example/api npm run build` -> serve `frontend/dist` as static files.
5. **Run the API** (single worker: the model manager and the SQLite index assume one process):
   `cd backend && uvicorn api.main:app --host 127.0.0.1 --port 8000 --workers 1`
   Example systemd unit: `ExecStart=/srv/app/backend/.venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000` with `WorkingDirectory=/srv/app/backend`, `EnvironmentFile=/srv/app/backend/.env`, `Restart=on-failure`.
6. **Reverse proxy (nginx) with HTTPS:** serve `dist/` at `/`, proxy `/api/` -> `http://127.0.0.1:8000/` (strip the prefix), `client_max_body_size 25m`, `proxy_read_timeout 300s`. Obtain a certificate with certbot.
7. **Data & backups:** everything mutable is in `backend/storage/` (SQLite database, uploaded PDFs, syllabus index, signing key). Back it up; delete `syllabus.sqlite3` to force a clean re-index. Trained adapters live in `backend/models/` (back up separately).
8. **First start:** the syllabus is indexed in the background (about 15 s for the bundled 62 PDFs); `/system/status` shows progress. Models load on first use.

## C. Security checklist before real students use it
* `SEED_DEMO_USERS=0`, strong `JWT_SECRET_KEY`, private `TEACHER_INVITE_CODE`, HTTPS only, `CORS_ORIGINS` set to your site.
* Student PDFs are personal data of minors in many jurisdictions: decide retention, restrict server access, and tell users how marks are produced.
* SQLite and the in-process model manager are designed for one class / one server. For many concurrent users move to PostgreSQL and a separate inference service.
* The rule-based and LLM marks are suggestions: keep the teacher-review step enabled and measure agreement before any high-stakes use.

## D. Known limits
No Docker image is provided (not tested here). Windows service installation is not covered. Load testing was not performed.
