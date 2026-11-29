@echo off
rem Build or extend the planner playbook from one evaluation run (Reflector -> Curator -> Validator).
rem Model only, no Unity. About 10-15 min for 48 episodes.
rem   13_playbook.bat                                  newest results\compare\<time>: if that run used a playbook
rem                                                    (playbook_used.json), Validator round on it; else a new playbook
rem   13_playbook.bat <compare dir> <playbook.json>    that run; it used <playbook.json>, which is extended
setlocal enabledelayedexpansion
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set RUN=%~1
set PREV=%~2
if "%RUN%"=="" for /f "delims=" %%d in ('dir /b /ad /o-d "%ROOT%\results\compare"') do if "!RUN!"=="" set RUN=%ROOT%\results\compare\%%d
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set OUT=%ROOT%\results\playbook\%STAMP%
if "%PREV%"=="" if exist "%RUN%\playbook_used.json" set PREV=%RUN%\playbook_used.json
set EXTRA=
if not "%PREV%"=="" set EXTRA=--playbook "%PREV%" --used "%PREV%"
if "%PREV%"=="" (echo mode: new playbook) else (echo mode: Validator round, playbook used by the run: %PREV%)
for /d %%v in ("%RUN%\eval\vlm__*") do (
  echo run: %%v
  "%PY%" -u "%ROOT%\python\planner_server\playbook.py" --run "%%v" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%OUT%" %EXTRA%
)
echo output: %OUT%
pause
