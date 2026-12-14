# One-time setup for Windows (PowerShell). Run from the project root:  .\setup.ps1
# Add  -Neural  to also install PyTorch, TrOCR, sentence-transformers and PEFT (large download).
param([switch]$Neural)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== Backend: creating virtual environment ==" -ForegroundColor Cyan
Set-Location backend
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
$req = if ($Neural) { "requirements-llm.txt" } else { "requirements.txt" }
& .\.venv\Scripts\python.exe -m pip install -r $req
& .\.venv\Scripts\python.exe -m scripts.make_demo_pdfs
Set-Location ..

Write-Host "== Frontend: installing packages ==" -ForegroundColor Cyan
Set-Location frontend
npm install
Set-Location ..

Write-Host ""
Write-Host "Setup complete. Start the app with two terminals:" -ForegroundColor Green
Write-Host "   .\start-backend.ps1"
Write-Host "   .\start-frontend.ps1"
Write-Host "Then open http://localhost:5173 and use the 'Quick test login' buttons."
