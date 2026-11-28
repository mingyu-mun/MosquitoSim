@echo off
rem Trial run: VLM planner (Qwen3-VL-4B) + Unity Editor evaluation, GPU memory logged.
rem   Open the Unity project first (not in Play). Then double-click this file.
rem   7_vlm_trial.bat              4B model, stage 2, val, 8 episodes
rem   7_vlm_trial.bat mock         no model (pipeline check only)
setlocal
set BACKEND=transformers
if /I "%1"=="mock" set BACKEND=mock
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0vlm_trial.ps1" -Backend %BACKEND%
pause
