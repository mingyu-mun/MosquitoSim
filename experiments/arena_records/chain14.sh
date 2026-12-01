#!/usr/bin/env bash
# ALFWorld-style loop control (12/01), after the rules quiz. The planner gets the verl-agent / G-Skill ALFWorld prompt:
# task, the last 2 [Observation k, Action k], the current observation in sentences, admissible text actions,
# <thought> then <action>. ALF = loop only; ALFM = loop + the model's own written lessons where G-Skill puts its skills.
cd ~/arena
until [ -f chain12.done ]; do sleep 60; done
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm
python3 - <<'PY'
import json, os
H = os.path.expanduser("~/arena"); MD = H + "/models"; NB = H + "/build_new/Linux/MosquitoSim.x86_64"
models = {"qwen3vl-4b": os.path.expanduser("~/MosquitoSim/models/Qwen3-VL-4B-Instruct"), "gskill-qwen3-4b": MD + "/gskill-qwen3-4b",
          "qwen3-4b-2507": MD + "/qwen3-4b-2507", "agentlm-7b": MD + "/agentlm-7b", "cosmos-reason1-7b": MD + "/cosmos-reason1-7b",
          "qwen2.5-vl-7b": MD + "/qwen2.5-vl-7b"}
jobs = []
for tag, path in models.items():
    for kind, cfg in (("ALF", {"alfworld": True, "alf_history": 2}),
                      ("ALFM", {"alfworld": True, "alf_history": 2, "system": [f"memory:{H}/own_mem/written_{tag}.txt"]})):
        for s in (1, 2, 3):
            jobs.append({"name": f"{kind}_{tag}", "cfg": cfg, "condition": "vlm_noimg", "split": "val", "seed": s,
                         "episodes": 48, "build": NB, "model": path, "max_seconds": 7200})
json.dump(jobs, open("jobs_alf.json", "w"), indent=1); print(len(jobs))
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_alf.json --out ~/arena/runs/ALF --slots 0,1,2 > alf.log 2>&1
echo done > chain14.done
