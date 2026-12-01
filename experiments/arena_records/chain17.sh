#!/usr/bin/env bash
# 12/01 21:15: after the three G-Skill ALF jobs finish, stop chain16 (ALFM dropped: self-written lessons already had no
# effect) and run instead: ALFI = ALFWorld loop + the five camera images, on the four image-capable models (path finding
# needs images: the masked view has no clear-path information), then the remaining text ALF jobs.
cd ~/arena
python3 - <<'PY'
import json, os
H = os.path.expanduser("~/arena"); MD = H + "/models"; NB = H + "/build_new/Linux/MosquitoSim.x86_64"
vlm = {"qwen3vl-4b": os.path.expanduser("~/MosquitoSim/models/Qwen3-VL-4B-Instruct"), "cosmos-reason1-7b": MD + "/cosmos-reason1-7b",
       "qwen2.5-vl-7b": MD + "/qwen2.5-vl-7b", "holispatial-8b": MD + "/HoliSpatial-8B"}
txt = {"qwen3-4b-2507": MD + "/qwen3-4b-2507", "agentlm-7b": MD + "/agentlm-7b", "cosmos-reason1-7b": MD + "/cosmos-reason1-7b",
       "qwen2.5-vl-7b": MD + "/qwen2.5-vl-7b", "holispatial-8b": MD + "/HoliSpatial-8B"}
base = {"alfworld": True, "alf_history": 2}
jobs = []
for tag, path in vlm.items():
    for s in (1, 2, 3):
        jobs.append({"name": f"ALFI_{tag}", "cfg": dict(base, alf_images=True), "condition": "vlm", "split": "val", "seed": s,
                     "episodes": 48, "build": NB, "model": path, "max_seconds": 10800})
for tag, path in txt.items():
    for s in (1, 2, 3):
        jobs.append({"name": f"ALF_{tag}", "cfg": dict(base), "condition": "vlm_noimg", "split": "val", "seed": s,
                     "episodes": 48, "build": NB, "model": path, "max_seconds": 7200})
json.dump(jobs, open("jobs_alf3.json", "w"), indent=1); print(len(jobs))
PY
until [ "$(ls runs/ALF/ALF_gskill-qwen3-4b/*/result.json 2>/dev/null | wc -l)" -ge 3 ]; do sleep 30; done
SID=$(ps -o sid= -p "$(cat chain16.pid 2>/dev/null || echo 0)" 2>/dev/null)
for p in $(ps -u stadymoon -o pid=,args= | awk '/chain16.sh|jobs_alf2.json/ {print $1}'); do kill "$p" 2>/dev/null; done
sleep 3
for p in $(ps -u stadymoon -o pid=,args= | awk '/\/arena\/runs\/ALF\// {print $1}'); do kill "$p" 2>/dev/null; done
sleep 20
for p in $(ps -u stadymoon -o pid=,args= | awk '/\/arena\/runs\/ALF\// {print $1}'); do kill -9 "$p" 2>/dev/null; done
for d in runs/ALF/ALFM_* runs/ALF/ALF_qwen3-4b-2507; do [ -d "$d" ] && [ -z "$(ls $d/*/result.json 2>/dev/null)" ] && mv "$d" "runs/ALF_aborted_$(basename $d)"; done
echo "$(date +%H:%M) chain17: chain16 stopped, starting jobs_alf3" >> alf.log
python3 repo/scripts/arena/arena_run.py --jobs jobs_alf3.json --out ~/arena/runs/ALF --slots 0,1,2 >> alf.log 2>&1
echo done > chain17.done
