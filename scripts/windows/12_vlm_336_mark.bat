@echo off
rem VLM condition only, 336 px planner images with the mosquito marked as a red M in the overviews (11/29).
rem   Unity Editor open (not in Play), Scene / Game windows minimized, other GPU programs closed.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm -ImageSize 336 -Params "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1"
pause
