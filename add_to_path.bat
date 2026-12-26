@echo off
REM Adds the folder where Python puts the command list-scraper to your user PATH

setlocal

where list-scraper >nul 2>&1
if not errorlevel 1 (
    echo The command list-scraper already works: there is nothing to do.
    goto end
)

set "SCRIPTS_PATH="
for /f "delims=" %%F in ('python -c "import os, sysconfig; print(next((p for p in (sysconfig.get_path('scripts'), sysconfig.get_path('scripts', 'nt_user')) if os.path.exists(os.path.join(p, 'list-scraper.exe'))), ''))"') do set "SCRIPTS_PATH=%%F"
if not defined SCRIPTS_PATH (
    echo list-scraper is not installed yet. In the folder of the project, type: python -m pip install .
    goto end
)

REM Get current PATH
set "CURRENT_PATH="
for /f "tokens=2*" %%A in ('reg query HKCU\Environment /v PATH 2^>nul') do set "CURRENT_PATH=%%B"

REM Read with ! from here on, so that no character of a folder is taken for a command
setlocal enabledelayedexpansion

REM Check if path already exists, with or without a backslash at its end
set "FOLDERS=;!CURRENT_PATH!;"
set "FOLDERS=!FOLDERS:\;=;!"
if /i not "!FOLDERS:;%SCRIPTS_PATH%;=;!"=="!FOLDERS!" (
    echo !SCRIPTS_PATH! is already in your PATH.
    echo Sign out of Windows and back in, then type list-scraper in a new terminal.
    goto end
)

REM Path not found, add it
if defined CURRENT_PATH if not "!CURRENT_PATH:~-1!"==";" set "CURRENT_PATH=!CURRENT_PATH!;"
reg add HKCU\Environment /v PATH /t REG_EXPAND_SZ /d "!CURRENT_PATH!!SCRIPTS_PATH!" /f >nul 2>&1
if errorlevel 1 (
    echo The PATH could not be changed. Use this command instead: python -m list_scraper
    goto end
)
echo !SCRIPTS_PATH! was added to your PATH.
echo Sign out of Windows and back in, then type list-scraper in a new terminal.

:end
echo.
pause
