#!/usr/bin/env bash
# Own-experience memory per model (12/01): each model plays the familiar split (not val), its own statistics table is
# built, the model writes its own lessons from that table, then it is evaluated on val with (S) its statistics table
# and (W) its written lessons, both with short reasoning. Lenient reading on (strict compliance still logged).
cd ~/arena
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm
PY=~/MosquitoSim/.venv-planner/bin/python; MD=~/arena/models
NB=/home/stadymoon/arena/build_new/Linux/MosquitoSim.x86_64
MODELS="qwen3vl-4b:$HOME/MosquitoSim/models/Qwen3-VL-4B-Instruct gskill-qwen3-4b:$MD/gskill-qwen3-4b qwen3-4b-2507:$MD/qwen3-4b-2507 agentlm-7b:$MD/agentlm-7b cosmos-reason1-7b:$MD/cosmos-reason1-7b qwen2.5-vl-7b:$MD/qwen2.5-vl-7b"
export MODELS NB
# 1) experience on familiar: the plain planner (original instruction, text), seeds 1-2
python3 - <<'PY'
import json, os
jobs=[]
for m in os.environ["MODELS"].split():
    tag, path = m.split(":", 1)
    for s in (1, 2):
        jobs.append({"name": f"X_{tag}", "cfg": {"lang": "ko", "lenient": True}, "condition": "vlm_noimg", "split": "familiar",
                     "seed": s, "episodes": 48, "build": os.environ["NB"], "model": path})
json.dump(jobs, open("jobs_own_a.json", "w"), indent=1)
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_own_a.json --out ~/arena/runs/OWNa --slots 0,1,2 > owna.log 2>&1
# 2) statistics table per model, 3) the model writes its lessons from it (one per GPU in parallel)
mkdir -p own_mem
i=0
for m in $MODELS; do
  tag=${m%%:*}; path=${m#*:}
  python3 repo/scripts/arena/build_memory.py runs/OWNa/X_$tag --out own_mem/stats_$tag.txt --lang ko --top 4 > own_mem/stats_$tag.log 2>&1
  CUDA_VISIBLE_DEVICES=$((i % 3)) PYTHONUTF8=1 $PY repo/python/planner_server/memory_writer.py --model $path \
      --stats own_mem/stats_$tag.txt --out own_mem/written_$tag.txt > own_mem/written_$tag.log 2>&1 &
  i=$((i+1)); [ $((i % 3)) -eq 0 ] && wait
done
wait
# 4) evaluation on val, seeds 1-3
python3 - <<'PY'
import json, os
H=os.path.expanduser("~/arena/own_mem")
jobs=[]
for m in os.environ["MODELS"].split():
    tag, path = m.split(":", 1)
    for kind, f in (("S", f"stats_{tag}.txt"), ("W", f"written_{tag}.txt")):
        for s in (1, 2, 3):
            jobs.append({"name": f"OWN{kind}_{tag}", "cfg": {"system": [f"memory:{H}/{f}"], "decode": {"mode": "cot"}, "lenient": True},
                         "condition": "vlm_noimg", "split": "val", "seed": s, "episodes": 48, "build": os.environ["NB"], "model": path})
json.dump(jobs, open("jobs_own_b.json", "w"), indent=1)
print(len(jobs))
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_own_b.json --out ~/arena/runs/OWN --slots 0,1,2 > own.log 2>&1
echo done > chain11.done
