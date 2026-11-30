#!/usr/bin/env bash
# Linux server version of scripts/windows/compare.ps1 (11/30): the same planner comparison, but with the Linux
# player build (no Unity Editor) under a virtual display (xvfb-run + VirtualGL for the GPU), so several runs can go in parallel, one per GPU.
#
#   scripts/linux/compare.sh [options]
#     -c CONDITIONS   comma list (default "vlm"); fixed,nearest,rule_masked,rule_oracle,vlm_noimg,vlm
#     -g GPU          GPU index for the planner model (default 0)
#     -p PORTBASE     ports: planner PORTBASE, Unity PORTBASE+5 (default 8008; use 8108, 8208 for parallel runs)
#     -s SPLIT        val | familiar | new_room ... (default val)
#     -n EPISODES     default 48 (16 rooms x 3 starts)
#     -i IMAGE        image size (default 336)
#     -v VARIANT      prompt variant: "" | rules | lessons (MOSQ_PROMPT_VARIANT)
#     -l FILE         lessons file (MOSQ_LESSONS_FILE, with -v lessons)
#     -m MODEL        model folder (default models/Qwen3-VL-4B-Instruct)
#     -t TAG          name added to the output folder
# Params as on Windows: strong human, 90 s, short alerts, fixed layout, red M on the mosquito; latency 0.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CONDITIONS="vlm"; GPU=0; PB=8008; SPLIT=val; EPISODES=48; ROOMS=16; IMAGE=336; VARIANT=""; LESSONS=""; TAG=""
MODEL="$ROOT/models/Qwen3-VL-4B-Instruct"
POLICY="$ROOT/policies/stage2_collision/Mosquito_s1.onnx"
BUILD="$ROOT/builds/linux/MosquitoSim.x86_64"
PARAMS="human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1"
while getopts "c:g:p:s:n:i:v:l:m:t:" o; do case $o in
  c) CONDITIONS=$OPTARG;; g) GPU=$OPTARG;; p) PB=$OPTARG;; s) SPLIT=$OPTARG;; n) EPISODES=$OPTARG;;
  i) IMAGE=$OPTARG;; v) VARIANT=$OPTARG;; l) LESSONS=$OPTARG;; m) MODEL=$OPTARG;; t) TAG=$OPTARG;; *) exit 2;; esac; done
STAMP=$(date +%m%d_%H%M%S)
OUT="$ROOT/results/compare/${STAMP}${TAG:+_$TAG}"
mkdir -p "$OUT"
LOG="$OUT/compare.txt"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$LOG"; }
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 MOSQ_PROMPT_VARIANT="$VARIANT" MOSQ_LESSONS_FILE="$LESSONS"
# GPU rendering without an X server or root: Xvfb for the window, VirtualGL (EGL back end) sends OpenGL to the GPU.
# VirtualGL is the .deb unpacked into $VGL_ROOT (dpkg -x virtualgl_3.1.1_amd64.deb ~/vgl/root). Without it: software rendering.
VGL_ROOT="${VGL_ROOT:-$HOME/vgl/root}"
VGLRUN=()
if [ -x "$VGL_ROOT/opt/VirtualGL/bin/vglrun" ]; then
  export PATH="$VGL_ROOT/opt/VirtualGL/bin:$PATH" LD_LIBRARY_PATH="$VGL_ROOT/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  VGLRUN=(vglrun -d "${VGL_DISPLAY:-egl}")
fi
export MOSQ_UNITY_ARGS="${MOSQ_UNITY_ARGS:--force-glcore -screen-width 640 -screen-height 480 -screen-fullscreen 0 -logFile $OUT/player.log}"
export MOSQ_UNITY_TIMEOUT="${MOSQ_UNITY_TIMEOUT:-600}"
PPORT=$PB; UPORT=$((PB + 5))
for p in "$ROOT/.venv/bin/python" "$ROOT/.venv-planner/bin/python" "$POLICY" "$BUILD"; do
  [ -e "$p" ] || { say "MISSING: $p"; exit 1; }; done
chmod +x "$BUILD"
say "rendering: ${VGLRUN[*]:-software (no VirtualGL)}"
say "compare $STAMP  [$CONDITIONS]  $EPISODES episodes / $ROOMS rooms  split $SPLIT  image $IMAGE  gpu $GPU  ports $PPORT/$UPORT  prompt [$VARIANT] ${LESSONS:+lessons $LESSONS}"
echo "$VARIANT $SPLIT ${LESSONS}" > "$OUT/prompt_variant.txt"
nvidia-smi -i "$GPU" --query-gpu=timestamp,memory.used,utilization.gpu --format=csv,nounits -l 2 -f "$OUT/gpu.csv" &
GPUPID=$!
SERVER=""
health() { curl -s -m 2 "http://127.0.0.1:$PPORT/health" >/dev/null; }
IFS=',' read -ra CONDS <<< "$CONDITIONS"
for cond in "${CONDS[@]}"; do
  if [[ $cond == vlm* ]] && ! health; then
    CUDA_VISIBLE_DEVICES=$GPU "$ROOT/.venv-planner/bin/python" -u "$ROOT/python/planner_server/server.py" \
      --backend transformers --model "$MODEL" --warmup 2 --port "$PPORT" > "$OUT/server_out.txt" 2> "$OUT/server_err.txt" &
    SERVER=$!
    t=0; while ! health && [ $t -lt 600 ] && kill -0 $SERVER 2>/dev/null; do sleep 2; t=$((t + 2)); done
    health || { say "FAILED: planner server did not come up (server_err.txt)"; break; }
    say "planner server up after $t s"
  fi
  args=(-u "$ROOT/python/evaluation/evaluate.py" --env "$BUILD" --port "$UPORT" --planner-url "http://127.0.0.1:$PPORT"
        --policy "$POLICY" --stage 2 --split "$SPLIT" --condition "$cond" --episodes "$EPISODES" --rooms "$ROOMS"
        --eval-seed 1 --latency fixed:0 --image-size "$IMAGE" --out "$OUT/eval")
  for kv in $PARAMS; do args+=(--param "$kv"); done
  say "$cond started"
  t0=$(date +%s)
  (cd "$ROOT" && xvfb-run -a -s "-screen 0 800x600x24" "${VGLRUN[@]}" "$ROOT/.venv/bin/python" "${args[@]}") \
    > "$OUT/eval_$cond.txt" 2> "$OUT/eval_${cond}_err.txt"
  rc=$?
  say "$cond done in $(( $(date +%s) - t0 )) s, exit $rc: $(tail -1 "$OUT/eval_$cond.txt")"
done
[ -n "$SERVER" ] && kill $SERVER 2>/dev/null && say "planner server stopped"
kill $GPUPID 2>/dev/null
"$ROOT/.venv/bin/python" - "$OUT" <<'PY' | tee -a "$LOG"
import csv, pathlib, sys
for f in sorted(pathlib.Path(sys.argv[1], "eval").rglob("episodes.csv")):
    rows = list(csv.DictReader(open(f, encoding="utf-8")))
    n = len(rows); c = lambda k: sum(r[k] == "True" for r in rows)
    print(f"{f.parent.name}: success {c('success')}/{n}, caught {c('caught')}, timeout {c('timeout')}")
PY
say "done: $OUT"
