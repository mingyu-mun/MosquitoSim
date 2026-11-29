@echo off
rem The planner rewrites its own rules from measured results, then the new rules are measured (11/29).
rem One round: rules.py write (about 1 min, model only) -> compare.ps1 VLM with the rules (about 20 min, Unity)
rem -> rules.py record (score into results\rules\history.json). The Unity Editor must be open (not in Play).
rem If the newest results\rules\<time>\rules.txt was never measured (no measured.txt, e.g. Unity was closed),
rem the round measures it first instead of writing new rules.
rem   13_rules.bat        one round
rem   13_rules.bat 3      three rounds in a row
setlocal enabledelayedexpansion
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set RULES_PY=%ROOT%\python\planner_server\rules.py
set PYTHONUTF8=1
set MODEL=%ROOT%\models\Qwen3-VL-4B-Instruct
set HIST=%ROOT%\results\rules\history.json
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1
set ROUNDS=%~1
if "%ROUNDS%"=="" set ROUNDS=1
if not exist "%HIST%" (
  echo history: the two earlier VLM runs are the first attempts
  "%PY%" -u "%RULES_PY%" record --history "%HIST%" --run "%ROOT%\results\compare\1129_151315\eval\vlm__val__p1s1__fixed0" --note none || goto fail
  "%PY%" -u "%RULES_PY%" record --history "%HIST%" --run "%ROOT%\results\compare\1129_170536\eval\vlm__val__p1s1__fixed0" --rules "%ROOT%\results\compare\1129_170536\playbook_used.json" --note old-playbook || goto fail
)
for /l %%i in (1,1,%ROUNDS%) do (
  call :round %%i
  if errorlevel 1 goto fail
)
echo.
echo done. history: %HIST%
pause
exit /b 0

:round
set OUT=
for /f "delims=" %%d in ('dir /b /ad /o-d "%ROOT%\results\rules" 2^>nul') do if "!OUT!"=="" set OUT=%ROOT%\results\rules\%%d
set STAMP=
if defined OUT if exist "!OUT!\rules.txt" if not exist "!OUT!\measured.txt" (
  for %%n in ("!OUT!") do set STAMP=%%~nxn
  echo.
  echo === this run, round %1: !OUT!\rules.txt was never measured, measuring it first
)
if "!STAMP!"=="" (
  for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
  set OUT=%ROOT%\results\rules\!STAMP!
  echo.
  echo === this run, round %1: the model writes rules into !OUT!
  "%PY%" -u "%RULES_PY%" write --history "%HIST%" --model "%MODEL%" --out "!OUT!"
  if errorlevel 1 exit /b 1
)
echo === this run, round %1: measuring the rules (48 episodes)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm -ImageSize 336 -Rules "!OUT!\rules.txt" -Params "%PARAMS%"
set RUN=
for /f "delims=" %%d in ('dir /b /ad /o-d "%ROOT%\results\compare"') do if "!RUN!"=="" set RUN=%ROOT%\results\compare\%%d
if not exist "!RUN!\eval\vlm__val__p1s1__fixed0\episodes.csv" if not exist "!RUN!\eval\vlm__val__p1s1__fixed0\episodes_partial.csv" (
  echo no episodes.csv in !RUN! - was the Unity Editor open? See !RUN!\eval_vlm_err.txt
  exit /b 1
)
"%PY%" -u "%RULES_PY%" record --history "%HIST%" --run "!RUN!\eval\vlm__val__p1s1__fixed0" --rules "!OUT!\rules.txt" --note !STAMP!
if errorlevel 1 exit /b 1
echo !RUN!> "!OUT!\measured.txt"
exit /b 0

:fail
echo FAILED
pause
exit /b 1
