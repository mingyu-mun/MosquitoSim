#!/usr/bin/env bash
# Linux server version of the desktop stage 2 run (local stage2_run_w.ps1, 11/30): continue from the stage 1
# policies, train 1M steps (checkpoints every 50k), then the direct subgoal checks (val, eval seeds 1-3 x 30)
# for APPROACH / HIDE / MOVE_TO / EVADE at 0 / 200k / 1M, and the rule planners at 1M.
# Training and checks need no images, so everything runs with --no-graphics (no Xvfb / VirtualGL).
# Seeds run in parallel (each 4 Unity envs).
#
#   scripts/linux/train_stage2.sh [options]
#     -x PREFIX   run name prefix (default s2hc2)        -> results/<PREFIX>_s<seed>, results/<PREFIX>_eval
#     -c CONFIG   trainer config (default configs/exp/<PREFIX>.yaml)
#     -i INIT     stage 1 run prefix (default t_h2_seg_rule50_s) -> results/<INIT><seed>
#     -s SEEDS    comma list (default 1,2,3)
#     -p PORT     port base (default 20005); seed s uses PORT+100*s (training) and PORT+100*s+50 (checks)
#     -d DEVICE   torch device for training (default cpu, as on the desktop)
#     -e ENVS     Unity envs per seed (default 4)
#     -T          train only, skip the checks
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PREFIX=s2hc2; CONFIG=""; INIT=t_h2_seg_rule50_s; SEEDS=1,2,3; PB=20005; DEVICE=cpu; ENVS=4; CHECKS=1
while getopts "x:c:i:s:p:d:e:T" o; do case $o in
  x) PREFIX=$OPTARG;; c) CONFIG=$OPTARG;; i) INIT=$OPTARG;; s) SEEDS=$OPTARG;; p) PB=$OPTARG;;
  d) DEVICE=$OPTARG;; e) ENVS=$OPTARG;; T) CHECKS=0;; *) exit 2;; esac; done
CONFIG=${CONFIG:-configs/exp/$PREFIX.yaml}
cd "$ROOT"
PY="$ROOT/.venv/bin/python"; LEARN="$ROOT/.venv/bin/mlagents-learn"; BUILD="$ROOT/builds/linux/MosquitoSim.x86_64"
LOGDIR="$ROOT/logs/$PREFIX"; mkdir -p "$LOGDIR"
STATUS="$LOGDIR/status.txt"
say() { echo "$(date '+%m-%d %H:%M:%S') $*" | tee -a "$STATUS"; }
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 MOSQ_UNITY_ARGS="" MOSQ_UNITY_TIMEOUT=120
for p in "$PY" "$LEARN" "$BUILD" "$CONFIG"; do [ -e "$p" ] || { say "NOT STARTED: missing $p"; exit 1; }; done
chmod +x "$BUILD"
IFS=',' read -ra SS <<< "$SEEDS"
for s in "${SS[@]}"; do
  [ -f "results/$INIT$s/Mosquito.onnx" ] || { say "NOT STARTED: stage 1 policy results/$INIT$s missing"; exit 1; }
done
say "stage 2 run $PREFIX ($CONFIG, init ${INIT}N, seeds $SEEDS, $ENVS envs each, torch $DEVICE)"

nearest() {  # checkpoint onnx closest to a step count
  ls "$1"/Mosquito-*.onnx 2>/dev/null | awk -v t="$2" -F'[-.]' '{d=$(NF-1)-t; if(d<0)d=-d; print d, $0}' \
    | sort -n | head -1 | cut -d' ' -f2-
}
probe() {  # onnx tag seed port
  for sg in APPROACH HIDE MOVE_TO EVADE; do for es in 1 2 3; do
    "$PY" python/evaluation/evaluate.py --env "$BUILD" --port "$4" --policy "$1" --stage 2 --split val \
      --condition probe --probe-subgoal $sg --eval-seed $es --policy-seed "$3" --episodes 30 \
      --out "results/${PREFIX}_eval/$2/probe" > "$LOGDIR/probe_$2_s$3_${sg}_e$es.txt" 2>&1 \
      || say "  probe $2 s$3 $sg e$es exit $?"
  done; done
}
one_seed() {
  local s=$1 run="${PREFIX}_s$1" port=$((PB + 100 * $1))
  local onnx="results/$run/Mosquito.onnx"
  if [ ! -f "$onnx" ]; then
    local mode=(--force --initialize-from "$INIT$s")
    [ -d "results/$run" ] && mode=(--resume)
    say "training started: $run (${mode[*]})"
    # mlagents 1.1.0 + --torch-device cpu still puts some tensors on a visible GPU; hide the GPUs for cpu.
    local cvd=""; [ "$DEVICE" = cpu ] || cvd="${CUDA_VISIBLE_DEVICES-}"
    CUDA_VISIBLE_DEVICES="$cvd" "$LEARN" "$CONFIG" --run-id "$run" --seed "$s" --env "$BUILD" --no-graphics --time-scale 20 \
      --num-envs "$ENVS" --base-port "$port" --torch-device "$DEVICE" "${mode[@]}" > "$LOGDIR/train_$run.txt" 2>&1
    say "training ended: $run (exit $?, onnx $([ -f "$onnx" ] && echo yes || echo no))"
  else say "$run already trained, skipping"; fi
  [ -f "$onnx" ] && [ $CHECKS = 1 ] || return
  local c200; c200=$(nearest "results/$run/Mosquito" 200000)
  say "  $run checks started (200k -> ${c200##*/})"
  local cp=$((port + 50))
  probe "results/$INIT$s/Mosquito.onnx" k0 "$s" $cp
  [ -n "$c200" ] && probe "$c200" k200 "$s" $cp
  probe "$onnx" k1000 "$s" $cp
  for cond in fixed nearest rule_masked rule_oracle; do
    local log="$LOGDIR/plan_${run}_$cond.txt"
    "$PY" python/evaluation/evaluate.py --env "$BUILD" --port $cp --policy "$onnx" --stage 2 --split val \
      --condition $cond --eval-seed 1 --policy-seed "$s" --episodes 30 --out "results/${PREFIX}_eval/k1000/plan" > "$log" 2>&1
    say "  $run $cond/val: $(grep -oE '[0-9]+/[0-9]+ success' "$log" | tail -1)"
  done
  say "checks done: $run"
}
for s in "${SS[@]}"; do one_seed "$s" & sleep 5; done
wait
if [ $CHECKS = 1 ]; then
  for tag in k0 k200 k1000; do
    "$PY" python/evaluation/metrics.py "results/${PREFIX}_eval/$tag/probe" --probe > "$LOGDIR/summary_$tag.txt" 2>&1
    grep "policies=" "$LOGDIR/summary_$tag.txt" | sed "s/^/  $tag | /;s/  */ /g" | tee -a "$STATUS"
  done
fi
say "stage 2 run $PREFIX finished"
