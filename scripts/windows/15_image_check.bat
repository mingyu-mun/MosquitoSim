@echo off
rem Copy the planner images of a few decisions to results\image_check (a shallow folder that is easy to open and
rem share for checking what the VLM sees). Safe to run while a measurement is running (copies only).
rem   15_image_check.bat <compare time> <episode> [<episode> ...]     e.g. 15_image_check.bat 1129_151315 r01e0002
setlocal
set ROOT=%~dp0..\..
set RUN=%~1
shift
set DST=%ROOT%\results\image_check
if not exist "%DST%" mkdir "%DST%"
:next
if "%~1"=="" goto done
powershell -NoProfile -Command "$src = Join-Path '%ROOT%\results\compare\%RUN%\eval\vlm__val__p1s1__fixed0\images' 'val_s1_%~1'; Get-ChildItem -Path $src -File | Where-Object { $_.Name -match '^d00[0-2]_' } | ForEach-Object { Copy-Item $_.FullName (Join-Path '%DST%' ('%RUN%_%~1_' + $_.Name)) }"
shift
goto next
:done
dir /b "%DST%"
pause
