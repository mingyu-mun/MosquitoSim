# Six planner conditions on the same rooms and starts (11/29), one after another in the Unity Editor.
#   16 rooms x 3 episodes each: fixed_layout=1 keeps each room (and its human) from episode 0 and changes only
#   the mosquito's start. Strong human, 90 s, short alerts, latency 0 (the planner's thinking time is not charged).
# Usage (from 8_compare.bat): compare.ps1 [-Conditions "fixed,nearest,..."] [-Episodes 48] [-EvalSeed 1]
# The Unity Editor must be open (not in Play); Scene / Game windows minimized helps the VLM's speed.
param(
  [string]$Conditions = "fixed,nearest,rule_masked,rule_oracle,vlm_noimg,vlm",
  [int]$Episodes = 48,
  [int]$Rooms = 16,
  [int]$Stage = 2,
  [string]$Split = "val",
  [int]$EvalSeed = 1,
  [string]$Policy = "policies\stage2_collision\Mosquito_s1.onnx",
  [string]$Params = "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1",
  [string]$Unity = "$env:USERPROFILE\Documents\MosquitoSim\Source\repos\MosquitoSim\unity",
  [int]$Timeout = 9000,   # s per condition; a slow VLM run with rules took over 3600 s (11/29)
  [int]$ImageSize = 448,
  # rules.txt the planner wrote for itself (rules.py), appended to its system prompt (11/29); "" = none
  [string]$Rules = "",
  # memory.json of the planner's own past decisions (memory.py), shown by situation (11/29); "" = none
  [string]$Memory = "",
  [string]$MemoryMode = "count",     # count | risk (memory.py)
  [switch]$MemoryAllRooms,           # rooms the memory never saw (new_room): do not leave out the same room id
  [switch]$MemoryCalmOnly            # 11/30: no memory when the hand moves or the alert starts
)
$ErrorActionPreference = "Continue"
$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
$Stamp = Get-Date -Format "MMdd_HHmmss"
$Out = Join-Path $Root "results\compare\$Stamp"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Log = Join-Path $Out "compare.txt"
function Say($m) { $line = "$(Get-Date -Format 'HH:mm:ss') $m"; Write-Host $line; Add-Content -Path $Log -Value $line -Encoding UTF8 }
function Health { try { return (Invoke-RestMethod -Uri "http://127.0.0.1:8008/health" -TimeoutSec 2) } catch { return $null } }
function Gpu { (& nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader,nounits 2>$null) -join " " }
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"

$PyPlan = Join-Path $Root ".venv-planner\Scripts\python.exe"
$PyEval = Join-Path $Root ".venv\Scripts\python.exe"
$PolicyPath = Join-Path $Root $Policy
$Status = Join-Path $Unity "AutoTest\status.txt"
foreach ($p in @($PyPlan, $PyEval, $PolicyPath, (Join-Path $Unity "AutoTest"))) { if (-not (Test-Path $p)) { Say "MISSING: $p"; exit 1 } }
Say "compare $Stamp  conditions [$Conditions]  episodes $Episodes / rooms $Rooms  stage $Stage $Split seed $EvalSeed  params [$Params]  image $ImageSize px  rules [$Rules]  memory [$Memory $MemoryMode$(if ($MemoryAllRooms) {' all-rooms'})$(if ($MemoryCalmOnly) {' calm-only'})]"
Say "Unity watcher: $((Get-Content $Status -Raw -Encoding UTF8).Trim())"
# 11/29: only one comparison at a time (two at once fight over the Editor, the port and the GPU)
$Lock = Join-Path $Root "results\compare\running.lock"
if (Test-Path $Lock) {
  $other = (Get-Content $Lock -ErrorAction SilentlyContinue | Select-Object -First 1)
  if ($other -and (Get-Process -Id ([int]$other) -ErrorAction SilentlyContinue)) { Say "FAILED: another comparison is running (process $other); wait for it or close it"; exit 1 }
}
Set-Content -Path $Lock -Value $PID
# 11/29: an Editor that is closed (or a request it never picked up) makes evaluate.py time out after 60 s
if (-not (Get-Process -Name "Unity" -ErrorAction SilentlyContinue)) { Say "FAILED: the Unity Editor is not running; open the project and run again"; exit 1 }
$Req = Join-Path $Unity "AutoTest\request.txt"
if (Test-Path $Req) { Say "FAILED: $Req is still there (the Editor did not pick up an earlier request); delete it, check the Editor, run again"; exit 1 }
$Active = Join-Path $Unity "AutoTest\active.txt"
if (Test-Path $Active) { Say "FAILED: the Editor is in Play for an earlier request ($Active); stop Play in the Editor, delete $Active and any request.txt, run again"; exit 1 }

$GpuCsv = Join-Path $Out "gpu.csv"
$GpuProc = Start-Process -FilePath "nvidia-smi" -WindowStyle Hidden -PassThru `
  -ArgumentList "--query-gpu=timestamp,memory.used,memory.total,utilization.gpu,temperature.gpu,clocks.sm,clocks.max.sm,power.draw,power.limit,clocks_throttle_reasons.active --format=csv,nounits -l 2 -f `"$GpuCsv`""
$Server = $null

