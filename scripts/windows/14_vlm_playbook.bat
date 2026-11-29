@echo off
rem VLM condition (336 px, mosquito marked) with a playbook in the planner's system prompt.
rem   14_vlm_playbook.bat <playbook.json>
setlocal
if "%~1"=="" (echo usage: 14_vlm_playbook.bat ^<playbook.json^> & pause & exit /b 1)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm -ImageSize 336 -Playbook "%~1" -Params "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1"
pause
