@echo off
rem VLM condition only, planner images at 336 px instead of 448 px (speed check, 11/29).
rem   Unity Editor open (not in Play), Scene / Game windows minimized, other GPU programs closed.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm -ImageSize 336
pause
