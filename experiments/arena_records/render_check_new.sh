#!/usr/bin/env bash
# Render check of the new build: mock planner (no GPU memory), 32 episodes (two per room), images kept.
R=~/MosquitoSim; B=~/arena/build_new/Linux/MosquitoSim.x86_64; OUT=~/arena/render_test/new; PB=9900
rm -rf $OUT; mkdir -p $OUT
export PATH="$HOME/vgl/root/opt/VirtualGL/bin:$PATH" LD_LIBRARY_PATH="$HOME/vgl/root/usr/lib"
$R/.venv-planner/bin/python ~/arena/repo/python/planner_server/server.py --backend mock --port $PB > $OUT/server.txt 2>&1 &
SP=$!; sleep 3
export MOSQ_UNITY_ARGS="-force-glcore -screen-width 640 -screen-height 480 -screen-fullscreen 0 -logFile $OUT/player.log" MOSQ_UNITY_TIMEOUT=300
cd ~/arena/repo; timeout 900 xvfb-run -a -s "-screen 0 800x600x24" vglrun -d egl $R/.venv/bin/python python/evaluation/evaluate.py --env $B --port $((PB+5)) --planner-url http://127.0.0.1:$PB --policy $R/policies/stage2_collision/Mosquito_s1.onnx --stage 2 --split val --condition vlm --episodes 32 --rooms 16 --eval-seed 1 --latency fixed:0 --image-size 336 --out $OUT/eval --param human_strict=1 --param alert_lethal=0 --param episode_seconds=90 --param alert_min=1.5 --param alert_max=2.5 --param fixed_layout=1 --param mark_mosquito=1 --param collision_event=0 --param threat_events=1 > $OUT/eval.txt 2>&1
echo "exit $?"; kill $SP; tail -1 $OUT/eval.txt; grep -i "PrimitiveMaterial\|URP Lit" $OUT/player.log | head -3
