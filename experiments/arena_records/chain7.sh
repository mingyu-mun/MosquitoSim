#!/usr/bin/env bash
# Holi-Spatial (12/01): download, perception probe v2 + vision probe on the same 176 / 48 scenes, then planner runs.
cd ~/arena
PY=~/MosquitoSim/.venv-planner/bin/python; M=~/arena/models/HoliSpatial-8B
$PY -c "from huggingface_hub import snapshot_download as s; s('Holi-Spatial/HoliSpatial-2M-QA-Qwen3-VL-8B', local_dir='$M')" > holi_dl.log 2>&1 || { echo "download failed" > chain7.done; exit 1; }
ls $M >> holi_dl.log
R=probe_states/new/eval/vlm__val__p1s1__fixed0
CUDA_VISIBLE_DEVICES=0 PYTHONUTF8=1 $PY repo/python/planner_server/probe_perception2.py --run $R --model $M --out probe_perception2/holi > pp2_holi.log 2>&1 &
CUDA_VISIBLE_DEVICES=1 PYTHONUTF8=1 $PY ed/python/planner_server/probe_vision.py --run $R --model $M --out probe_vision/holi_new > probe_vision_holi.log 2>&1 &
wait
NB=/home/stadymoon/arena/build_new/Linux/MosquitoSim.x86_64
python3 repo/scripts/arena/candidates.py --names M3,I27,I28,T00,T21,T01 --seeds 1 --build $NB --model $M > jobs_holi.json
python3 repo/scripts/arena/arena_run.py --jobs jobs_holi.json --out ~/arena/runs/H1 --slots 0,1,2 > h1.log 2>&1
echo done > chain7.done
