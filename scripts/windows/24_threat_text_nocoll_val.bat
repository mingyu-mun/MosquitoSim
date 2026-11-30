@echo off
rem 11/30: as 23_threat_text_val.bat but without collision calls (collision_event=0). In run 1130_120009 the
rem collision call told the text-only planner nothing, so it switched S1 <-> S2 every 3 s against the same obstacle
rem and no skin ever timed out (16 timeouts). Without the call, a blocked skin times out after 8 s and is marked.
rem val, 48 episodes, random / nearest / improved rule first. About 25-35 min. Unity Editor open, not in Play.
setlocal
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1 collision_event=0 threat_events=1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions "fixed,nearest,rule_oracle,vlm_noimg" -ImageSize 336 -Params "%PARAMS%"
echo done
pause
