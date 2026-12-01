#!/usr/bin/env bash
cd ~/arena
PY=~/MosquitoSim/.venv-planner/bin/python; R=probe_states/new/eval/vlm__val__p1s1__fixed0
CUDA_VISIBLE_DEVICES=0 PYTHONUTF8=1 $PY repo/python/planner_server/probe_perception2.py --run $R --model ~/MosquitoSim/models/Qwen3-VL-4B-Instruct --out probe_perception2/4b > pp2_4b.log 2>&1 &
CUDA_VISIBLE_DEVICES=1 PYTHONUTF8=1 $PY repo/python/planner_server/probe_perception2.py --run $R --model ~/arena/models/Qwen3-VL-8B-Instruct --out probe_perception2/8b > pp2_8b.log 2>&1 &
wait
echo done > pp2.done
