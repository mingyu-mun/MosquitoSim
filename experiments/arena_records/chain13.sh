#!/usr/bin/env bash
# ReAct-style chain (12/01): each decision sees the episode so far as turns
#   user: [관찰 t초] + what just happened + situation   assistant: its own thought + action (JSON)
# R  = chain + events + short reasoning
# RM = R + the model's own written lessons (own_mem/written_<tag>.txt)
# 6 models x {R, RM} x val seeds 1-3, lenient reading on. Starts after the rules quiz.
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
    base = {"instr": ["events"], "decode": {"mode": "cot", "max_new": 256}, "lenient": True,
            "episode_chat": {"past_images": "none", "react": True, "max_steps": 6}}
    for kind, cfg in (("R", base), ("RM", {**base, "system": [f"memory:{H}/own_mem/written_{tag}.txt"]})):
        for s in (1, 2, 3):
            jobs.append({"name": f"{kind}_{tag}", "cfg": cfg, "condition": "vlm_noimg", "split": "val", "seed": s,
                         "episodes": 48, "build": NB, "model": path, "max_seconds": 7200})
json.dump(jobs, open("jobs_react.json", "w"), indent=1); print(len(jobs))
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_react.json --out ~/arena/runs/RA --slots 0,1,2 > ra.log 2>&1
echo done > chain13.done
