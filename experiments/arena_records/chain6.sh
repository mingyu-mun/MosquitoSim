#!/usr/bin/env bash
# After the 8B runs: vision probe states (both builds), then the probe with 4B (old, new) and 8B (new).
cd ~/arena
until grep -q "all done" b8.log; do sleep 60; done
./probe_imgs.sh > probe_imgs.log 2>&1
PY=~/MosquitoSim/.venv-planner/bin/python
p() { CUDA_VISIBLE_DEVICES=$1 PYTHONUTF8=1 $PY ed/python/planner_server/probe_vision.py --run probe_states/$2/eval/vlm__val__p1s1__fixed0 --model $3 --out probe_vision/$4 > probe_vision_$4.log 2>&1; }
p 0 old ~/MosquitoSim/models/Qwen3-VL-4B-Instruct 4b_old &
p 1 new ~/MosquitoSim/models/Qwen3-VL-4B-Instruct 4b_new &
p 2 new ~/arena/models/Qwen3-VL-8B-Instruct 8b_new &
wait
echo done > chain6.done
