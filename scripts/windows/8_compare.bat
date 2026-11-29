@echo off
rem Six planner conditions on the same 16 rooms x 3 starts (strong human, 90 s, latency 0). About 40-60 min.
rem   Open the Unity project first (not in Play), minimize the Scene / Game windows, close other GPU programs.
rem   8_compare.bat                     all six: fixed, nearest, rule_masked, rule_oracle, vlm_noimg, vlm
rem   8_compare.bat fixed,rule_oracle   only these
setlocal
if "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions "%~1"
)
pause
