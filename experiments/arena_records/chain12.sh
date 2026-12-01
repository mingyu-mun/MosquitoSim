#!/usr/bin/env bash
# Rules quiz for every planner model, right after the own-memory evaluation (one model per GPU at a time).
cd ~/arena
until [ -f chain11.done ]; do sleep 60; done
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm
PY=~/MosquitoSim/.venv-planner/bin/python; MD=~/arena/models
i=0
for m in qwen3vl-4b:$HOME/MosquitoSim/models/Qwen3-VL-4B-Instruct qwen3vl-8b:$MD/Qwen3-VL-8B-Instruct holi-8b:$MD/HoliSpatial-8B \
         gskill-qwen3-4b:$MD/gskill-qwen3-4b qwen3-4b-2507:$MD/qwen3-4b-2507 agentlm-7b:$MD/agentlm-7b \
         cosmos-reason1-7b:$MD/cosmos-reason1-7b qwen2.5-vl-7b:$MD/qwen2.5-vl-7b; do
  tag=${m%%:*}; path=${m#*:}
  CUDA_VISIBLE_DEVICES=$((i % 3)) PYTHONUTF8=1 $PY repo/python/planner_server/rules_quiz.py --model $path --out rules_quiz/$tag > rules_quiz_$tag.log 2>&1 &
  i=$((i+1)); [ $((i % 3)) -eq 0 ] && wait
done
wait
echo done > chain12.done
