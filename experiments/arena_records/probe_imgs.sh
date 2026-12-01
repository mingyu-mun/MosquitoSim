#!/usr/bin/env bash
# Planner states with images for the vision probe: mock planner (no model), val seed 1, 48 episodes, both builds.
R=~/MosquitoSim
export PATH="$HOME/vgl/root/opt/VirtualGL/bin:$PATH" LD_LIBRARY_PATH="$HOME/vgl/root/usr/lib"
run() { TAG=$1; B=$2; PB=$3; OUT=~/arena/probe_states/$TAG; rm -rf $OUT; mkdir -p $OUT
  $R/.venv-planner/bin/python ~/arena/repo/python/planner_server/server.py --backend mock --port $PB > $OUT/server.txt 2>&1 &
  SP=$!; sleep 3
  MOSQ_UNITY_ARGS="-force-glcore -screen-width 640 -screen-height 480 -screen-fullscreen 0 -logFile $OUT/player.log" MOSQ_UNITY_TIMEOUT=300 \
  timeout 1800 xvfb-run -a -s "-screen 0 800x600x24" vglrun -d egl $R/.venv/bin/python ~/arena/repo/python/evaluation/evaluate.py --env $B --port $((PB+5)) --planner-url http://127.0.0.1:$PB --policy $R/policies/stage2_collision/Mosquito_s1.onnx --stage 2 --split val --condition vlm --episodes 48 --rooms 16 --eval-seed 1 --latency fixed:0 --image-size 336 --out $OUT/eval --param human_strict=1 --param alert_lethal=0 --param episode_seconds=90 --param alert_min=1.5 --param alert_max=2.5 --param fixed_layout=1 --param mark_mosquito=1 > $OUT/eval.txt 2>&1
  echo "$TAG exit $?"; kill $SP; tail -1 $OUT/eval.txt; }
run old $R/builds/linux/MosquitoSim.x86_64 9960
run new ~/arena/build_new/Linux/MosquitoSim.x86_64 9980
