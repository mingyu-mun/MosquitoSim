#!/usr/bin/env bash
# After the transfer study: rerun with lenient reading every run whose strict invalid rate was above 20 %.
cd ~/arena
until [ -f chain8.done ]; do sleep 60; done
git -C repo fetch -q hub && git -C repo merge -q --ff-only hub/arena/vlm
python3 - <<'PY'
import json, glob, subprocess
jobs = []
src = {j["name"] + f"|{j['seed']}": j for f in ("jobs_agent.json", "jobs_holi.json") for j in json.load(open(f))}
for r in glob.glob("runs/AG/*/*/result.json") + glob.glob("runs/H1/*/*/result.json"):
    x = json.load(open(r))
    if x["decisions"] and x["invalid"] / x["decisions"] > 0.2:
        j = dict(src[x["name"] + f"|{x['seed']}"])
        j["cfg"] = {**j["cfg"], "lenient": True, **({} if j["cfg"] else {"lang": "ko"})}
        j["name"] += "__lenient"
        jobs.append(j)
json.dump(jobs, open("jobs_lenient.json", "w"), ensure_ascii=False, indent=1)
print(len(jobs), "lenient reruns")
PY
python3 repo/scripts/arena/arena_run.py --jobs jobs_lenient.json --out ~/arena/runs/LN --slots 0,1,2 > ln.log 2>&1
echo done > chain9.done
