# One-click trial: VLM planner server + Unity Editor evaluation, with GPU memory logged throughout.
# Usage (from 7_vlm_trial.bat): vlm_trial.ps1 [-Backend transformers|mock] [-Episodes 8] [-Stage 2] [-Split val]
#   [-Policy policies\stage2_collision\Mosquito_s1.onnx] [-Unity <Unity project folder>]
# The Unity Editor must be open with the AutoTest watcher (not in Play). This script writes
# AutoTest\request.txt so the Editor presses Play by itself. Results: results\vlm_trial\<time>\
param(
  [string]$Backend = "transformers",
  [int]$Episodes = 8,
  [int]$Stage = 2,
  [string]$Split = "val",
  [string]$Policy = "policies\stage2_collision\Mosquito_s1.onnx",
  [string]$Unity = "$env:USERPROFILE\Documents\MosquitoSim\Source\repos\MosquitoSim\unity",
  [int]$PlayTimeout = 1500,
  [string]$Latency = "fixed:0",
  # strong human, 90 s episodes, short alerts (11/29 evaluation setting); "" for the code defaults
  [string]$Params = "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5"
)
$ErrorActionPreference = "Continue"
$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
$Stamp = Get-Date -Format "MMdd_HHmmss"
$Out = Join-Path $Root "results\vlm_trial\$Stamp"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Log = Join-Path $Out "trial.txt"
function Say($m) { $line = "$(Get-Date -Format 'HH:mm:ss') $m"; Write-Host $line; Add-Content -Path $Log -Value $line }
function Gpu($tag) {
  $q = & nvidia-smi --query-gpu=memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits 2>$null
  Say "GPU [$tag] used,total MiB / util %: $q"
  & nvidia-smi 2>&1 | Out-File -Encoding ascii (Join-Path $Out "nvidia_smi_$tag.txt")
}
function Health {
  try { return (Invoke-RestMethod -Uri "http://127.0.0.1:8008/health" -TimeoutSec 2) } catch { return $null }
}

Say "trial $Stamp  backend $Backend  stage $Stage  split $Split  episodes $Episodes  policy $Policy  latency $Latency  params [$Params]"
$PyPlan = Join-Path $Root ".venv-planner\Scripts\python.exe"
$PyEval = Join-Path $Root ".venv\Scripts\python.exe"
$PolicyPath = Join-Path $Root $Policy
foreach ($p in @($PyPlan, $PyEval, $PolicyPath, (Join-Path $Unity "AutoTest"))) {
  if (-not (Test-Path $p)) { Say "MISSING: $p"; exit 1 }
}
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"
$Status = Join-Path $Unity "AutoTest\status.txt"
if (Test-Path $Status) { Say "Unity watcher: $((Get-Content $Status -Raw).Trim())" }

# 1. GPU log every second for the whole trial
$GpuCsv = Join-Path $Out "gpu.csv"
$GpuProc = Start-Process -FilePath "nvidia-smi" -WindowStyle Hidden -PassThru `
  -ArgumentList "--query-gpu=timestamp,memory.used,memory.total,utilization.gpu --format=csv,nounits -l 1 -f `"$GpuCsv`""
Start-Sleep -Seconds 2
Gpu "0_editor_idle"

