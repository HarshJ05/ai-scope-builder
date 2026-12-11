@echo off
REM Starts the REST API on http://localhost:8000  (interactive docs: http://localhost:8000/docs)
cd /d "%~dp0"
call "%USERPROFILE%\review-rag-venv\Scripts\activate.bat"
echo Opening the API... visit http://localhost:8000/docs in your browser. Keep this window open.
start "" http://localhost:8000/docs
uvicorn api:app --port 8000
