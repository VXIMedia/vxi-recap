@echo off
REM VXI Recap launcher. Drag a project folder onto this file to open it,
REM or double-click to start a new one.
cd /d "%~dp0"
if not "%~1"=="" (
  python -m recap open "%~1"
  pause
  exit /b
)
echo === New VXI Recap project ===
set /p VIDEO=Drag the game recording here and press Enter: 
set /p FEED=Drag the play-by-play .json here (or type a game id) and press Enter: 
set /p START=Recording start time in UTC (leave blank to sync by hand): 
set /p NAME=Name for this project (e.g. 2026-07-04 Bees vs Aces): 
set ARGS=--video %VIDEO%
echo %FEED% | findstr /r "^[0-9][0-9]*$" >nul && (set ARGS=%ARGS% --game %FEED%) || (set ARGS=%ARGS% --feed %FEED%)
if not "%START%"=="" set ARGS=%ARGS% --recording-start %START%
python -m recap new "projects\%NAME%" %ARGS%
pause
