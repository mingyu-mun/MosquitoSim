@echo off
rem Copy the four overview images of the first decision of each new_room room (rooms 0-5, episode 0) to
rem results\room_shots, a shallow folder. Safe to run while a measurement is running (copies only).
rem   17_room_shots.bat                    latest compare run that has a vlm__new_room folder
rem   17_room_shots.bat <compare time>     e.g. 17_room_shots.bat 1129_233822
setlocal
set ROOT=%~dp0..\..
set DST=%ROOT%\results\room_shots
if not exist "%DST%" mkdir "%DST%"
powershell -NoProfile -Command ^
  "$runs = Get-ChildItem '%ROOT%\results\compare' -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'eval\vlm__new_room__p1s1__fixed0\images') } | Sort-Object Name;" ^
  "if ('%~1' -ne '') { $runs = $runs | Where-Object { $_.Name -eq '%~1' } };" ^
  "$run = $runs | Select-Object -Last 1; if (-not $run) { Write-Host 'no new_room VLM run found'; exit 1 };" ^
  "Write-Host ('run ' + $run.Name);" ^
  "foreach ($r in 0..5) { $src = Join-Path $run.FullName ('eval\vlm__new_room__p1s1__fixed0\images\eval_new_room_s1_r{0:D2}e0000' -f $r);" ^
  "  Get-ChildItem -Path $src -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^d000_' } |" ^
  "  ForEach-Object { Copy-Item $_.FullName (Join-Path '%DST%' (('room{0}_' -f $r) + $_.Name)) } }"
dir /b "%DST%"
pause
