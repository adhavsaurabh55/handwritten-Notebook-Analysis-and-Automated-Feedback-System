Set-Location "$PSScriptRoot\backend"
if (Test-Path .\.venv\Scripts\python.exe) { $py = ".\.venv\Scripts\python.exe" } else { $py = "python" }
& $py -m uvicorn api.main:app --host 127.0.0.1 --port 8000
