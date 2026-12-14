# Frontend

React 19 + Vite + Tailwind. `npm install`, then `npm run dev` (http://localhost:5173). Checks: `npm run lint` and `npm run build`.
The backend address defaults to `http://localhost:8000`; override with `VITE_API_BASE_URL` (see `.env.example`).
Demo PDFs offered on the Upload page are served from `public/demo/` (regenerate with `python -m scripts.make_demo_pdfs` in `backend/`).
