@echo off
setlocal
title Mponjoli ReceiptFlow AI v3.0
cd /d "%~dp0"
echo.
echo   Mponjoli ReceiptFlow AI v3.0
echo   ----------------------------

set "PY="
set "CHECK=import sys; sys.exit(0 if sys.version_info[:2] in ((3,10),(3,11),(3,12),(3,13)) else 1)"
if exist ".venv\Scripts\python.exe" goto venv_ready

call :find_python
if defined PY goto have_python
echo.
echo   Python 3.10 - 3.13 haipo. / Python 3.10 - 3.13 was not found.
choice /c YN /m "  Iwekwe sasa kwa winget? / Install it now with winget? (Y=ndiyo/yes, N=hapana/no)"
if errorlevel 2 goto no_python
winget install -e --id Python.Python.3.12 --scope user
call :find_python
if not defined PY goto no_python

:have_python
echo   [1/3] Inaandaa mazingira ya Python... / Preparing Python...
%PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto failed

:venv_ready
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if not errorlevel 1 goto packages_ready
echo   [2/3] Inaweka packages, mara ya kwanza tu, inahitaji internet... / Installing packages, first time only...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt .venv\installed.txt >nul

:packages_ready
call :find_tesseract
if defined TESS goto run
echo.
echo   Tesseract OCR haipo. Ndiyo inayosoma risiti. / Tesseract OCR, which reads the receipts, was not found.
choice /c YN /m "  Iwekwe sasa kwa winget? / Install it now with winget? (Y=ndiyo/yes, N=hapana/no)"
if errorlevel 2 goto no_tess
winget install -e --id UB-Mannheim.TesseractOCR
call :find_tesseract
if not defined TESS goto no_tess

:run
echo   [3/3] Inafungua mfumo... / Starting...
".venv\Scripts\python.exe" run.py
if errorlevel 1 goto failed
goto end

:find_python
py -3.12 -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=py -3.12"
if defined PY exit /b
py -3 -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY exit /b
python -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY exit /b
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
exit /b

:find_tesseract
set "TESS="
if exist "tesseract\tesseract.exe" set "TESS=1"
if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" set "TESS=1"
if exist "%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe" set "TESS=1"
where tesseract >nul 2>&1
if not errorlevel 1 set "TESS=1"
exit /b

:no_python
echo   Weka Python 3.12 kutoka python.org, tiki "Add python.exe to PATH", kisha fungua START.bat tena.
echo   Install Python 3.12 from python.org, tick "Add python.exe to PATH", then run START.bat again.
goto end
:no_tess
echo   Weka Tesseract (UB Mannheim) kwenye folda yake ya kawaida, kisha fungua START.bat tena.
echo   Install Tesseract (UB Mannheim) in its default folder, then run START.bat again.
goto end
:failed
echo.
echo   Imeshindikana. Piga picha ya dirisha hili uitume kwa msaada. / Failed. Take a screenshot of this window for help.
:end
echo.
pause
