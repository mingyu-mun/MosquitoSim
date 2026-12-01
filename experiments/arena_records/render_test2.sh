#!/usr/bin/env bash
# Short render check: mock planner, 2 episodes, compare graphics APIs. Args: TAG "UNITY ARGS" PORTBASE
R=~/MosquitoSim; TAG=$1; UA=$2; PB=${3:-9900}
OUT=~/arena/render_test/$TAG; rm -rf $OUT; mkdir -p $OUT
export PATH="$HOME/vgl/root/opt/VirtualGL/bin:$PATH" LD_LIBRARY_PATH="$HOME/vgl/root/usr/lib"
$R/.venv-planner/bin/python $R/python/planner_server/server.py --backend mock --port $PB > $OUT/server.txt 2>&1 &
SP=$!; sleep 3
export MOSQ_UNITY_ARGS="$UA -screen-width 640 -screen-height 480 -screen-fullscreen 0 -logFile $OUT/player.log" MOSQ_UNITY_TIMEOUT=300
cd $R; timeout 600 xvfb-run -a -s "-screen 0 800x600x24" ${VGL:-vglrun -d egl} $R/.venv/bin/python python/evaluation/evaluate.py --env ${BUILD:-$R/builds/linux/MosquitoSim.x86_64} --port $((PB+5)) --planner-url http://127.0.0.1:$PB --policy $R/policies/stage2_collision/Mosquito_s1.onnx --stage 2 --split val --condition ${COND:-vlm} --episodes 2 --rooms 2 --eval-seed 1 --latency fixed:0 --image-size 336 --out $OUT/eval --param human_strict=1 --param episode_seconds=20 --param fixed_layout=1 --param mark_mosquito=1 > $OUT/eval.txt 2>&1
echo "exit $?"; kill $SP; tail -2 $OUT/eval.txt
