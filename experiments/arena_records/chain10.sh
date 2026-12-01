#!/usr/bin/env bash
# Transfer study with an explicit world card (12/01): 6 models x {W0, W1} x {ko, en} x seeds 1-3.
# Lenient reading on (plain-text commands accepted and flagged), so strict compliance and decision quality are both kept.
cd ~/arena
until [ -f chain9.done ]; do sleep 60; done
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm
C="python3 repo/scripts/arena/candidates.py"; MD=~/arena/models
NB=/home/stadymoon/arena/build_new/Linux/MosquitoSim.x86_64
: > jobs_world.part
for m in qwen3vl-4b:$HOME/MosquitoSim/models/Qwen3-VL-4B-Instruct gskill-qwen3-4b:$MD/gskill-qwen3-4b qwen3-4b-2507:$MD/qwen3-4b-2507 \
         agentlm-7b:$MD/agentlm-7b cosmos-reason1-7b:$MD/cosmos-reason1-7b qwen2.5-vl-7b:$MD/qwen2.5-vl-7b; do
  tag=${m%%:*}; path=${m#*:}
  $C --names W0,W1,W0e,W1e --seeds 1,2,3 --build $NB --model $path --suffix $tag --lenient >> jobs_world.part; echo >> jobs_world.part
done
python3 - <<'PY'
import json
txt=open("jobs_world.part").read(); dec=json.JSONDecoder(); i=0; jobs=[]
while i < len(txt):
    while i < len(txt) and txt[i].isspace(): i += 1
    if i >= len(txt): break
    obj, i = dec.raw_decode(txt, i); jobs += obj
slow=lambda j: j["cfg"].get("decode",{}).get("mode","greedy")!="greedy"
jobs.sort(key=lambda j:(not slow(j)))
json.dump(jobs, open("jobs_world.json","w"), ensure_ascii=False, indent=1); print(len(jobs), "jobs")
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_world.json --out ~/arena/runs/WD --slots 0,1,2 > wd.log 2>&1
echo done > chain10.done