# 2. Planner server
$Server = $null
if (Health) { Say "planner server already running: $((Health) | ConvertTo-Json -Compress)" }
else {
  $sargs = @("-u", "`"$Root\python\planner_server\server.py`"", "--backend", $Backend)
  if ($Backend -eq "transformers") { $sargs += @("--model", "`"$Root\models\Qwen3-VL-4B-Instruct`"", "--warmup", "2") }
  $Server = Start-Process -FilePath $PyPlan -ArgumentList $sargs -WindowStyle Minimized -PassThru `
    -RedirectStandardOutput (Join-Path $Out "server_out.txt") -RedirectStandardError (Join-Path $Out "server_err.txt")
  Say "planner server starting (pid $($Server.Id))"
  $t = 0
  while (-not (Health) -and $t -lt 300) { Start-Sleep -Seconds 2; $t += 2; if ($Server.HasExited) { break } }
  if (-not (Health)) { Say "FAILED: planner server did not come up (see server_err.txt)"; Stop-Process -Id $GpuProc.Id -ErrorAction SilentlyContinue; exit 1 }
  Say "planner server up after $t s: $((Health) | ConvertTo-Json -Compress)"
}
Start-Sleep -Seconds 3
Gpu "1_server_loaded"

# 3. Evaluation (listens on 5004 for the Editor)
$eargs = @("-u", "`"$Root\python\evaluation\evaluate.py`"", "--policy", "`"$PolicyPath`"", "--stage", $Stage, "--split", $Split,
           "--condition", "vlm", "--episodes", $Episodes, "--latency", $Latency, "--out", "`"$Out\eval`"")
foreach ($kv in ($Params -split "\s+" | Where-Object { $_ })) { $eargs += @("--param", $kv) }
$Eval = Start-Process -FilePath $PyEval -ArgumentList $eargs -WindowStyle Minimized -PassThru -WorkingDirectory $Root `
  -RedirectStandardOutput (Join-Path $Out "eval_out.txt") -RedirectStandardError (Join-Path $Out "eval_err.txt")
$null = $Eval.Handle  # keep the handle so ExitCode is readable after exit
Say "evaluate.py started (pid $($Eval.Id)); asking the Editor to press Play"
Start-Sleep -Seconds 4

# 4. Editor presses Play through the AutoTest watcher (the runner only observes; it ends Play after duration)
$Req = Join-Path $Unity "AutoTest\request.txt"
"id=vlm_trial_$Stamp`nrefresh=true`nduration=$PlayTimeout`ntime_scale=20`n" | Out-File -Encoding ascii $Req

# 5. Wait for the evaluation, GPU snapshot every 30 s
$t = 0; $n = 0
while (-not $Eval.HasExited -and $t -lt $PlayTimeout) {
  Start-Sleep -Seconds 5; $t += 5
  if ($t % 30 -eq 0) { $n++; Gpu ("2_playing_{0:00}" -f $n) }
}
if (-not $Eval.HasExited) { Say "evaluation still running after $PlayTimeout s: stopping it"; Stop-Process -Id $Eval.Id -ErrorAction SilentlyContinue }
else { Say "evaluation finished, exit code $($Eval.ExitCode), $t s" }

# 6. Summary
Stop-Process -Id $GpuProc.Id -ErrorAction SilentlyContinue
Start-Sleep -Seconds 1
if (Test-Path $GpuCsv) {
  $rows = Import-Csv $GpuCsv
  $col = ($rows[0].PSObject.Properties.Name | Where-Object { $_ -like "*memory.used*" })
  $tot = ($rows[0].PSObject.Properties.Name | Where-Object { $_ -like "*memory.total*" })
  $used = $rows | Where-Object { $_.$col } | ForEach-Object { [int]($_.$col.Trim()) }
  $m = $used | Measure-Object -Maximum -Minimum -Average
  Say ("GPU memory used MiB: min {0}, mean {1:N0}, max {2} of {3} ({4} samples)" -f $m.Minimum, $m.Average, $m.Maximum, $rows[0].$tot.Trim(), $m.Count)
}
# Copy the first decisions' images to a shallow folder so they are easy to open
$Samples = Join-Path $Out "sample_images"
New-Item -ItemType Directory -Force -Path $Samples | Out-Null
Get-ChildItem -Path (Join-Path $Out "eval") -Recurse -Filter "d00*_*.png" -ErrorAction SilentlyContinue |
  Select-Object -First 15 | ForEach-Object { Copy-Item $_.FullName (Join-Path $Samples ($_.Directory.Name + "_" + $_.Name)) }
# Planner response times (service_time) from the decision log
$Dec = Get-ChildItem -Path (Join-Path $Out "eval") -Recurse -Filter "decisions.jsonl" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($Dec) {
  $st = Get-Content $Dec.FullName -Encoding UTF8 | ForEach-Object { ($_ | ConvertFrom-Json).service_time } | Sort-Object
  if ($st) { Say ("planner service time s: n {0}, median {1:N2}, max {2:N2}" -f $st.Count, $st[[int]($st.Count / 2)], $st[-1]) }
}
if ($Server) {
  Say "stopping the planner server"
  Stop-Process -Id $Server.Id -ErrorAction SilentlyContinue
}
Say "done: $Out"