foreach ($cond in ($Conditions -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
  if ($cond -like "vlm*" -and (Health)) { Say "WARNING: a planner server was already running; its rules may differ: $((Health) | ConvertTo-Json -Compress)" }
  if ($cond -like "vlm*" -and -not (Health)) {
    $sargs = @("-u", "`"$Root\python\planner_server\server.py`"", "--backend", "transformers",
               "--model", "`"$Root\models\Qwen3-VL-4B-Instruct`"", "--warmup", "2")
    if ($Rules) {
      if (-not (Test-Path $Rules)) { Say "MISSING rules: $Rules"; break }
      $sargs += @("--rules", "`"$((Resolve-Path $Rules).Path)`"")
      Copy-Item $Rules (Join-Path $Out "rules_used.txt")
    }
    if ($Memory) {
      if (-not (Test-Path $Memory)) { Say "MISSING memory: $Memory"; break }
      $sargs += @("--memory", "`"$((Resolve-Path $Memory).Path)`"", "--memory-mode", $MemoryMode)
      if ($MemoryAllRooms) { $sargs += "--memory-all-rooms" }
      if ($MemoryCalmOnly) { $sargs += "--memory-calm-only" }
      Copy-Item $Memory (Join-Path $Out "memory_used.json")
    }
    $Server = Start-Process -FilePath $PyPlan -WindowStyle Minimized -PassThru -ArgumentList $sargs `
      -RedirectStandardOutput (Join-Path $Out "server_out.txt") -RedirectStandardError (Join-Path $Out "server_err.txt")
    $t = 0; while (-not (Health) -and $t -lt 300 -and -not $Server.HasExited) { Start-Sleep 2; $t += 2 }
    if (-not (Health)) { Say "FAILED: planner server did not come up (server_err.txt)"; break }
    Say "planner server up after $t s  (GPU MiB, %: $(Gpu))"
  }
  $eargs = @("-u", "`"$Root\python\evaluation\evaluate.py`"", "--policy", "`"$PolicyPath`"", "--stage", $Stage,
             "--split", $Split, "--condition", $cond, "--episodes", $Episodes, "--rooms", $Rooms,
             "--eval-seed", $EvalSeed, "--latency", "fixed:0", "--image-size", $ImageSize, "--out", "`"$Out\eval`"")
  foreach ($kv in ($Params -split "\s+" | Where-Object { $_ })) { $eargs += @("--param", $kv) }
  $Eval = Start-Process -FilePath $PyEval -ArgumentList $eargs -WindowStyle Minimized -PassThru -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $Out "eval_$cond.txt") -RedirectStandardError (Join-Path $Out "eval_${cond}_err.txt")
  $null = $Eval.Handle
  Start-Sleep -Seconds 4
  "id=compare_${Stamp}_$cond`nrefresh=true`nduration=$Timeout`ntime_scale=20`n" | Out-File -Encoding ascii (Join-Path $Unity "AutoTest\request.txt")
  $t0 = Get-Date
  Say "$cond started"
  while (-not $Eval.HasExited -and ((Get-Date) - $t0).TotalSeconds -lt $Timeout) { Start-Sleep -Seconds 5 }
  if (-not $Eval.HasExited) { Say "$cond still running after $Timeout s: stopped"; Stop-Process -Id $Eval.Id -ErrorAction SilentlyContinue }
  $last = Get-Content (Join-Path $Out "eval_$cond.txt") -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -Last 1
  Say ("{0} done in {1:N0} s, exit {2}: {3}  (GPU MiB, %: {4})" -f $cond, ((Get-Date) - $t0).TotalSeconds, $Eval.ExitCode, $last, (Gpu))
  # The Editor leaves Play when Python closes the connection; wait for that before the next condition.
  $w = 0
  while ($w -lt 120) {
    $s = Get-Content $Status -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if ($s -and $s -notmatch "playing" -and $s -notmatch "refreshing" -and -not (Test-Path (Join-Path $Unity "AutoTest\request.txt"))) { break }
    Start-Sleep -Seconds 2; $w += 2
  }
  Start-Sleep -Seconds 3
}

Stop-Process -Id $GpuProc.Id -ErrorAction SilentlyContinue
# A few planner images per VLM condition, copied to a shallow folder so they are easy to open and check
foreach ($d in (Get-ChildItem -Path (Join-Path $Out "eval") -Directory -Filter "vlm*" -ErrorAction SilentlyContinue)) {
  $dst = Join-Path $Out ("sample_images\" + $d.Name.Split("__")[0])
  New-Item -ItemType Directory -Force -Path $dst | Out-Null
  Get-ChildItem -Path $d.FullName -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^d00[01]_.*\.png$' } | Select-Object -First 10 |
    ForEach-Object { Copy-Item $_.FullName (Join-Path $dst ($_.Directory.Name + "_" + $_.Name)) }
}
if ($Server) { Stop-Process -Id $Server.Id -ErrorAction SilentlyContinue; Say "planner server stopped" }
# Success per condition from the episode tables
Get-ChildItem -Path (Join-Path $Out "eval") -Recurse -Filter "episodes.csv" -ErrorAction SilentlyContinue | ForEach-Object {
  $rows = Import-Csv $_.FullName -Encoding UTF8
  $n = @($rows).Count
  $ok = @($rows | Where-Object { $_.success -eq "True" }).Count
  $caught = @($rows | Where-Object { $_.caught -eq "True" }).Count
  $to = @($rows | Where-Object { $_.timeout -eq "True" }).Count
  Say ("{0}: success {1}/{2}, caught {3}, timeout {4}" -f $_.Directory.Name, $ok, $n, $caught, $to)
}
Say "done: $Out"
Remove-Item $Lock -ErrorAction SilentlyContinue
