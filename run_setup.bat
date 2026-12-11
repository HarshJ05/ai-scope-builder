@echo off
REM One-click setup + launch for the Scope Builder (Windows). Double-click this file.
REM Uses a shared Python environment in your user folder.
cd /d "%~dp0"
set "VENV=%USERPROFILE%\review-rag-venv"
set "LOG=%~dp0setup_log.txt"
echo ==== Setup started %date% %time% ==== > "%LOG%"

echo [1/3] Checking Python...
python --version >> "%LOG%" 2>&1
if errorlevel 1 goto :nopython
if exist "%VENV%\Scripts\activate.bat" goto :activate
python -m venv "%VENV%" >> "%LOG%" 2>&1
if errorlevel 1 goto :fail
:activate
call "%VENV%\Scripts\activate.bat"

echo [2/3] Installing packages (first time: 1-3 minutes)...
pip install -r requirements.txt >> "%LOG%" 2>&1
if errorlevel 1 goto :fail

if not exist ".env" echo NOTE: no .env file here, so the app uses SQLite instead of MySQL. See README.
echo ==== Setup finished OK %date% %time% ==== >> "%LOG%"
echo [3/3] Starting the Scope Builder on http://localhost:8502 ... keep this window open.
streamlit run app.py --server.port 8502
goto :eof

:nopython
echo Python was not found. Install Python 3.10+ from python.org and tick "Add Python to PATH".
pause
goto :eof

:fail
echo ==== Setup FAILED %date% %time% ==== >> "%LOG%"
echo Something failed. Details are in setup_log.txt. Check it for the error message.
pause
