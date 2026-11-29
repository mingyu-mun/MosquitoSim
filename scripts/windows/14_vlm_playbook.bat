@echo off
rem VLM condition (336 px, mosquito marked) with a playbook in the planner's system prompt.
rem   14_vlm_playbook.bat                    newest results\playbook\<time>\playbook.json
rem   14_vlm_playbook.bat <playbook.json>    that playbook
setlocal enabledelayedexpansion
set ROOT=%~dp0..\..
set PB=%~1
if "%PB%"=="" for /f "delims=" %%d in ('dir /b /ad /o-d "%ROOT%\results\playbook"') do if "!PB!"=="" set PB=%ROOT%\results\playbook\%%d\playbook.json
if not exist "%PB%" (echo playbook not found: %PB% & pause & exit /b 1)
echo playbook: %PB%
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm -ImageSize 336 -Playbook "%PB%" -Params "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1"
pause
