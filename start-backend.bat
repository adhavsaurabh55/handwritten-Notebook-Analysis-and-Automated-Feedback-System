@echo off
cd /d "C:\Users\Saurabh Adhav\Downloads\final-year-project-cl[1]-20261208T133120Z-1-001\final-year-project-cl[1]\backend"
".\venv\Scripts\python.exe" -m uvicorn api.main:app --host 127.0.0.1 --port 8000 > "..\backend.log" 2> "..\backend.err"