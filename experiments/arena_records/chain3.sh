#!/usr/bin/env bash
# Vision probe before / after the render fix (same states: val seed 1 first decisions), after the night chain.
cd ~/arena
until [ -f chain_r3.done ] && grep -q "^new exit" probe_imgs.log; do sleep 60; done
PY=~/MosquitoSim/.venv-planner/bin/python; M=~/MosquitoSim/models/Qwen3-VL-4B-Instruct
for t in old new; do
  g=$([ $t = old ] && echo 0 || echo 1)
  CUDA_VISIBLE_DEVICES=$g PYTHONUTF8=1 nohup $PY ed/python/planner_server/probe_vision.py --run probe_states/$t/eval/vlm__val__p1s1__fixed0 \
     --model $M --out probe_vision/$t > probe_vision_$t.log 2>&1 &
done
wait
echo done > probe_vision.done
