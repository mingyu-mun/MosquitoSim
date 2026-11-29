@echo off
rem Copy the planner images of a few decisions (d000-d002) to results\image_check, a shallow folder that is easy
rem to open and check: what does the VLM actually see? Safe to run while a measurement is running (copies only).
rem   15_image_check.bat                                   default set (VLM 336 px + M baseline run)
rem   15_image_check.bat <compare time> <episode> [...]    e.g. 15_image_check.bat 1129_151315 r01e0002
setlocal
set ROOT=%~dp0..\..
set DST=%ROOT%\results\image_check
if not exist "%DST%" mkdir "%DST%"
if "%~1"=="" (
  call :copy 1129_151315 r01e0002
  call :copy 1129_151315 r03e0001
  call :copy 1129_151315 r14e0001
  goto done
)
set RUN=%~1
:next
shift
if "%~1"=="" goto done
call :copy %RUN% %~1
goto next
:copy
powershell -NoProfile -Command "$src = '%ROOT%\results\compare\%1\eval\vlm__val__p1s1__fixed0\images\val_s1_%2'; Get-ChildItem -Path $src -File | Where-Object { $_.Name -match '^d00[0-2]_' } | ForEach-Object { Copy-Item $_.FullName (Join-Path '%DST%' ('%1_%2_' + $_.Name)) }"
exit /b 0
:done
dir /b "%DST%"
pause
