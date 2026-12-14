$ErrorActionPreference = 'Continue'
$root = 'C:\Users\Saurabh Adhav\Downloads\final-year-project-cl[1]-20261208T133120Z-1-001\final-year-project-cl[1]'

# Backend
Start-Process powershell.exe -ArgumentList "-NoExit -Command `"cd '$root\backend'; .\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000 > $root\backend.log 2>&1`"" -WindowStyle Minimized

# Frontend
Start-Process powershell.exe -ArgumentList "-NoExit -Command `"cd '$root\frontend'; npm run dev -- --host 127.0.0.1 --port 5173 > $root\frontend.log 2>&1`"" -WindowStyle Minimized

Write-Host 'Servers launching (backend:8000, frontend:5173). Check backend.log / frontend.log.'